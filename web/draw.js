// SPDX-License-Identifier: AGPL-3.0-only
// 🎨 The drawing editor of a page (spec: page drawing edits §1, §2, §4): bucket fill with gap tolerance, brush, eraser and
// panel borders as frame shapes, all on three layers above the translated page (`mul` multiplied, `top` and `frames` laid
// over it); the lettered page itself never changes. Every pixel operation runs in the shared core (web/mcp/draw_core.mjs)
// through web/draw_worker.mjs, in a module Worker so that a fill of a big page does not freeze the page (in the page
// itself when no Worker may start). This file adds only the pointers, the canvases and the controls.
// Hooked into projects.js by: mgRender -> drRender() (the 🎨 button and the layers over the viewer's page), the reader's
// pictures -> drOverlays(), mgApply -> drBeforeApply() (💾 Apply saves the drawing too), mgWipe -> drWipe().
// Storage goes through window.drawStore (list / load / save / clear / undo); this file sets the local app's routes
// (docs: spec §3) unless another file (the hosted service) set its own first. Unsaved drawing is an unsaved edit of the
// page (MG.dirty), so leaving the page asks first, as for lines and frames. Words: web/draw_i18n.js (dt).
// Positions on screen go through the CSSOM (el.style), never style="…" in HTML: the site's Content-Security-Policy.
"use strict";
const DR_ENGINE_URL = "/static/draw_worker.mjs";
const DR_PARTS = ["mul", "top", "frames"];
const DR_SWATCHES = ["#000000", "#ffffff", "#f6d7b8", "#e0524a", "#f2b632", "#4caf50", "#3b82f6", "#8b5cf6", "#9ca3af"];
// undo: at least 30 steps per page; older steps go when the steps' memory passes 256 MB (a step keeps only the region it
// changed, packed as runs of equal pixels) or past 200 steps
const DR_UNDO_MIN = 30, DR_UNDO_MAX = 200, DR_UNDO_BYTES = 256 * 1048576;
const DR_ZOOMS = [1, 2, 4];
const DR_HEX = /^#[0-9a-f]{6}$/;
// ed: the open page's drawing {key "job|page", job, page, idx, v, w, h, rev, frames, sel (shape id), corner, undo, redo,
// bytes, saved (the undo step id that matches the store), cv: the screen's canvases, ready, …}
// straight: the "Straight line" switch of the brush and the erasers (Shift while drawing does the same)
const DR = { ed: null, open: false, tool: "fill", color: "#e0524a", gap: 2, mode: "keep", size: 12, esize: 30, ekind: "paper", straight: false,
  zoom: 1, pop: false, popBy: "", said: 0, quiet: false, shown: "", eng: null, mod: null, wired: false, queue: Promise.resolve(), drag: null, cur: null, picking: false,
  lists: new Map(), cache: new Map(), seq: 0, ovSeq: 0, built: false };

// ---------------------------------------------------------------- the engine (a module Worker, else the page itself)
const drErr = (code, msg) => Object.assign(new Error(msg || code), { code });
function drMod() { return DR.mod || (DR.mod = import(DR_ENGINE_URL)); }
function drEngine() { return DR.eng || (DR.eng = drStartEngine()); }
async function drStartEngine() {
  if (typeof Worker === "function") {
    let w = null;
    try {
      w = new Worker(DR_ENGINE_URL, { type: "module" });
      const pend = new Map(); let n = 0, dead = "";
      const fail = (why) => { dead = why || "the drawing engine stopped"; pend.forEach((p) => p.bad(drErr("engine", dead))); pend.clear(); };
      w.onmessage = (e) => { const p = pend.get(e.data?.id); if (!p) return; pend.delete(e.data.id); if (e.data.ok) p.ok(e.data.r); else p.bad(drErr(e.data.code, e.data.message)); };
      w.onerror = (e) => { e.preventDefault?.(); fail(e.message); };
      const call = (op, args = {}, tr = []) => (dead ? Promise.reject(drErr("engine", dead))
        : new Promise((ok, bad) => { const id = ++n; pend.set(id, { ok, bad }); w.postMessage({ id, op, ...args }, tr); }));
      await Promise.race([call("ping"), new Promise((ok, bad) => setTimeout(() => bad(drErr("engine", "no answer")), 8000))]);
      return { call, kind: "worker" };
    } catch (e) { try { w?.terminate(); } catch (e2) { /* gone */ } }   // no Worker allowed here: the page runs the core
  }
  const m = await drMod();
  return { call: async (op, args = {}) => (await m.handle({ op, ...args })).r, kind: "page" };
}
async function drCall(op, args, tr) { return (await drEngine()).call(op, args, tr); }
// one operation after the other (an answer may wait for the next frame; the layers must not change under a save)
function drQ(fn) { const p = DR.queue.then(fn, fn); DR.queue = p.catch(() => {}); return p; }

// ---------------------------------------------------------------- pictures
const drCopy = (o) => JSON.parse(JSON.stringify(o));
function drCanvas(w, h, data) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  if (data) c.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(data), w, h), 0, 0);
  return c;
}
/** A layer as RGBA bytes of w × h (or null): ImageData / {width, height, data} as they are, a PNG Blob through the
 * engine's exact reader, an ImageBitmap / canvas / picture through a canvas (half-transparent colours may round by a few). */
async function drRGBA(v, w, h) {
  if (!v) return null;
  let pic = null;
  if (v.data && v.width) pic = v;
  else if (typeof Blob !== "undefined" && v instanceof Blob) {
    pic = await (await drMod()).pngDecode(new Uint8Array(await v.arrayBuffer()));
    if (!pic) v = await createImageBitmap(v, { premultiplyAlpha: "none", colorSpaceConversion: "none" });
  }
  if (!pic) {
    const c = drCanvas(v.naturalWidth || v.width, v.naturalHeight || v.height), x = c.getContext("2d", { willReadFrequently: true });
    x.drawImage(v, 0, 0); pic = x.getImageData(0, 0, c.width, c.height);
  }
  if (pic.width !== w || pic.height !== h) return null;
  return new Uint8ClampedArray(pic.data);
}
/** The frame shapes as stored, checked: numbers through Number, colours "#rrggbb", 3 – 24 corners; anything else is left out. */
function drFramesOk(list) {
  const pt = (p) => (Array.isArray(p) && p.length === 2 && p.every((v) => Number.isFinite(Number(v))) ? [Number(p[0]), Number(p[1])] : null);
  const outline = (a) => (Array.isArray(a) && a.length >= 3 && a.length <= 24 && a.every(pt) ? a.map(pt) : null);
  const seen = new Set();
  return (Array.isArray(list) ? list : []).map((f) => {
    if (!f || typeof f !== "object") return null;
    const id = Number(f.id), pts = outline(f.pts), width = Number(f.width), color = String(f.color || "#000000").toLowerCase();
    if (!Number.isInteger(id) || id < 0 || seen.has(id) || !pts || !(width >= 1 && width <= 60) || !DR_HEX.test(color)) return null;
    seen.add(id);
    const panel = f.panel == null ? null : Number.isInteger(Number(f.panel)) ? Number(f.panel) : null;
    const cover = f.cover == null ? null : outline(f.cover), cw = Number(f.cover_width);
    return { id, panel, pts, width, color, cover, cover_width: cover ? (cw >= 1 && cw <= 120 ? cw : Math.min(120, width + 2)) : Math.min(120, width + 2) };
  }).filter(Boolean);
}

// ---------------------------------------------------------------- the local app's store
const drPath = (cid, page) => `/api/projects/${encodeURIComponent(cid)}/draw/${encodeURIComponent(page)}`;
function drStoreErr(e) { if (e?.status === 409 && e.body?.code === "stale") e.code = "stale"; else if (e?.body?.code) e.code = e.body.code; return e; }
function drB64(blob) {
  return new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",", 2)[1] || ""); r.onerror = () => bad(r.error); r.readAsDataURL(blob); });
}
async function drFetchLayer(addr, raw) {
  let r;
  try { r = await fetch(apiUrl(addr), { headers: accessHeaders() }); } catch (e) { throw new Error(t("toast.netFail")); }
  if (!r.ok) throw drErr("load", `${r.status}`);
  const blob = await r.blob();
  if (raw) {
    const p = await (await drMod()).pngDecode(new Uint8Array(await blob.arrayBuffer()));
    if (p) return new ImageData(p.data, p.width, p.height);
  }
  return createImageBitmap(blob, { premultiplyAlpha: "none", colorSpaceConversion: "none" });
}
const drLocalStore = {
  /** projectId -> Map(page -> rev) of the pages that carry a drawing (the project detail's `draw`) */
  async list(cid) {
    const j = MG.job?.id === cid ? MG.job : await api(`/api/projects/${encodeURIComponent(cid)}`);
    return new Map((j.pages || []).filter((p) => Number(p.draw) > 0).map((p) => [String(p.name), Number(p.draw)]));
  },
  /** -> {rev, w, h, frames, layers: {mul, top, frames: ImageBitmap | null}, undo, stale_size?}; with {raw: true} the layers
   * come as ImageData with their exact stored pixels (the editor's own reading) */
  async load(cid, page, o = {}) {
    let m;
    try { m = await api(drPath(cid, page)); } catch (e) { throw drStoreErr(e); }
    const layers = {};
    for (const k of DR_PARTS) { const a = m.layers?.[k]; layers[k] = typeof a === "string" && a.startsWith("/api/") ? await drFetchLayer(a, !!o.raw) : null; }
    return { rev: Number(m.rev) || 0, w: Number(m.w) || null, h: Number(m.h) || null, frames: drFramesOk(m.frames), layers, undo: !!m.undo,
      ...(m.stale_size ? { stale_size: true } : {}) };
  },
  /** {base_rev, w, h, frames, layers: {mul, top, frames: PNG Blob | null (remove) | undefined (unchanged)}} -> {rev};
   * an error with code "stale" when the stored rev is no longer base_rev */
  async save(cid, page, b) {
    const body = { base_rev: b.base_rev };
    if (b.frames !== undefined) body.frames = b.frames;
    for (const k of DR_PARTS) {
      const v = b.layers?.[k], name = k === "frames" ? "frames_png" : k;
      if (v === null) body[name] = null; else if (v) body[name] = await drB64(v);
    }
    try { const r = await putJSON(drPath(cid, page), body); return { rev: Number(r.rev) }; } catch (e) { throw drStoreErr(e); }
  },
  async clear(cid, page) {
    try { const r = await api(drPath(cid, page), { method: "DELETE" }); return { rev: Number(r.rev) }; } catch (e) { throw drStoreErr(e); }
  },
  async undo(cid, page) {
    try { const r = await postJSON(drPath(cid, page) + "/undo", {}); return { rev: Number(r.rev) }; }
    catch (e) { drStoreErr(e); if (e.code === "no_undo") return null; throw e; }
  },
};
if (!window.drawStore) window.drawStore = drLocalStore;
// the online service needs its own store (sealed layers through upload links): until a file sets one, no 🎨 there
const drStoreOk = () => !inCloud() || (!!window.drawStore && window.drawStore !== drLocalStore);

/** The flattened page (page × mul, then top, then frames: the core's composite) as a PNG Blob. page: an ImageBitmap,
 * canvas, picture or ImageData; layers: {mul, top, frames} each ImageBitmap / ImageData / PNG Blob / null. */
window.drawFlatten = async (pg, layers = {}) => {
  const w = pg.naturalWidth || pg.width, h = pg.naturalHeight || pg.height;   // (a picture element: its own pixels, not its size on screen)
  let data;
  if (pg.data && pg.width) data = pg.data;
  else { const c = drCanvas(w, h), x = c.getContext("2d", { willReadFrequently: true }); x.drawImage(pg, 0, 0); data = x.getImageData(0, 0, w, h).data; }
  const L = {};
  for (const k of DR_PARTS) { const d = await drRGBA(layers?.[k], w, h); L[k] = d ? { width: w, height: h, data: d } : null; }
  return (await drMod()).flattenPNG({ width: w, height: h, data }, L);
};

// ---------------------------------------------------------------- the layers over the viewer's, pair view's and reader's pages
async function drRevOf(cid, page) {
  if (!inCloud() && MG.job?.id === cid) { const p = MG.job.pages.find((x) => x.name === page); if (p && "draw" in p) return Number(p.draw) || 0; }
  let l = DR.lists.get(cid);
  if (!l || Date.now() - l.at > 60000) { l = { at: Date.now(), map: window.drawStore.list(cid).catch(() => new Map()) }; DR.lists.set(cid, l); }
  return (await l.map).get(page) || 0;
}
function drCached(cid, page, rev) {
  const k = `${cid}|${page}|${rev}`;
  if (!DR.cache.has(k)) {
    DR.cache.set(k, window.drawStore.load(cid, page).then((s) => (s.stale_size ? null : s.layers), () => null));
    while (DR.cache.size > 8) DR.cache.delete(DR.cache.keys().next().value);
  }
  return DR.cache.get(k);
}
function drForget(cid, page) {
  DR.lists.delete(cid);
  for (const k of [...DR.cache.keys()]) if (k.startsWith(`${cid}|${page}|`)) DR.cache.delete(k);
}
function drOvPlace(img, ov) {
  ov.style.left = img.offsetLeft + img.clientLeft + "px"; ov.style.top = img.offsetTop + img.clientTop + "px";
  ov.style.width = img.clientWidth + "px"; ov.style.height = img.clientHeight + "px";
}
/** The page's layers over one picture of the translated page (a CSS stack: mul multiplied, top and frames over it, which
 * gives the flattened page). Unsaved drawing of the open page is shown as it is in the editor. */
async function drawOverlay(img, cid, page) {
  if (!img || !img.parentNode) return;
  const tag = ++DR.ovSeq; img._drTag = tag;
  const ed = DR.ed;
  let src = null;
  if (ed && ed.ready && ed.job === cid && ed.page === page) src = { mul: ed.cv.mul, top: ed.cv.top, frames: ed.cv.frames };
  else {
    const rev = await drRevOf(cid, page);
    src = rev ? await drCached(cid, page, rev) : null;
  }
  if (img._drTag !== tag || !img.isConnected) return;
  const old = img.nextElementSibling?.classList?.contains("dr-ov") ? img.nextElementSibling : null;
  if (old) old.remove();
  if (!src || !DR_PARTS.some((k) => src[k])) return;
  const ov = document.createElement("div");
  ov.className = "dr-ov"; ov.dataset.page = page;
  for (const k of DR_PARTS) {
    const s = src[k]; if (!s) continue;
    const c = drCanvas(s.width, s.height); c.className = "dr-l dr-" + k; c.dataset.part = k;
    c.getContext("2d").drawImage(s, 0, 0);
    ov.appendChild(c);
  }
  img.after(ov);
  drOvPlace(img, ov);
  // (a picture that stays while the page is drawn anew, web/projects.js mgPicKeep: what watched it for the layers before these ends)
  img._drOff?.abort(); const off = img._drOff = new AbortController();
  if (typeof ResizeObserver === "function") { const ro = new ResizeObserver(() => { if (!ov.isConnected) ro.disconnect(); else drOvPlace(img, ov); }); ro.observe(img); off.signal.addEventListener("abort", () => ro.disconnect()); }
  img.addEventListener("load", () => drOvPlace(img, ov), { signal: off.signal });
}
/** Every translated picture marked data-dr="<page>" under root gets its layers. */
function drOverlays(root) {
  if (!root || !MG.job || !drStoreOk()) return;
  root.querySelectorAll("img[data-dr]").forEach((im) => { drawOverlay(im, MG.job.id, im.dataset.dr); });
}
window.drawOverlay = drawOverlay;
window.drOverlays = drOverlays;

// ---------------------------------------------------------------- the page's drawing state
const drKey = () => (MG.job && mgCur() ? MG.job.id + "|" + mgCur().name : "");
const drTop = (ed) => (ed.undo.length ? ed.undo[ed.undo.length - 1].id : 0);
function drDirty(ed = DR.ed) { return !!ed && ed.ready && (ed.work > 0 || drTop(ed) !== ed.saved); }
/** A change of the drawing whose work takes a moment (a stroke, a fill, a corner): the page counts as changed from the press on, so
 *  a page turn, Close or a page that comes back lettered meanwhile never loses it. */
function drWork(fn) {
  const ed = DR.ed; if (!ed?.ready) return drQ(fn);
  ed.work++; drChanged(ed);
  return drQ(() => (DR.ed === ed ? fn() : null)).finally(() => { ed.work--; if (DR.ed === ed) drChanged(ed); });
}
function drNewEd(p) {
  return { key: MG.job.id + "|" + p.name, job: MG.job.id, page: p.name, idx: MG.page, v: p.v, w: 0, h: 0, rev: 0, frames: [], sel: null,
    corner: null, undo: [], redo: [], bytes: 0, saved: 0, cv: {}, ready: false, loading: null, other: false, wasDirty: false, work: 0, staleSize: false, merge: null };
}
async function drPagePixels(ed) {
  const p = MG.job?.id === ed.job ? MG.job.pages.find((x) => x.name === ed.page) : null;
  if (!p) throw drErr("no_page", "the page is gone");
  const src = inCloud() ? await cloudPicLoad(mgPath("out", p)) : accessOn() ? await accessPicLoad(mgPath("out", p)) : mgUrl("out", p);
  const img = new Image(); img.src = src; await img.decode();
  const w = img.naturalWidth, h = img.naturalHeight, c = drCanvas(w, h), x = c.getContext("2d", { willReadFrequently: true });
  x.drawImage(img, 0, 0);
  return { src, w, h, v: p.v, data: x.getImageData(0, 0, w, h).data };
}
async function drLoad(ed) {
  const pg = await drPagePixels(ed);
  const st = await window.drawStore.load(ed.job, ed.page, { raw: true });
  let mul = await drRGBA(st.layers?.mul, pg.w, pg.h), top = await drRGBA(st.layers?.top, pg.w, pg.h);
  const sized = st.rev > 0 && st.w && st.h && (st.w !== pg.w || st.h !== pg.h);
  ed.staleSize = !!st.stale_size || !!sized || (!!st.layers?.mul && !mul) || (!!st.layers?.top && !top);
  if (ed.staleSize) mul = top = null;
  Object.assign(ed, { w: pg.w, h: pg.h, v: pg.v, src: pg.src, rev: st.rev, frames: drFramesOk(st.frames) });
  ed.cv = { mul: drCanvas(pg.w, pg.h, mul), top: drCanvas(pg.w, pg.h, top), frames: drCanvas(pg.w, pg.h), prev: drCanvas(pg.w, pg.h) };
  const tr = [pg.data.buffer, ...(mul ? [mul.buffer] : []), ...(top ? [top.buffer] : [])];
  const r = await drCall("init", { w: pg.w, h: pg.h, page: pg.data.buffer, mul: mul ? mul.buffer : null, top: top ? top.buffer : null, list: ed.frames }, tr);
  drPutAll(ed, "frames", r.frames);
  ed.ready = true;
}
/** the page was lettered again while drawing was unsaved: the new pixels under the same layers */
async function drNewPage(ed) {
  const pg = await drPagePixels(ed);
  if (pg.w !== ed.w || pg.h !== ed.h) throw drErr("bad_size", "the page changed its size");
  await drCall("page", { page: pg.data.buffer }, [pg.data.buffer]);
  ed.v = pg.v; ed.src = pg.src;
}
/** The open page's picture is another one while its editor is open (its signs got better letters: web/signs_later.js): the new
 * pixels under the same layers, the zoom, the place and the tool as they were. */
async function drPicNew() {
  const ed = DR.ed, p = mgCur();
  if (!DR.open || !ed?.ready || ed.key !== drKey() || ed.v === p.v) return;
  try { await drQ(() => (ed.v === mgCur()?.v ? null : drNewPage(ed))); } catch (e) { return; }   // (read anew when it is opened again)
  const im = $("#dr-stage .dr-page");
  if (DR.ed === ed && DR.open && im && im.getAttribute("src") !== ed.src) im.src = ed.src;
}
window.drPicNew = drPicNew;
function drPutAll(ed, layer, buf) {
  ed.cv[layer].getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(buf), ed.w, ed.h), 0, 0);
}
function drShowParts(ed, parts) {
  for (const p of parts) {
    const [x0, y0, x1, y1] = p.bbox;
    ed.cv[p.layer].getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(p.after.buffer || p.after), x1 - x0, y1 - y0), x0, y0);
  }
}
const drPackedBytes = (d) => (d.raw ? d.raw.byteLength : d.runs.byteLength) + 32;
const drEntryBytes = (e) => (e.parts || []).reduce((s, p) => s + drPackedBytes(p.data), 0) + (e.list ? JSON.stringify(e.list).length * 2 : 0) + 64;
const drBefore = (parts) => parts.map((p) => ({ layer: p.layer, bbox: p.bbox, data: p.before }));
/** One undo step: {parts?: regions as they were, list?: the frame shapes as they were, sel?} */
function drPush(ed, e, merge = null) {
  e.id = ++DR.seq; e.bytes = drEntryBytes(e);
  ed.undo.push(e); ed.bytes += e.bytes;
  ed.redo.forEach((x) => { ed.bytes -= x.bytes; }); ed.redo = [];
  ed.merge = merge;
  while (ed.undo.length > DR_UNDO_MAX || (ed.bytes > DR_UNDO_BYTES && ed.undo.length > DR_UNDO_MIN)) { const x = ed.undo.shift(); ed.bytes -= x.bytes; }
  drChanged(ed);
}
/** After every change: the page's unsaved state (MG.dirty) follows the drawing's. */
function drChanged(ed) {
  if (DR.ed !== ed) return;   // (let go meanwhile: thrown away, or another page)
  const d = drDirty(ed);
  if (MG.job?.id === ed.job) {
    if (d) {
      if (!ed.wasDirty) ed.other = MG.dirty.has(ed.idx);
      MG.dirty.add(ed.idx);
      lnApplySet();   // (💾 Apply saves the drawing too)
    }
    else if (ed.wasDirty && !ed.other && !(ed.idx === MG.page ? window.lnFormChanged?.() : window.frApplyFields?.())) {
      MG.dirty.delete(ed.idx);
      lnApplySet();
    }
  }
  ed.wasDirty = d;
  drBar(); drControls();
}
/** The page's drawing is let go; keep = Draw stays on (the page shown now comes next: drShow) */
function drDrop(keep = false) {
  if (DR.open && !keep) ovClose("dr-ed", false);
  DR.ed = null; DR.drag = null; DR.picking = false; DR.shown = "";
}

// ---------------------------------------------------------------- the tools' work
async function drFill(x, y) {
  const ed = DR.ed; if (!ed?.ready) return null;
  const r = await drCall("fill", { x, y, color: DR.color, gap: DR.gap, mode: DR.mode === "cover" ? "cover" : "keep" });
  if (!r.area) { drStatus(() => dt("st.nothing")); return r; }
  drShowParts(ed, r.parts);
  drPush(ed, { parts: drBefore(r.parts) });
  const n = r.area; drStatus(r.leaked ? () => dt("st.leak") : () => dt("st.filled", { n }), r.leaked, null, !r.leaked);
  return r;
}
async function drStroke(chunks, kind) {
  const ed = DR.ed; if (!ed?.ready) return null;
  const size = kind === "brush" ? DR.size : DR.esize;
  const r = await drCall("stroke", { chunks, size, color: DR.color, kind });
  drPrevClear();
  if (!r.parts.length) return r;
  drShowParts(ed, r.parts);
  drPush(ed, { parts: drBefore(r.parts) });
  drStatus("");
  return r;
}
async function drUndo(redo = false) {
  const ed = DR.ed; if (!ed?.ready) return;
  const from = redo ? ed.redo : ed.undo, to = redo ? ed.undo : ed.redo, e = from.pop(); if (!e) return;
  ed.bytes -= e.bytes;
  const back = { id: e.id };
  if (e.parts) { const r = await drCall("put", { parts: e.parts }); drShowParts(ed, r.parts); back.parts = drBefore(r.parts); }
  if (e.list) { back.list = drCopy(ed.frames); back.sel = ed.sel; ed.frames = e.list; ed.sel = ed.frames.some((f) => f.id === e.sel) ? e.sel : null; ed.corner = null; await drFramesRender(ed); }
  back.bytes = drEntryBytes(back); ed.bytes += back.bytes;
  to.push(back); ed.merge = null;
  drChanged(ed); drOpts();
}
// The editor's ↶ ↷ are the page's one Undo and one Redo: the strokes since the last save are an in-tab tail on top of the
// page's stored history (web/history.js, where a 💾 Save or 🗑 is one step). Undo takes the newest unsaved step first; when
// none is left, the stored history's newest step, after which the drawing is loaded again. Without a stored history (the
// online service until it has its own source) the in-tab steps are all there is, and they outlive a save as before.
const drHist = (ed) => (ed && typeof window.histState === "function" ? window.histState(ed.job, ed.page) : null);
async function drUndoAny(redo = false) {
  const ed = DR.ed; if (!ed?.ready) return;
  if ((redo ? ed.redo : ed.undo).length) return drUndo(redo);
  const hs = drHist(ed);
  if (!hs || typeof window.histDo !== "function") return;
  if (await window.histDo(redo ? "redo" : "undo") && DR.ed === ed && DR.open) await drReload();
}
/** A stored step was undone or redone (web/history.js histDo): the cached layers of that page go; a closed editor's state
 * of it too (the open editor loads the drawing again itself: drUndoAny). */
window.drHistChanged = (cid, page) => {
  drForget(cid, page);
  if (!DR.open && DR.ed && DR.ed.job === cid && DR.ed.page === page && !drDirty(DR.ed)) drDrop();
};
window.drHistBar = () => drBar();
/** After a 💾 Save or 🗑 the stored history holds the drawing: the in-tab steps before it are no longer needed. */
function drTailCut(ed) {
  if (!drHist(ed)) return false;
  ed.undo = []; ed.redo = []; ed.bytes = 0; ed.saved = 0; ed.merge = null;
  return true;
}
async function drFramesRender(ed) {
  const r = await drCall("frames", { list: ed.frames });
  drPutAll(ed, "frames", r.frames);
  drShapes();
}
/** The frame shapes become list (one undo step; a run of steps with the same merge key, e.g. arrow nudges of one corner, is one). */
async function drSetFrames(list, sel, merge = null) {
  const ed = DR.ed; if (!ed?.ready) return;
  const top = ed.undo[ed.undo.length - 1];
  if (!(merge && ed.merge === merge && top?.list && !ed.redo.length)) drPush(ed, { list: drCopy(ed.frames), sel: ed.sel }, merge);
  ed.frames = drFramesOk(list); ed.sel = ed.frames.some((f) => f.id === sel) ? sel : null;
  if (ed.corner != null && !(drShape()?.pts.length > ed.corner)) ed.corner = null;
  await drFramesRender(ed);
  drChanged(ed); drOpts();
}
const drShape = () => DR.ed?.frames.find((f) => f.id === DR.ed.sel) || null;
const drNextId = () => DR.ed.frames.reduce((m, f) => Math.max(m, f.id + 1), 1);
function drPanels() {
  const l = mgCur()?.panels;
  return (Array.isArray(l) ? l : []).filter((b) => Array.isArray(b) && b.length === 4 && b.every((v) => Number.isFinite(Number(v)))).map((b) => b.map(Number));
}
async function drFromPanel(i) {
  const ed = DR.ed, b = drPanels()[i]; if (!ed?.ready || !b) return;
  const m = await drCall("measure", { box: b });
  const id = drNextId(), cover = $("#dr-fcover") ? $("#dr-fcover").checked : true;
  const f = { id, panel: i + 1, pts: m.pts, width: m.width, color: m.color, cover: cover ? drCopy(m.pts) : null, cover_width: Math.min(120, m.width + 4) };
  await drSetFrames([...drCopy(ed.frames), f], id);
}
async function drNewShape() {
  const ed = DR.ed; if (!ed?.ready) return;
  const sc = $("#dr-scroll"), st = $("#dr-stage"), k = ed.w / st.offsetWidth;
  const cx = (sc.scrollLeft + sc.clientWidth / 2 - st.offsetLeft) * k, cy = (sc.scrollTop + sc.clientHeight / 2 - st.offsetTop) * k;
  const hw = Math.max(12, Math.min(ed.w, sc.clientWidth * k) * 0.25), hh = Math.max(12, Math.min(ed.h, sc.clientHeight * k) * 0.25);
  const cl = (v, m) => Math.max(0, Math.min(m - 1, Math.round(v)));
  const id = drNextId();
  const f = { id, panel: null, pts: [[cl(cx - hw, ed.w), cl(cy - hh, ed.h)], [cl(cx + hw, ed.w), cl(cy - hh, ed.h)], [cl(cx + hw, ed.w), cl(cy + hh, ed.h)], [cl(cx - hw, ed.w), cl(cy + hh, ed.h)]],
    width: 4, color: "#000000", cover: null, cover_width: 6 };
  await drSetFrames([...drCopy(ed.frames), f], id);
}
async function drShapeEdit(fn, merge = null) {
  const ed = DR.ed, s = drShape(); if (!s) return;
  const list = drCopy(ed.frames), f = list.find((x) => x.id === s.id);
  if (fn(f) === false) return;
  await drSetFrames(list, s.id, merge);
}
/** a step button (no drag needed): moves the chosen corner, else the whole shape, by 10 page pixels */
const drNudge = (key) => drShapeEdit((f) => {
  const ed = DR.ed, d = DR_ARROWS[key]; if (!d) return false;
  const cl = (p) => [Math.max(0, Math.min(ed.w - 1, p[0] + d[0] * 10)), Math.max(0, Math.min(ed.h - 1, p[1] + d[1] * 10))];
  if (ed.corner != null && f.pts[ed.corner]) f.pts[ed.corner] = cl(f.pts[ed.corner]);
  else f.pts = f.pts.map(cl);
}, `nudge:${DR.ed?.sel}:${DR.ed?.corner ?? "all"}`);
const drAddCorner = () => drShapeEdit((f) => {
  if (f.pts.length >= 24) return false;
  const k = DR.ed.corner ?? f.pts.length - 1, a = f.pts[k], b = f.pts[(k + 1) % f.pts.length];
  f.pts.splice(k + 1, 0, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); DR.ed.corner = k + 1;
});
const drDelCorner = () => drShapeEdit((f) => {
  if (f.pts.length <= 3) return false;
  const k = DR.ed.corner ?? f.pts.length - 1; f.pts.splice(k, 1); DR.ed.corner = Math.min(k, f.pts.length - 1);
});
async function drDelShape() {
  const ed = DR.ed, s = drShape(); if (!s) return;
  await drSetFrames(ed.frames.filter((f) => f.id !== s.id), null);
}
/** The colour of the page at a point becomes the colour in use; where the point lies on a line, the status also says how
 * wide the line is and offers that width for the brush (to redraw a piece of an erased edge with the same pen). */
async function drPickAt(pt) {
  const r = await drCall("pick", { x: pt.x, y: pt.y });
  DR.picking = false; drSetColor(r.color);
  $("#dr-stage")?.classList.remove("picking"); drChips();
  const w = Math.round(Number(r.width));
  const c = r.color;
  if (w >= 1 && w <= 200) drStatus(() => dt("st.pickedW", { c, w }), false, { label: () => dt("useWidth", { w }), run: () => drUseWidth(w) });
  else drStatus(() => dt("st.picked", { c }));
}
/** "From the page" (the options, the key I on the page): the next click on the page takes its colour; again = not after all */
function drPickStart() {
  if (!DR.ed?.ready) return;
  DR.picking = !DR.picking;
  $("#dr-stage")?.classList.toggle("picking", DR.picking);
  if (DR.picking) drPopAside();   // (the page is clicked next)
  drStatus(DR.picking ? () => dt("st.pickNow") : "");
}
/** "Use 4 px": the brush gets the width of the line the colour was taken from */
function drUseWidth(w) {
  DR.size = Math.max(1, Math.min(200, Math.round(w)));
  if (DR.tool !== "brush") drTool("brush"); else { drOpts(); drBar(); }
  drStatus("");
  $("#dr-stage")?.focus({ preventScroll: true });
}
function drSetColor(c) {
  c = String(c || "").toLowerCase(); if (!DR_HEX.test(c)) return;
  DR.color = c; if ($("#dr-color")) $("#dr-color").value = c;
  document.querySelectorAll("#dr-opts .dr-sw").forEach((b) => b.setAttribute("aria-pressed", b.dataset.c === c ? "true" : "false"));
  drChips();
}

// ---------------------------------------------------------------- save, 🗑, the store's newer drawing
async function drSave() {
  const ed = DR.ed; if (!ed?.ready) return false;
  drStatus(() => dt("st.saving"));
  const top = drTop(ed);
  try {
    const enc = await drCall("encode");
    const body = (base) => ({ base_rev: base, w: ed.w, h: ed.h, frames: drCopy(ed.frames), layers: { mul: enc.mul, top: enc.top, frames: enc.frames } });
    let r;
    try { r = await window.drawStore.save(ed.job, ed.page, body(ed.rev)); }
    catch (e) {
      if (e.code !== "stale") throw e;
      if (!confirm(dt("stale.ask"))) { await drReload(); return false; }
      const cur = await window.drawStore.load(ed.job, ed.page);
      r = await window.drawStore.save(ed.job, ed.page, body(cur.rev));
    }
    ed.rev = r.rev; ed.saved = top; ed.staleSize = false;
    drTailCut(ed);
    drStored(ed, r.rev);
    drChanged(ed); drStatus(() => dt("st.saved"));
    window.histRefresh?.();   // the save is a step of the page's history now
    return true;
  } catch (e) {
    if (!e.stale) toast(() => dt("toast.saveFail", { msg: inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message }), true);
    drStatus("");
    return false;
  }
}
/** the store holds rev now: the viewer's list follows */
function drStored(ed, rev) {
  if (!inCloud() && MG.job?.id === ed.job) { const p = MG.job.pages.find((x) => x.name === ed.page); if (p) p.draw = rev; }
  drForget(ed.job, ed.page);
}
/** load the stored drawing (the other one, after a stale save): this page's unsaved drawing and its history go */
async function drReload() {
  const old = DR.ed; if (!old) return;
  const ed = drNewEd(MG.job.pages[old.idx] || { name: old.page, v: old.v });
  ed.idx = old.idx; DR.ed = ed;
  if (old.wasDirty && !old.other && !window.frApplyFields?.()) MG.dirty.delete(old.idx);
  await drLoad(ed);
  if (DR.open) drMount();
  drBar(); drControls();
}
async function drClear() {
  const ed = DR.ed; if (!ed?.ready || !confirm(dt("clear.ask"))) return;
  try {
    const r = await window.drawStore.clear(ed.job, ed.page);
    const all = [0, 0, ed.w, ed.h], none = { n: ed.w * ed.h, runs: new Uint32Array([ed.w * ed.h, 0]) };
    const res = await drCall("put", { parts: [{ layer: "mul", bbox: all, data: none }, { layer: "top", bbox: all, data: none }] });
    drShowParts(ed, res.parts);
    // with a stored history ↶ undoes the removal there; without one it comes back as an unsaved in-tab step
    if (!drHist(ed)) drPush(ed, { parts: drBefore(res.parts), list: drCopy(ed.frames), sel: ed.sel });
    ed.frames = []; ed.sel = null; ed.corner = null;
    await drFramesRender(ed);
    ed.rev = r.rev; ed.saved = drTop(ed); ed.staleSize = false;
    drTailCut(ed);
    drStored(ed, 0);
    drChanged(ed); drOpts(); drStatus(() => dt("toast.removed"));
    window.histRefresh?.();
    toast(tLater(dt, "toast.removed"));
  } catch (e) { if (!e.stale) toast(tLater(dt, "toast.saveFail", { msg: e.message }), true); }
}
/** 💾 Apply of the lines (projects.js mgApply) saves unsaved drawing first; false = it could not, Apply waits. */
window.drBeforeApply = async () => (drDirty() ? drQ(() => (DR.ed?.ready && drTop(DR.ed) === DR.ed.saved ? true : drSave())) : true);   // (a fill that found nothing: nothing to save)
/** 💾 Apply saved the drawing and had nothing else to do: said here when Draw, whose own line says it, is closed */
window.drSaid = () => { if (!DR.open) toast(() => dt("st.saved")); };

// ---------------------------------------------------------------- the tools inside ✎ Edit mode (web/reader.js #ed)
// Draw has no window of its own: the rail (a phone: the tool row) becomes the drawing tools and ends with "Done drawing",
// row 1 stays (its Undo / Redo take the strokes first, its Apply saves the drawing too), and the page keeps its size and
// its place: the stage lies exactly over the translated picture and shares the page area's scroll (drPlace). The chosen
// tool's options stand in a small panel beside the rail (drPop).
const DR_TOOLS = ["fill", "brush", "eraser", "frames", "pan"];
const DR_ICON = {
  fill: '<path d="m5 11 7-7 7 7-7 7z"/><path d="M20 15c0 2-1 3-1 4a1 1 0 0 0 2 0c0-1-1-2-1-4"/>',
  brush: '<path d="M4 20c2 0 4-1 4-3a2 2 0 0 0-4 0c0 1-1 2-2 2"/><path d="M9.5 14.5 20 4"/>',
  eraser: '<path d="M7 20h12"/><path d="m4 14 9-9 6 6-9 9H7z"/>',
  frames: '<rect x="3" y="4" width="8" height="7"/><rect x="13" y="4" width="8" height="7"/><rect x="3" y="13" width="18" height="7"/>',
  pan: '<path d="M12 3v18"/><path d="M3 12h18"/><path d="m9 6 3-3 3 3"/><path d="m9 18 3 3 3-3"/><path d="m6 9-3 3 3 3"/><path d="m18 9 3 3-3 3"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>',
  save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><path d="M8 20v-6h8v6"/>',
  clear: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>',
  close: '<path d="m5 13 4 4L19 7"/>',
};
const drIcon = (k) => `<svg class="dr-ic" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${DR_ICON[k]}</svg>`;
function drBuild() {
  if (DR.built) return;
  DR.built = true;
  const box = document.createElement("div");
  box.id = "dr-ed"; box.className = "dr-ed"; box.hidden = true;
  box.setAttribute("role", "group");
  const btn = (id, cls = "") => `<button type="button" id="dr-${id}"${cls ? ` class="${cls}"` : ""}>${drIcon(id)}<span></span></button>`;
  box.innerHTML = `<div class="dr-rail" id="dr-bar" role="toolbar">
      <span class="dr-tools" id="dr-tools">${DR_TOOLS.map((k) => `<button type="button" data-tool="${k}">${drIcon(k)}<span></span></button>`).join("")}</span>
      <button type="button" id="dr-col" aria-controls="dr-pop" aria-expanded="false"><i class="dr-chip" aria-hidden="true"></i><span></span></button>
      <button type="button" id="dr-sz" aria-controls="dr-pop" aria-expanded="false"><b class="dr-chip-n" aria-hidden="true"></b><span></span></button>
      <span class="dr-more" id="dr-more"><span class="dr-zoom" id="dr-zoom" role="group">${DR_ZOOMS.map((z) => `<button type="button" data-zoom="${z}">×${z}</button>`).join("")}</span>
      ${btn("undo")}${btn("redo")}${btn("save")}${btn("clear", "danger")}</span>
      ${btn("close", "dr-done")}</div>
    <div class="dr-pop" id="dr-pop" role="group" hidden><div class="dr-opts" id="dr-opts"></div></div>
    <div class="dr-scroll" id="dr-scroll"><div class="dr-room" id="dr-room"></div><div class="dr-stage" id="dr-stage" tabindex="0"></div></div>
    <p class="dr-status" id="dr-status" role="status" aria-live="polite"></p>`;
  $("#ed-tools").after(box);
  $$("#dr-tools [data-tool]").forEach((b) => { b.onclick = () => drTool(b.dataset.tool, b); });
  $$("#dr-zoom [data-zoom]").forEach((b) => { b.onclick = () => drZoom(+b.dataset.zoom); });
  $("#dr-col").onclick = () => drPopFor($("#dr-col"), DR.tool === "frames" ? "#dr-fc" : '#dr-opts .dr-sw[aria-pressed="true"], #dr-color');
  $("#dr-sz").onclick = () => drPopFor($("#dr-sz"), DR.tool === "frames" ? "#dr-fw" : DR.tool === "eraser" ? "#dr-esize" : "#dr-size");
  $("#dr-undo").onclick = () => drQ(() => drUndoAny(false));
  $("#dr-redo").onclick = () => drQ(() => drUndoAny(true));
  $("#dr-save").onclick = () => drQ(() => (drDirty() || DR.ed?.staleSize ? drSave() : true));   // (pressed twice: one save, one step to undo)
  $("#dr-clear").onclick = () => drQ(() => drClear());
  $("#dr-close").onclick = () => ovClose("dr-ed");
  // drMore: are there tools behind Done drawing? (web/draw.css .more; its height differs by language, so not in CSS alone)
  const bar = $("#dr-bar"), drMore = () => bar.classList.toggle("more", (edPhone() ? bar.scrollWidth - bar.clientWidth - bar.scrollLeft : bar.scrollHeight - bar.clientHeight - bar.scrollTop) > 4);
  bar.addEventListener("scroll", drMore, { passive: true });
  if (typeof ResizeObserver === "function") { const ro = new ResizeObserver(drMore); ro.observe(bar); $$("#dr-bar button").forEach((b) => ro.observe(b)); }
  const st = $("#dr-stage"), sc = $("#dr-scroll"), pa = $("#ed-page");
  st.addEventListener("pointerdown", drDown);
  st.addEventListener("pointermove", drMove);
  st.addEventListener("pointerup", drUp);
  st.addEventListener("pointercancel", drUp);
  st.addEventListener("keydown", drStageKey);
  st.addEventListener("focus", () => { if (!DR.cur && DR.ed?.ready) { DR.cur = [Math.round(DR.ed.w / 2), Math.round(DR.ed.h / 2)]; } drCursor(); });
  st.addEventListener("blur", () => drCursor());
  $("#dr-opts").addEventListener("input", drOptInput);
  $("#dr-opts").addEventListener("change", drOptInput);
  $("#dr-opts").addEventListener("click", drOptClick);
  // ×1: one scroll for the page area and the stage over it
  const same = (from, to) => { if (DR.open && DR.zoom === 1 && Math.abs(from.scrollTop - to.scrollTop) >= 1) to.scrollTop = from.scrollTop; };
  sc.addEventListener("scroll", () => same(sc, pa), { passive: true });
  pa.addEventListener("scroll", () => same(pa, sc), { passive: true });
  // row 1's Undo / Redo (and the drawer's): the strokes not saved yet first, then the page's saved steps (drUndoAny)
  $("#ed-top").addEventListener("click", (e) => {
    const b = DR.open ? e.target.closest?.("#hi-undo, #hi-redo, #hi-pop-undo, #hi-pop-redo") : null; if (!b) return;
    e.stopPropagation();
    drQ(() => drUndoAny(/redo$/.test(b.id)));
  }, true);
  // the lines are for the text: a press there ends Draw and does what it does (the strokes stay, as an unsaved change)
  $("#ed-lines").addEventListener("click", (e) => { if (DR.open && e.target !== e.currentTarget) ovClose("dr-ed", false); }, true);
  OV.onClose["dr-ed"] = drClosed;
  const again = () => { drPlace(); drPopPlace(); };   // (the options too: a window turned into a phone's has another place for them)
  window.addEventListener("resize", again);
  if (typeof ResizeObserver === "function") new ResizeObserver(again).observe(pa);
}
const drWord = (b, s) => { const x = b.querySelector("span"); if (x.textContent !== s) x.textContent = s; };
/** a tool's name on the rail: a very long word may break at its joint (a soft hyphen), so all the names there keep readable letters */
const drToolWord = (k) => dt("tool." + k).replace(/Rahmen(?=formen)|Preenchi(?=mento)|Прокручу(?=вання)/, "$&\u00ad");
/** the words on the rail, for its width (web/reader.js edRailFit): it is the same with Draw on and off */
window.drRailWords = () => (drStoreOk() ? [...DR_TOOLS.map(drToolWord), ...["color", "size", "save", "clear", "done"].map((k) => dt(k))] : []);
function drTexts() {
  if (!DR.built) return;
  $("#dr-ed").setAttribute("aria-label", dt("sw.draw"));
  $("#dr-bar").setAttribute("aria-label", dt("ed.tools"));
  $$("#dr-tools [data-tool]").forEach((b) => {
    const k = b.dataset.tool; drWord(b, drToolWord(k)); b.title = dt("tool." + k + "Title");
    b.classList.toggle("on", DR.tool === k); b.setAttribute("aria-pressed", DR.tool === k ? "true" : "false");
  });
  for (const k of ["undo", "redo", "save", "clear"]) { const b = $("#dr-" + k); drWord(b, dt(k)); b.title = dt(k + "Title"); }
  drWord($("#dr-close"), dt("done")); $("#dr-close").title = dt("done") + " (Esc)";
  drWord($("#dr-col"), dt("color")); drWord($("#dr-sz"), dt("size"));
  $("#dr-zoom").setAttribute("aria-label", dt("zoom"));
  $$("#dr-zoom [data-zoom]").forEach((b) => { b.title = dt("zoomTitle", { n: b.dataset.zoom }); });
  $("#dr-stage").setAttribute("aria-label", dt("ed.stage"));
  drOpts(); drBar(); drStatusShow();
}
function drBar() {
  if (!DR.built || !DR.open) return;
  const ed = DR.ed, ok = !!ed?.ready;
  // the unsaved steps, else the page's stored history (locked: its title says why)
  const hs = ok ? drHist(ed) : null, lock = hs?.locked || "";
  const can = (tail, stored) => ok && (tail.length > 0 || (!!hs && !lock && !!stored));
  $("#dr-undo").disabled = !can(ok ? ed.undo : [], hs?.can_undo); $("#dr-redo").disabled = !can(ok ? ed.redo : [], hs?.can_redo);
  const why = lock && typeof histLockTitle === "function" ? histLockTitle(lock) : "";
  $("#dr-undo").title = why && ok && !ed.undo.length ? why : dt("undoTitle");
  $("#dr-redo").title = why && ok && !ed.redo.length ? why : dt("redoTitle");
  // row 1 has its Undo / Redo: they follow the drawing; without them (a page without a history) the rail has its own
  const row1 = !!$("#hi-ctl") && !$("#hi-ctl").hidden;
  for (const k of ["undo", "redo"]) {
    const own = $("#dr-" + k), b = $("#hi-" + k);
    own.hidden = row1;
    if (row1) { b.disabled = own.disabled || (typeof HI !== "undefined" && HI.busy); b.title = own.title; }
  }
  if (row1 && typeof histPopButtons === "function") histPopButtons();
  $("#dr-save").disabled = !ok || (!drDirty(ed) && !ed.staleSize);
  $("#dr-clear").disabled = !ok || (!ed.rev && !drDirty(ed));
  drChips();
  // a focused button that just went off (↶ at the first step): the focus moves on instead of leaving the tools
  const a = document.activeElement;
  if (a?.disabled && $("#dr-ed").contains(a)) ((a.id === "dr-undo" && !$("#dr-redo").disabled ? $("#dr-redo") : a.id === "dr-redo" && !$("#dr-undo").disabled ? $("#dr-undo") : null) || $("#dr-stage")).focus({ preventScroll: true });
}
/** Colour and Size on the rail show what the tool draws with now (Frame shapes: the chosen shape's line) */
function drChips() {
  if (!DR.built) return;
  const s = DR.tool === "frames" ? drShape() : null, c = $("#dr-col"), z = $("#dr-sz");
  const col = DR.tool === "fill" || DR.tool === "brush" ? DR.color : s ? s.color : "";
  const n = DR.tool === "brush" ? DR.size : DR.tool === "eraser" ? DR.esize : s ? Math.round(s.width) : 0;
  c.disabled = !col; c.querySelector("i").style.background = DR_HEX.test(col) ? col : "transparent";
  z.disabled = !n; z.querySelector("b").textContent = n ? String(n) : "–";
  c.setAttribute("aria-label", dt("color") + (col ? " " + col : "")); z.setAttribute("aria-label", dt("size") + (n ? ` ${n} px` : ""));
  $$("#dr-zoom [data-zoom]").forEach((b) => { const on = +b.dataset.zoom === DR.zoom; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false"); });
}
/** The status line; msg = a recipe (web/i18n.js tSay: a new page language words it again) or ""; act = {label, run}: one
 *  button after the words (the picked line's width for the brush), its label a recipe too; quiet: read out, not shown.
 *  It floats at the page area's foot and goes after a few seconds, unless it asks for something. */
function drStatus(msg, warn = false, act = null, quiet = false, stay = false) {
  const s = $("#dr-status"); if (!s) return;
  const say = msg || (DR.ed?.staleSize ? () => dt("st.staleSize") : "");
  const w = document.createElement("span");
  s.replaceChildren(w); tSay(w, say); s.classList.toggle("warn", !!warn || (!msg && !!DR.ed?.staleSize));
  DR.quiet = quiet; drStatusShow(!warn && !act && !stay && !DR.picking && !(!msg && DR.ed?.staleSize) ? 4000 : 0);
  if (!msg || !act) return;
  const b = document.createElement("button");
  b.type = "button"; b.className = "ghost sm"; b.id = "dr-usew"; tSay(b, act.label); b.onclick = act.run;
  s.append(" ", b);
}
function drStatusShow(ms = null) {
  const s = $("#dr-status"); if (!s) return;
  if (ms != null) { clearTimeout(DR.said); DR.said = ms ? setTimeout(() => { DR.said = 0; s.classList.remove("on"); }, ms) : 0; }
  if (ms != null) s.classList.toggle("on", !!s.textContent && !DR.quiet);
}
// the options of the tool in use
function drColorRow() {
  return `<span class="dr-row dr-colors" role="group" aria-label="${esc(dt("color"))}">`
    + DR_SWATCHES.map((c) => `<button type="button" class="dr-sw" data-c="${c}" aria-pressed="${c === DR.color}" aria-label="${esc(dt("swatch", { c }))}" title="${c}"></button>`).join("")
    + `</span><span class="dr-row"><label class="inline">${esc(dt("colorField"))} <input type="color" id="dr-color" value="${DR_HEX.test(DR.color) ? DR.color : "#000000"}"></label>`
    + `<button type="button" class="ghost sm" id="dr-pick" title="${esc(dt("pickTitle"))}">${esc(dt("pick"))}</button></span>`;
}
const drStraightSw = () => `<label class="inline dr-straight" title="${esc(dt("straightTitle"))}"><input type="checkbox" id="dr-straight"${DR.straight ? " checked" : ""}> ${esc(dt("straight"))}</label>`;
const drRange = (id, label, min, max, v, title = "") => `<label class="inline dr-range"${title ? ` title="${esc(title)}"` : ""}>${esc(label)} <input type="range" id="${id}" min="${min}" max="${max}" step="1" value="${Number(v)}"> <output id="${id}-v">${Number(v)}</output></label>`;
const drRadios = (name, legend, list, cur) => `<fieldset class="dr-radio"><legend>${esc(legend)}</legend>`
  + list.map(([v, k]) => `<label class="inline" title="${esc(dt(k + "Title"))}"><input type="radio" name="${name}" value="${v}"${cur === v ? " checked" : ""}> ${esc(dt(k))}</label>`).join("") + "</fieldset>";
function drOpts() {
  const o = $("#dr-opts"); if (!o || !DR.open) return;
  const ed = DR.ed, focusId = document.activeElement && o.contains(document.activeElement) ? document.activeElement.id : "";
  let h = "";
  if (DR.tool === "fill") h = drColorRow() + drRange("dr-gap", dt("gap"), 0, 12, DR.gap, dt("gapTitle")) + drRadios("dr-mode", dt("mode"), [["keep", "mode.keep"], ["cover", "mode.cover"]], DR.mode);
  else if (DR.tool === "brush") h = drColorRow() + drRange("dr-size", dt("size"), 1, 200, DR.size) + drStraightSw();
  else if (DR.tool === "eraser") h = drRadios("dr-ekind", dt("ekind"), [["paper", "ekind.paper"], ["edits", "ekind.edits"]], DR.ekind) + drRange("dr-esize", dt("size"), 1, 200, DR.esize) + drStraightSw();
  else if (DR.tool === "frames" && ed) {
    const s = drShape(), panels = drPanels();
    h = `<label class="inline">${esc(dt("shape"))} <select id="dr-shape"><option value="">${esc(dt("shape.none"))}</option>`
      + ed.frames.map((f, i) => `<option value="${Number(f.id)}"${f.id === ed.sel ? " selected" : ""}>${esc(f.panel != null ? dt("shape.panel", { n: i + 1, p: Number(f.panel) }) : dt("shape.n", { n: i + 1 }))}</option>`).join("") + "</select></label>"
      + (panels.length ? `<label class="inline">${esc(dt("panel"))} <select id="dr-panel">${panels.map((b, i) => `<option value="${i}">${esc(dt("panel.n", { n: i + 1 }))}</option>`).join("")}</select></label>`
        + `<button type="button" class="ghost sm" id="dr-from" title="${esc(dt("fromPanelTitle"))}">${esc(dt("fromPanel"))}</button>`
        + `<label class="inline"><input type="checkbox" id="dr-fcover"${DR.fcover === false ? "" : " checked"}> ${esc(dt("cover"))}</label>`
        : `<span class="hint">${esc(dt("panel.none"))}</span>`)
      + `<button type="button" class="ghost sm" id="dr-newshape" title="${esc(dt("newShapeTitle"))}">${esc(dt("newShape"))}</button>`
      + (s ? `<button type="button" class="ghost sm" id="dr-addc" title="${esc(dt("addCornerTitle"))}"${s.pts.length >= 24 ? " disabled" : ""}>${esc(dt("addCorner"))}</button>`
        + `<button type="button" class="ghost sm" id="dr-delc" title="${esc(dt("delCornerTitle"))}"${s.pts.length <= 3 ? " disabled" : ""}>${esc(dt("delCorner"))}</button>`
        + `<button type="button" class="ghost sm danger" id="dr-delshape" title="${esc(dt("delShapeTitle"))}">${esc(dt("delShape"))}</button>`
        + `<span class="dr-nudge" role="group" aria-label="${esc(dt("nudge.label"))}">${[["ArrowLeft", "left", "←"], ["ArrowUp", "up", "↑"], ["ArrowDown", "down", "↓"], ["ArrowRight", "right", "→"]]
          .map(([k, w, a]) => `<button type="button" class="ghost sm" id="dr-nudge-${w}" data-nudge="${k}" aria-label="${esc(dt("nudge." + w))}" title="${esc(dt("nudge." + w))}">${a}</button>`).join("")}</span>`
        + drRange("dr-fw", dt("width"), 1, 60, Math.round(s.width))
        + `<label class="inline">${esc(dt("fcolor"))} <input type="color" id="dr-fc" value="${DR_HEX.test(s.color) ? s.color : "#000000"}"></label>` : "");
  } else if (DR.tool === "pan") h = `<span class="hint">${esc(dt("tool.panTitle"))}</span>`;
  o.innerHTML = h;
  o.querySelectorAll(".dr-sw").forEach((b) => { b.style.background = b.dataset.c; });
  if (focusId && $("#" + focusId)) $("#" + focusId).focus();
  drChips(); drPopPlace();
  drShapes();
}
function drOptInput(e) {
  const el = e.target, v = el.value;
  if (el.id === "dr-color" && e.type === "input") drSetColor(v);
  else if (el.id === "dr-gap") { DR.gap = +v; $("#dr-gap-v").textContent = v; }
  else if (el.id === "dr-size") { DR.size = +v; $("#dr-size-v").textContent = v; }
  else if (el.id === "dr-esize") { DR.esize = +v; $("#dr-esize-v").textContent = v; }
  else if (el.name === "dr-mode") DR.mode = v;
  else if (el.name === "dr-ekind") DR.ekind = v;
  else if (el.id === "dr-fcover") DR.fcover = el.checked;
  else if (el.id === "dr-straight") DR.straight = el.checked;
  else if (el.id === "dr-shape" && e.type === "change") { DR.ed.sel = v === "" ? null : +v; DR.ed.corner = null; drOpts(); }
  else if (el.id === "dr-fw") { $("#dr-fw-v").textContent = v; if (e.type === "change") drWork(() => drShapeEdit((f) => { f.width = +v; f.cover_width = Math.max(f.cover_width, Math.min(120, +v + 2)); })); }
  else if (el.id === "dr-fc" && e.type === "change") drWork(() => drShapeEdit((f) => { f.color = String(v).toLowerCase(); }));
  if (el.id === "dr-size" || el.id === "dr-esize") drChips();
}
function drOptClick(e) {
  const b = e.target.closest("button"); if (!b) return;
  if (b.classList.contains("dr-sw")) drSetColor(b.dataset.c);
  else if (b.id === "dr-pick") drPickStart();
  else if (b.id === "dr-from") drWork(() => drFromPanel(+$("#dr-panel").value));
  else if (b.id === "dr-newshape") drWork(() => drNewShape());
  else if (b.id === "dr-addc") drWork(() => drAddCorner());
  else if (b.id === "dr-delc") drWork(() => drDelCorner());
  else if (b.id === "dr-delshape") drWork(() => drDelShape());
  else if (b.dataset.nudge) drWork(() => drNudge(b.dataset.nudge));
}
/** Choose a tool. btn = its button on the rail was pressed: its options open beside it, a press on the tool in use shows or
 *  hides them. */
function drTool(k, btn = null) {
  const again = DR.tool === k;
  DR.tool = k; DR.picking = false;
  const st = $("#dr-stage"); st.classList.toggle("pan", k === "pan"); st.classList.remove("picking");
  if (btn) drPop(k !== "pan" && !(again && DR.pop), k);
  drTexts();
}
// ---- the options panel beside the rail (a phone: under the tool row)
function drPop(on, by = "") {
  const p = $("#dr-pop"); if (!p) return;
  const back = !on && p.contains(document.activeElement);
  DR.pop = !!on; DR.popBy = on ? by : "";
  p.hidden = !on;
  for (const b of [$("#dr-col"), $("#dr-sz")]) b.setAttribute("aria-expanded", on ? "true" : "false");
  if (on) drPopPlace();
  else if (back) $("#dr-tools [data-tool].on")?.focus({ preventScroll: true });
}
/** Colour / Size on the rail: the panel opens at that field; pressed again it closes */
function drPopFor(b, field) {
  if (DR.pop && DR.popBy === b.id) { drPop(false); return; }
  drPop(true, b.id);
  $("#dr-pop").querySelector(field)?.focus({ preventScroll: true });
}
function drPopPlace() {
  const p = $("#dr-pop"), ed = $("#ed"); if (!DR.pop || !p || !ed) return;
  p.setAttribute("aria-label", dt("tool." + DR.tool));
  if (edPhone()) { p.style.top = ""; return; }
  const b = (/^dr-/.test(DR.popBy) && $("#" + DR.popBy)) || $("#dr-tools [data-tool].on"), e = ed.getBoundingClientRect();
  const low = $("#ed-top").offsetHeight + 6, top = b ? b.getBoundingClientRect().top - e.top : low;
  p.style.top = Math.round(Math.max(low, Math.min(top, e.height - p.offsetHeight - 8))) + "px";
}
/** The panel lies over the page (a phone, a wide page): the first stroke closes it. Frame shapes keep it (their corners and
 *  their fields are used in turns). */
function drPopAside() {
  if (!DR.pop || DR.tool === "frames") return;
  const a = $("#dr-pop").getBoundingClientRect(), b = $("#dr-stage").getBoundingClientRect();
  if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) drPop(false);
}
// ---- the stage over the page
/** the translated picture on the screen now (Side by side: the right one) */
const drPic = () => $("#mg-stage .mg-tr img[data-dr]");
/** ×1: the stage lies exactly on the translated picture and scrolls with the page area; ×2 and ×4 fill that area (Side by
 *  side: its right half) and scroll by themselves. at = the place of the page ([0..1, 0..1]) that comes to the middle. */
function drPlace(at = null) {
  const ed = DR.ed, sc = $("#dr-scroll"), st = $("#dr-stage"), room = $("#dr-room"), pa = $("#ed-page");
  if (!DR.open || !sc || !pa) return;
  if (DR.zoom > 1 && !at && ed?.ready) { drZoom(DR.zoom); return; }
  const im = drPic(), r = im?.getBoundingClientRect(), a = pa.getBoundingClientRect();
  if (im && !im.complete && DR.waits !== im) { DR.waits = im; im.addEventListener("load", () => { if (DR.waits === im) DR.waits = null; drPlace(); }, { once: true }); }
  st.hidden = !r || !r.width; if (st.hidden) return;
  const px = (el, k, v) => { const s = Math.round(v * 100) / 100 + "px"; if (el.style[k] !== s) el.style[k] = s; };
  const x0 = MG.view === "side" ? Math.max(0, Math.floor(r.left - a.left - ED_SIZE.gap / 2)) : 0, one = DR.zoom === 1;
  px(sc, "marginLeft", x0);
  sc.classList.toggle("one", one);
  if (one) {
    sc.style.overflow = getComputedStyle(pa).overflowY === "hidden" ? "hidden" : "auto";
    px(st, "left", r.left - a.left + pa.scrollLeft - x0); px(st, "top", r.top - a.top + pa.scrollTop);
    px(st, "width", r.width); px(st, "height", r.height);
    px(room, "width", Math.max(0, pa.scrollWidth - x0)); px(room, "height", pa.scrollHeight);
    sc.scrollTop = pa.scrollTop; sc.scrollLeft = 0;
    return;
  }
  sc.style.overflow = "auto";
  const W = Math.round(r.width * DR.zoom), H = Math.round((W * ed.h) / ed.w), left = Math.max(16, (sc.clientWidth - W) / 2), top = Math.max(16, (sc.clientHeight - H) / 2);
  px(st, "left", left); px(st, "top", top); px(st, "width", W); px(st, "height", H);
  px(room, "width", W + 32); px(room, "height", H + 32);
  if (at) { sc.scrollLeft = left + at[0] * W - sc.clientWidth / 2; sc.scrollTop = top + at[1] * H - sc.clientHeight / 2; }
}
function drZoom(z) {
  const ed = DR.ed, sc = $("#dr-scroll"), st = $("#dr-stage"); if (!ed?.ready) return;
  const a = sc.getBoundingClientRect(), r = st.getBoundingClientRect(), part = (p, q, n) => (n ? Math.max(0, Math.min(1, (p - q) / n)) : 0.5);
  const at = [part(a.left + sc.clientWidth / 2, r.left, r.width), part(a.top + sc.clientHeight / 2, r.top, r.height)];
  DR.zoom = DR_ZOOMS.includes(z) ? z : 1;
  drPlace(at);
  drChips(); drShapes(); drCursor();
}
/** the open page's picture and canvases into the stage */
function drMount() {
  const ed = DR.ed, st = $("#dr-stage"); if (!ed?.ready) return;
  const img = document.createElement("img");
  img.className = "dr-page"; img.alt = ""; img.draggable = false; img.src = ed.src;
  ed.cv.mul.className = "dr-l dr-mul"; ed.cv.top.className = "dr-l dr-top"; ed.cv.frames.className = "dr-l dr-frames"; ed.cv.prev.className = "dr-l dr-prev";
  const hd = document.createElement("div"); hd.className = "dr-handles"; hd.id = "dr-handles";
  const cur = document.createElement("div"); cur.className = "dr-cur"; cur.id = "dr-cur"; cur.hidden = true;
  st.replaceChildren(img, ed.cv.mul, ed.cv.top, ed.cv.frames, ed.cv.prev, hd, cur);
  drPlace(); drStatus(""); drBar(); drOpts(); drCursor();
}
/** Draw in the tools of ✎ Edit mode: the rail becomes the drawing tools; the page stays where it is. */
async function drOpen() {
  const p = mgCur(); if (!p?.done || !MG.job || !drStoreOk() || !ED.open) return;
  drBuild();
  // one thing at a time on the page: Find, the wait for a new text box and a phone's list of lines end
  window.fdClose?.(false);
  if (typeof MS !== "undefined" && MS.adding) msEndAdd();
  if (edPhone()) edSheet(false);
  if (MG.view === "src") edView("tr");   // (the drawing lies on the translated page)
  DR.open = true;
  $("#ed").classList.add("ed-draw");
  ovOpen("dr-ed");
  edBar();
  await drShow();
}
/** The page shown now goes into the stage: at the start, after a page turn, after its lines were lettered again. */
async function drShow() {
  const p = mgCur(); if (!p) return;
  if (DR.ed && (DR.ed.key !== drKey() || (DR.ed.ready && !drDirty(DR.ed) && !DR.drag && DR.ed.v !== p.v))) drDrop(true);   // (a stroke being drawn goes on)
  DR.shown = drKey() + "|" + p.v;
  $("#dr-stage").replaceChildren(); drPlace();
  if (!DR.ed) { const ed = DR.ed = drNewEd(p); ed.loading = drQ(() => drLoad(ed)); }
  const ed = DR.ed;
  drTexts(); drStatus(() => dt("st.loading"), false, null, false, true);
  try {
    await ed.loading;
    if (ed.v !== p.v) await drQ(() => drNewPage(ed));
  } catch (e) {
    if (DR.ed !== ed) return;
    toast(tLater(dt, "toast.loadFail", { msg: e.message }), true);
    if (drDirty(ed)) { if (DR.open) ovClose("dr-ed", false); } else drDrop();   // (strokes not saved stay with the page: Draw opens with them again)
    return;
  }
  if (DR.ed !== ed || !DR.open) return;
  drMount();
  if ((await drEngine()).kind !== "worker") drStatus(() => dt("st.slow"));
}
function drClosed() {
  DR.open = false; DR.picking = false; DR.shown = "";
  drCancelDrag(); drPop(false); drStatusShow(0);
  $("#dr-status").classList.remove("on"); $("#dr-stage").classList.remove("picking");
  $("#ed")?.classList.remove("ed-draw");
  drControls();
  drOverlays($("#mg-stage"));
  if (typeof histPaint === "function") histPaint();   // (row 1's Undo / Redo are the page's own again)
  if (ED.open) edBar();
}

// ---------------------------------------------------------------- the frame shapes on the stage
function drShapes() {
  const ed = DR.ed, hd = $("#dr-handles"); if (!hd || !ed?.ready) return;
  const s = DR.tool === "frames" ? drShape() : null;
  const focusK = document.activeElement?.closest?.(".dr-h")?.dataset.k;
  hd.innerHTML = s ? s.pts.map((p, k) => `<button type="button" class="dr-h${ed.corner === k ? " sel" : ""}" data-k="${k}" aria-label="${esc(dt("corner", { k: k + 1, n: ed.frames.indexOf(s) + 1 }))}"></button>`).join("") : "";
  if (s) hd.querySelectorAll(".dr-h").forEach((b) => { const p = s.pts[+b.dataset.k]; b.style.left = ((p[0] + 0.5) / ed.w) * 100 + "%"; b.style.top = ((p[1] + 0.5) / ed.h) * 100 + "%"; });
  if (focusK != null) hd.querySelector(`.dr-h[data-k="${focusK}"]`)?.focus({ preventScroll: true });
  drPrevShape(s);
}
function drPrevClear() { const ed = DR.ed; if (ed?.cv.prev) ed.cv.prev.getContext("2d").clearRect(0, 0, ed.w, ed.h); }
/** the chosen shape's outline (dashed; while a corner moves, the line itself) on the preview canvas */
function drPrevShape(s, live = false) {
  const ed = DR.ed; if (!ed?.cv.prev) return;
  drPrevClear(); if (!s) return;
  const x = ed.cv.prev.getContext("2d"), st = $("#dr-stage"), k = st && st.offsetWidth ? ed.w / st.offsetWidth : 1;
  x.save(); x.beginPath();
  s.pts.forEach(([px, py], i) => (i ? x.lineTo(px + 0.5, py + 0.5) : x.moveTo(px + 0.5, py + 0.5)));
  x.closePath();
  if (live) { x.lineJoin = "miter"; x.lineWidth = s.width; x.strokeStyle = s.color; x.stroke(); }
  x.setLineDash([6 * k, 4 * k]); x.lineWidth = Math.max(1, 2 * k); x.strokeStyle = "#0ea5e9"; x.stroke();
  x.restore();
}
function drHit(pt) {
  const ed = DR.ed, st = $("#dr-stage"), k = ed.w / st.offsetWidth;
  const seg = (p, a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy, u = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0; return Math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dy); };
  for (let i = ed.frames.length - 1; i >= 0; i--) {
    const f = ed.frames[i], P = [pt.x, pt.y];
    if (f.pts.some((a, j) => seg(P, a, f.pts[(j + 1) % f.pts.length]) <= f.width / 2 + 8 * k)) return f.id;
  }
  return null;
}

// ---------------------------------------------------------------- pointer (mouse, touch, pen) and keys
function drPt(e) {
  const ed = DR.ed, r = $("#dr-stage").getBoundingClientRect();
  return { x: ((e.clientX - r.left) * ed.w) / r.width - 0.5, y: ((e.clientY - r.top) * ed.h) / r.height - 0.5 };
}
function drDown(e) {
  const ed = DR.ed; if (!ed?.ready || (e.pointerType === "mouse" && e.button !== 0)) return;
  const two = DR.drag && DR.drag.id !== e.pointerId, finger = e.pointerType === "touch";
  if (two && finger && DR.how !== "touch") { e.preventDefault(); return; }   // (the hand on the glass: the pen's stroke goes on)
  // a second finger draws nothing and ends what the first one began; a pen ends the hand's and draws its own
  if (two && DR.how === "touch") drUp({ type: "pointercancel", pointerId: DR.drag.id });
  if (finger && (two || (e.isTrusted && !e.isPrimary))) { e.preventDefault(); return; }
  DR.how = e.pointerType;
  const st = $("#dr-stage");
  // "From the page" was chosen, or Alt is held: this click takes the page's colour there (nothing is drawn)
  drPopAside();
  if (DR.picking || e.altKey) { e.preventDefault(); const pt = drPt(e); drQ(() => drPickAt(pt)); return; }
  if (DR.tool === "pan") {
    if (e.pointerType !== "mouse") return;   // a finger scrolls by itself (touch-action)
    const sc = $("#dr-scroll"); DR.drag = { kind: "pan", id: e.pointerId, x: e.clientX, y: e.clientY, sl: sc.scrollLeft, stp: sc.scrollTop };
    st.setPointerCapture?.(e.pointerId); return;
  }
  e.preventDefault(); st.focus({ preventScroll: true });
  const pt = drPt(e);
  if (DR.tool === "fill") { drWork(() => drFill(pt.x, pt.y)); return; }
  if (DR.tool === "brush" || DR.tool === "eraser") {
    // line: a straight segment instead of the path (the switch, or Shift held); far: the pointer left the press point
    // (a press without that is a click: with `line` it joins the last stroke's end to the click)
    DR.drag = { kind: "stroke", id: e.pointerId, pts: [[pt.x, pt.y]], x0: e.clientX, y0: e.clientY, far: false, line: DR.straight || e.shiftKey, said: "" };
    try { st.setPointerCapture(e.pointerId); } catch (err) { /* let go already */ }
    drPrevStroke(); return;
  }
  if (DR.tool === "frames") {
    const h = e.target.closest(".dr-h"), s = drShape();
    if (h && s) {
      const k = +h.dataset.k; ed.corner = k;
      DR.drag = { kind: "corner", id: e.pointerId, k, x: e.clientX, y: e.clientY, p0: s.pts[k].slice(), work: drCopy(s), sc: ed.w / st.getBoundingClientRect().width };
      try { st.setPointerCapture(e.pointerId); } catch (err) { /* let go already */ }
      h.focus({ preventScroll: true }); drShapes(); return;
    }
    const id = drHit(pt);
    ed.sel = id; ed.corner = null; drOpts();
  }
}
function drMove(e) {
  const d = DR.drag; if (!d || e.pointerId !== d.id) return;
  if (d.kind === "pan") { const sc = $("#dr-scroll"); sc.scrollLeft = d.sl - (e.clientX - d.x); sc.scrollTop = d.stp - (e.clientY - d.y); return; }
  if (d.kind === "stroke") {
    const evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [e];
    for (const ce of evs.length ? evs : [e]) { const p = drPt(ce); d.pts.push([p.x, p.y]); }
    d.line = DR.straight || e.shiftKey;
    if (Math.hypot(e.clientX - d.x0, e.clientY - d.y0) >= 4) d.far = true;
    drPrevStroke(); return;
  }
  if (d.kind === "corner") {
    const ed = DR.ed, nx = Math.max(0, Math.min(ed.w - 1, d.p0[0] + (e.clientX - d.x) * d.sc)), ny = Math.max(0, Math.min(ed.h - 1, d.p0[1] + (e.clientY - d.y) * d.sc));
    d.work.pts[d.k] = [Math.round(nx * 2) / 2, Math.round(ny * 2) / 2];
    const b = $(`#dr-handles .dr-h[data-k="${d.k}"]`);
    if (b) { b.style.left = ((d.work.pts[d.k][0] + 0.5) / ed.w) * 100 + "%"; b.style.top = ((d.work.pts[d.k][1] + 0.5) / ed.h) * 100 + "%"; }
    drPrevShape(d.work, true);
  }
}
function drUp(e) {
  const d = DR.drag; if (!d || e.pointerId !== d.id) return;
  DR.drag = null;
  try { $("#dr-stage").releasePointerCapture(d.id); } catch (err) { /* released */ }
  if (e.type === "pointercancel") { drPrevClear(); drShapes(); return; }
  if (d.kind === "stroke") {
    const kind = DR.tool === "brush" ? "brush" : DR.ekind === "edits" ? "edits" : "paper";
    d.line = DR.straight || e.shiftKey;
    const pts = drLinePts(d, DR.ed), ch = drChunks(pts, kind === "brush" ? DR.size : DR.esize);
    if (DR.ed) DR.ed.last = pts[pts.length - 1].slice();   // (where Shift + click goes on from)
    drWork(() => drStroke(ch, kind));
  }
  if (d.kind === "corner") {
    const s = drShape();
    if (s && (d.work.pts[d.k][0] !== d.p0[0] || d.work.pts[d.k][1] !== d.p0[1])) drWork(() => drShapeEdit((f) => { f.pts[d.k] = d.work.pts[d.k]; }));
    else drShapes();
  }
}
function drCancelDrag() {
  const d = DR.drag; if (!d) return false;
  DR.drag = null;
  try { $("#dr-stage")?.releasePointerCapture(d.id); } catch (err) { /* released */ }
  drPrevClear(); drShapes();
  return true;
}
/** the points of a stroke: one every size / 6 px or so, in pieces of at most 2000 (the core's limit; pieces join at a point) */
function drChunks(pts, size) {
  const step = Math.max(0.5, size / 6), keep = [pts[0]];
  for (let i = 1; i < pts.length; i++) { const l = keep[keep.length - 1]; if (Math.hypot(pts[i][0] - l[0], pts[i][1] - l[1]) >= step || i === pts.length - 1) keep.push(pts[i]); }
  const out = [];
  for (let i = 0; i < keep.length; i += 1999) out.push(keep.slice(i, i + 2000));
  return out;
}
/** b as the end of a straight segment from a: within 4° of level or upright it is exactly level / upright */
function drSnap(a, b) {
  const dx = Math.abs(b[0] - a[0]), dy = Math.abs(b[1] - a[1]); if (!dx && !dy) return b;
  const deg = (Math.atan2(dy, dx) * 180) / Math.PI;
  return deg < 4 ? [b[0], a[1]] : deg > 86 ? [a[0], b[1]] : b;
}
/** The points a stroke is drawn with: the pointer's path, or (the "Straight line" switch, or Shift held) only its two
 * ends: a drag = from the first point to the last; a click = from the end of the last stroke to the click, so a round
 * edge is drawn in short pieces. The core draws two points as one straight line. */
function drLinePts(d, ed) {
  const first = d.pts[0], end = d.pts[d.pts.length - 1];
  if (!d.line) return d.pts;
  if (!d.far) return ed?.last ? [ed.last, drSnap(ed.last, first)] : [first];
  return [first, drSnap(first, end)];
}
function drPrevStroke() {
  const ed = DR.ed, d = DR.drag; if (!ed || !d) return;
  const x = ed.cv.prev.getContext("2d"), er = DR.tool === "eraser", pts = drLinePts(d, ed);
  drPrevClear();
  x.save(); x.lineCap = "round"; x.lineJoin = "round"; x.lineWidth = er ? DR.esize : DR.size;
  x.strokeStyle = er ? (DR.ekind === "edits" ? "rgba(236,72,153,.45)" : "rgba(255,255,255,.9)") : DR.color;
  x.beginPath(); pts.forEach(([px, py], i) => (i ? x.lineTo(px + 0.5, py + 0.5) : x.moveTo(px + 0.5, py + 0.5)));
  if (pts.length === 1) x.lineTo(pts[0][0] + 0.51, pts[0][1] + 0.5);
  x.stroke(); x.restore();
  // a straight segment says its length (only when the number changes: the status line is read out)
  const w = d.line && pts.length === 2 ? Math.round(Math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])) : null;
  if (w !== d.said) { d.said = w; drStatus(w == null ? "" : () => dt("st.straight", { w })); }
}
function drCursor() {
  const c = $("#dr-cur"), ed = DR.ed; if (!c || !ed?.ready) return;
  c.hidden = !DR.cur || document.activeElement !== $("#dr-stage");
  if (DR.cur) { c.style.left = ((DR.cur[0] + 0.5) / ed.w) * 100 + "%"; c.style.top = ((DR.cur[1] + 0.5) / ed.h) * 100 + "%"; }
}
const DR_ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
/** the stage by keyboard: arrows move the cross, Enter / Space use the tool there, Del removes the chosen shape;
 * on a corner: arrows move it by 1 px (Shift: 10 px) */
function drStageKey(e) {
  const ed = DR.ed; if (!ed?.ready || e.ctrlKey || e.metaKey || e.altKey) return;
  const h = e.target.closest?.(".dr-h"), done = () => { e.preventDefault(); e.stopPropagation(); };
  if (h && DR_ARROWS[e.key]) {
    done(); const k = +h.dataset.k, s = e.shiftKey ? 10 : 1, [ax, ay] = DR_ARROWS[e.key]; ed.corner = k;
    drWork(() => drShapeEdit((f) => { const p = f.pts[k]; f.pts[k] = [Math.max(0, Math.min(ed.w - 1, p[0] + ax * s)), Math.max(0, Math.min(ed.h - 1, p[1] + ay * s))]; }, `nudge:${ed.sel}:${k}`));
    return;
  }
  if ((e.key === "Delete" || e.key === "Backspace") && DR.tool === "frames" && drShape()) { done(); drWork(() => drDelShape()); return; }
  if (h) return;
  // I: take a colour from the page (the next click, or Enter at the cross); only while the page has the focus
  if (e.key === "i" || e.key === "I") { done(); drPickStart(); return; }
  const st = $("#dr-stage"), px = ed.w / st.offsetWidth;
  if (DR_ARROWS[e.key]) {
    done(); const s = Math.max(1, Math.round(8 * px)) * (e.shiftKey ? 5 : 1), [ax, ay] = DR_ARROWS[e.key];
    const c = DR.cur || [Math.round(ed.w / 2), Math.round(ed.h / 2)];
    DR.cur = [Math.max(0, Math.min(ed.w - 1, c[0] + ax * s)), Math.max(0, Math.min(ed.h - 1, c[1] + ay * s))];
    drCursor(); return;
  }
  if ((e.key === "Enter" || e.key === " ") && DR.cur) {
    done(); const pt = { x: DR.cur[0], y: DR.cur[1] };
    if (DR.picking) drQ(() => drPickAt(pt));
    else if (DR.tool === "fill") drWork(() => drFill(pt.x, pt.y));
    else if (DR.tool === "brush" || DR.tool === "eraser") {
      const kind = DR.tool === "brush" ? "brush" : DR.ekind === "edits" ? "edits" : "paper";
      // with the "Straight line" switch or Shift: a segment from the end of the last stroke to the cross
      const pts = drLinePts({ pts: [[pt.x, pt.y]], far: false, line: DR.straight || e.shiftKey }, ed);
      ed.last = pts[pts.length - 1].slice();
      drWork(() => drStroke([pts], kind));
    }
    else if (DR.tool === "frames") { ed.sel = drHit(pt); ed.corner = null; drOpts(); }
  }
}
function drBoxKey(e) {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || OV.open !== "dr-ed") return;
  const a = document.activeElement;
  if (a && !$("#dr-ed").contains(a) && (/TEXTAREA|SELECT/.test(a.tagName) || (a.tagName === "INPUT" && /^(text|search|number)$/.test(a.type)))) return;   // (a line's own text)
  const k = e.key.toLowerCase();
  if (k === "z" || k === "y") { e.preventDefault(); e.stopPropagation(); drQ(() => drUndoAny(k === "y" || e.shiftKey)); }
}

// ---------------------------------------------------------------- the hooks projects.js calls
function drControls() {
  const head = $("#mg-viewer .mg-edit-head"); if (!head) return;
  let c = $("#dr-ctl");
  if (!c) {
    c = document.createElement("span"); c.id = "dr-ctl"; c.className = "dr-ctl";
    c.innerHTML = `<button type="button" class="ghost sm" id="dr-open"></button><span class="dr-dot" id="dr-dot" hidden>●</span>`;
    head.appendChild(c);
    $("#dr-open").onclick = drOpen;
  } else if (c !== head.lastElementChild) head.appendChild(c);   // (after + Text box)
  const p = mgCur(), b = $("#dr-open");
  c.hidden = !drStoreOk();
  b.textContent = dt("sw.draw"); b.disabled = !p?.done; b.title = dt(p?.done ? "sw.drawTitle" : "sw.notYet");
  const dot = $("#dr-dot"); dot.hidden = !drDirty(); dot.title = dt("st.unsaved");
}
/** ✎ Edit mode opened or closed (web/reader.js rdBoxes): the 🎨 button follows. */
function drEdit() { drControls(); }
/** After every drawing of the viewer (projects.js mgRender): the 🎨 button, the layers over the translated page; the
 * page's unsaved drawing lives while the page is dirty. */
function drRender() {
  if (!DR.wired) {
    DR.wired = true;
    // Esc, one step at a time: a stroke or a corner drag that runs, the picking of a colour; the open history list; the
    // options; then Draw itself (app.js OV)
    // Ctrl+Z / Ctrl+Shift+Z (Ctrl+Y) anywhere while the editor is open (the focus may sit on a button that just went off)
    window.addEventListener("keydown", (e) => { if (DR.open) drBoxKey(e); });
    window.addEventListener("keydown", (e) => {
      if (!DR.open || e.key !== "Escape" || OV.open !== "dr-ed") return;
      if (drCancelDrag() || DR.picking) { DR.picking = false; $("#dr-stage")?.classList.remove("picking"); drStatus(""); }
      else if (typeof HI !== "undefined" && HI.pop) histPopClose(true);
      else if (DR.pop) drPop(false);
      else return;
      e.preventDefault(); e.stopPropagation();
    }, true);
    // a line edited while drawing is unsaved: saving the drawing must not mark the page clean
    const units = $("#mg-units");
    const other = () => { if (DR.ed) DR.ed.other = true; };
    units?.addEventListener("input", other); units?.addEventListener("change", other);
  }
  const ed = DR.ed;
  if (ed && (ed.key !== drKey() || (ed.wasDirty && !MG.dirty.has(ed.idx)))) drDrop(true);
  if (DR.open && DR.built) {
    // a page turn or a new lettering: Draw stays on, with the page shown now; no translated page in sight: it ends
    const p = mgCur();
    if (!ED.open || !p?.done || MG.view === "src") ovClose("dr-ed", false);
    else { if (DR.shown !== drKey() + "|" + p.v) drShow(); drTexts(); drPlace(); }
  }
  drControls();
  drOverlays($("#mg-stage"));
}
/** The page forgets the open project (projects.js mgWipe): nothing of it stays. */
function drWipe() {
  drDrop(); DR.lists.clear(); DR.cache.clear(); DR.cur = null;
  if (DR.built) $("#dr-stage").replaceChildren();
}
window.drRender = drRender;
window.drWipe = drWipe;
window.drOpen = drOpen;
window.drEdit = drEdit;

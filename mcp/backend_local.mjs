// SPDX-License-Identifier: AGPL-3.0-only
// Route A's back end for the local app: the tool functions of tools.mjs carried out against `python -m transapp`'s HTTP API
// (docs/CONTRACT.md §5). No account, no gates: the local server's optional access key (server.token) is the only key.
// Every server refusal becomes a ToolError with a code of docs/MCP.md "Errors"; the server's own sentence is kept.
import { ToolError } from "./tools.mjs";
import { decodePNG, encodePNG } from "./draw_core.mjs";

const enc = encodeURIComponent;
const LAYERS = ["mul", "top"];   // the pixel layers a tool changes; the frames layer is drawn from the shape list
// Every request says it comes from the user's agent: the page's history labels a step "Agent", a change of a marked
// line marks it done, and the page shows that an agent is connected (the reading requests count for that). A label, not
// a permission to do more: the marks routes give a request with it less (an agent may only answer a mark).
const WHO = { "X-Willtoon-Who": "agent" };

/** A zip's own entry names, read from its central directory — the record the writer puts at the end, so it is there
 *  even when the file was streamed. No entry is unpacked. null when the directory cannot be read with certainty (not a
 *  zip, a damaged one, zip64's placeholders, a record cut off): the caller then says nothing about the archive's
 *  contents rather than guess. Only the names are needed (the layered export's <page>.psd / .psb and MISSING.txt); the
 *  bytes themselves are the app's and are saved as they came. */
function zipEntries(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (b.length < 22) return null;
  const u16 = (o) => b[o] | (b[o + 1] << 8), u32 = (o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
  // the end-of-central-directory record: 22 bytes plus a comment of at most 65535
  let e = -1;
  for (let i = b.length - 22, end = Math.max(0, b.length - (22 + 0xffff)); i >= end; i--) if (u32(i) === 0x06054b50) { e = i; break; }
  if (e < 0) return null;
  const count = u16(e + 10), start = u32(e + 16);
  if (count === 0xffff || start === 0xffffffff) return null;   // zip64: the real values are in another record
  const out = [];
  for (let i = 0, o = start; i < count; i++) {
    if (o + 46 > b.length || u32(o) !== 0x02014b50) return null;
    const n = u16(o + 28), extra = u16(o + 30), comment = u16(o + 32);
    if (o + 46 + n > b.length) return null;
    out.push(new TextDecoder().decode(b.subarray(o + 46, o + 46 + n)));
    o += 46 + n + extra + comment;
  }
  return out;
}

/** What an agent tells its user when no app answers: many who add the connector from a list have not installed the app. */
const notRunning = (base) => `Willtoon does not answer at ${base}. If the app is on this computer, start it (its start file, or `
  + "python -m transapp) and ask again; an app at another address: --server. Not installed yet? It is free and open source, for a PC "
  + "with Windows or Linux and an NVIDIA graphics card. On any other computer Willtoon runs in the browser: https://willtoon.com. "
  + "Both ways, step by step: https://willtoon.com/connect";

/** server: "http://127.0.0.1:8190"; token: the server's access key or "". */
export function localBackend({ server, token = "" }) {
  const base = String(server).replace(/\/+$/, "");
  const auth = token ? { Authorization: "Bearer " + token } : {};

  async function call(method, path, { json, form, bytes = false } = {}) {
    const opts = { method, headers: { ...auth, ...WHO } };
    if (json !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(json); }
    if (form) opts.body = form;
    let r;
    try { r = await fetch(base + path, opts); }
    catch (e) { throw new ToolError("server_unreachable", notRunning(base)); }
    if (r.ok) {
      if (bytes) return { bytes: new Uint8Array(await r.arrayBuffer()), type: r.headers.get("content-type") || "", disposition: r.headers.get("content-disposition") || "",
        crop: r.headers.get("x-willtoon-crop") || "" };
      return r.json();
    }
    let msg = "", code = "", locked = "";
    try {
      const b = await r.json();
      msg = String(b.error?.message || b.error || ""); code = String(b.code || ""); locked = String(b.locked || "");
    } catch (e) { msg = ""; }
    msg = msg || `the app answered ${r.status}`;
    // 🎨 the drawing routes: changed meanwhile (read again)
    if (r.status === 409 && code === "stale") throw new ToolError("stale", msg);
    // ↶ ↷ the page's history (CONTRACT §5 …/history/{page}): tools.mjs turns these into sentences
    if (r.status === 409 && (code === "no_undo" || code === "no_redo")) throw new ToolError(code, msg);
    if (r.status === 409 && code === "history_locked") throw new ToolError("history_locked", msg, { locked: locked || "running" });
    // 📚 a layered-PSD download (CONTRACT §5 …/download?what=psd): nothing to export, too many pages for one build, the
    // build's time limit, or the picture gate busy. The app's own sentence is kept; the code is the one docs/MCP.md gives
    // an agent for it (too_many / too_slow are limits: too_big, so the agent knows to ask for fewer pages).
    if (r.status === 409 && code === "not_ready") throw new ToolError("nothing_to_do", msg);
    if ((r.status === 400 && (code === "too_many" || code === "too_big"))
        || (r.status === 504 && code === "too_slow")) throw new ToolError("too_big", msg);
    // a line whose id cannot name a layer (an over-long or control-character id): the request's own content is wrong
    if (r.status === 400 && code === "bad_line") throw new ToolError("bad_arguments", msg);
    // ☑ the marks routes (transapp/marks.py MarkError): the agent's own argument is wrong
    if (r.status === 400 && (code === "bad_input" || code === "too_long")) throw new ToolError("bad_arguments", msg);
    // 🤖 a lettering the app refuses (transapp/letter_write.LetterRefused): the agent's arguments, or SVG switched off
    if (r.status === 400 && (code === "bad_arguments" || code === "not_available")) throw new ToolError(code, msg);
    if (r.status === 409 && code === "page_waiting") throw new ToolError("page_waiting", msg);
    if ((r.status === 503 || r.status === 409) && code === "busy") throw new ToolError("busy", msg);
    // the machine the app runs on has not the package the export imports: the agent's own machine cannot fix it, so the
    // app's sentence (which package, and to run the installer) is passed on as it is
    if (r.status === 501 && code === "missing_library") throw new ToolError("not_available", msg);
    if (r.status === 401) throw new ToolError("unauthorized", "the app needs its access key: start the bridge with --token or WILLTOON_TOKEN");
    if (r.status === 404) throw new ToolError("not_found", msg);
    if (r.status === 413) throw new ToolError("too_big", msg);
    if (r.status >= 500) throw new ToolError("server_error", msg);
    // the server's fixed sentences (transapp/jobs.py NOT_NOW, LINKS_OFF, "stop the project first", edit while at work)
    if (/being worked on right now|stop the project first/.test(msg)) throw new ToolError("busy", msg);
    if (/switched off/.test(msg)) throw new ToolError("not_available", msg);
    // 📛 the names list's limits (transapp/names.py): the agent's own argument is wrong
    if (/^names?: (1 to \d+ characters|at most \d+)/.test(msg)) throw new ToolError("bad_arguments", msg);
    throw new ToolError("refused", msg);
  }
  const post = (path, json = {}) => call("POST", path, { json });
  const ch = (id, rest = "") => `/api/projects/${enc(id)}${rest}`;
  const drawPath = (id, page) => ch(id, `/draw/${enc(page)}`);
  async function png(path) {
    const r = await call("GET", path, { bytes: true });
    try { return decodePNG(r.bytes); } catch (e) { throw new ToolError("server_error", `a picture of the page could not be read (${e.message})`); }
  }
  const b64 = (pic) => Buffer.from(encodePNG(pic)).toString("base64");

  return {
    info: () => call("GET", "/api/info"),
    listProjects: () => call("GET", "/api/projects"),
    project: (id) => call("GET", ch(id)),
    async picture(id, kind, name) {
      const r = await call("GET", ch(id, `/file/${kind}/${enc(name)}`), { bytes: true });
      return { bytes: r.bytes, mimeType: r.type.split(";")[0] || "image/png" };
    },
    // ▭ panels: undefined = left out of the body (kept), null = as found, a list = the user's panel frames
    edit: (id, page, units, panels) => post(ch(id, "/edit"), panels === undefined ? { page, units } : { page, units, panels }),
    // 🔍 📛 the multi-page edit (CONTRACT §5 POST …/edits): b = {what, pages?, names?}; the server changes a line only
    // while it still reads `was`, letters the changed pages (at once up to 12, else queued) and answers what it did
    async editMany(id, b) {
      try { return await post(ch(id, "/edits"), b); }
      catch (e) {
        // an app without the route (older than this bridge) answers 404 / 405 without a sentence of its own
        if (/^the app answered 40[45]$/.test(e.message)) throw new ToolError("not_available", "this Willtoon app has no multi-page edit yet: update the app (the bridge is newer than it)");
        throw e;
      }
    },
    // 🤖 lines lettered by the agent (POST …/letter): b = {pages: [{page, lines: [{id, tr?, was?, lettering?}]}]}
    // -> {pages: [{page, lines, step}], lines, skipped, clamped, lettering}
    async letter(id, b) {
      try { return await post(ch(id, "/letter"), b); }
      catch (e) {
        if (/^the app answered 40[45]$/.test(e.message)) throw new ToolError("not_available", "this Willtoon app cannot take an agent's lettering yet: update the app (the bridge is newer than it)");
        throw e;
      }
    },
    // ➕ a text box the reader missed (POST …/pages/{page}/addbox): b = {box, src?, tr?, kind?, dry?}; its 400 (a box off
    // the page, too small, a text too long) is the agent's to fix
    async addBox(id, page, b) {
      try { return await post(ch(id, `/pages/${enc(page)}/addbox`), b); }
      catch (e) { if (e.code === "refused") throw new ToolError("bad_arguments", e.message); throw e; }
    },
    // a part of a page picture, scaled down (GET …/file/{kind}/{name}?crop=&max=, transapp/page_crop.py)
    // -> {width, height, data: RGBA, rect: [x0, y0, x1, y1] used, scale}
    async crop(id, kind, name, rect, maxSide) {
      let r;
      try { r = await call("GET", ch(id, `/file/${kind}/${enc(name)}?crop=${rect.map((v) => Math.round(v)).join(",")}&max=${Math.round(maxSide)}`), { bytes: true }); }
      catch (e) { if (e.code === "refused") throw new ToolError("bad_arguments", e.message); throw e; }
      let pic;
      try { pic = decodePNG(r.bytes); } catch (e) { throw new ToolError("server_error", `a part of the page could not be read (${e.message})`); }
      const said = r.crop.split(",").map(Number);
      const ok = said.length === 5 && said.every(Number.isFinite);
      return { ...pic, rect: ok ? said.slice(0, 4) : rect.map((v) => Math.round(v)), scale: ok ? said[4] : pic.width / Math.max(1, rect[2] - rect[0]) };
    },
    redo: (id, page, what) => post(ch(id, "/redo"), { page, what }),
    rename: (id, title) => post(ch(id, "/rename"), { title }),
    reader: (id, patch) => post(ch(id, "/reader"), patch),
    links: (id, urls) => post(ch(id, "/links"), { urls }),
    stop: (id) => post(ch(id, "/stop")),
    resume: (id, src) => post(ch(id, "/resume"), src === undefined ? {} : { src }),   // (src: 🈯 the answer on the page language)
    remove: (id) => post(ch(id, "/delete")),
    // 🙈 🗑 POST …/pages/{page}/hide | show | delete (CONTRACT §5): {page, hidden, hidden_pages, hist} | {page, deleted, pages};
    // the tool asks the user's confirm before it gets here, so a delete is sent with it
    pageAction: (id, page, action) => post(ch(id, `/pages/${enc(page)}/${action}`), action === "delete" ? { confirm: true } : {}),
    async exportProject(id) {
      const r = await call("GET", ch(id, "/download"), { bytes: true });
      const m = /filename\*=UTF-8''([^;]+)/i.exec(r.disposition);
      let name = `${id}.cbz`;
      if (m) { try { name = decodeURIComponent(m[1]); } catch (e) { /* keep the id */ } }
      return { bytes: r.bytes, name };
    },
    /** 📄 the script, one of the five formats, as bytes + its own file name (the .cbz's own temporary-file + ticket rules). */
    async exportScript(id, format) {
      const q = format ? `&format=${enc(format)}` : "";
      const r = await call("GET", ch(id, `/download?what=script${q}`), { bytes: true });
      const m = /filename\*=UTF-8''([^;]+)/i.exec(r.disposition);
      let name = `${id}.${format || "csv"}`;
      if (m) { try { name = decodeURIComponent(m[1]); } catch (e) { /* keep the id */ } }
      return { bytes: r.bytes, name };
    },
    /** 📥 a script back in: multipart, one file in the part `script`. -> the server's {pages, lines, skipped, ignored, lettering}. */
    async importScript(id, bytes, name, format) {
      const form = new FormData();
      form.append("script", new Blob([bytes], { type: "application/octet-stream" }), name || `script.${format || "csv"}`);
      return call("POST", ch(id, `/script?format=${enc(format || "csv")}`), { form });
    },
    // 📚 the layered PSDs (CONTRACT §5 …/download?what=psd): a zip of <page>.psd / .psb, or one page bare with `one`.
    // The name comes from the same Content-Disposition the .cbz uses, so the file is called what the app calls it; a
    // bare page is named by the app too (<page>.psd / <page>.psb — the page's own size decides which). `entries` = the
    // archive's own entry names, so the tool can say which pages it left out (MISSING.txt) without trusting a guess.
    async exportLayer(id, one, text) {
      // text: the layered file with its editable text layers (the route's ?text=1), the one bare page and the zip alike
      const r = await call("GET", ch(id, "/download?what=psd" + (one ? `&page=${enc(one)}` : "") + (text ? "&text=1" : "")),
        { bytes: true });
      const m = /filename\*=UTF-8''([^;]+)/i.exec(r.disposition);
      let name = one ? `${one}.psd` : `${id}_psd.zip`;
      if (m) { try { name = decodeURIComponent(m[1]); } catch (e) { /* keep the fallback */ } }
      return { bytes: r.bytes, name, single: !!one, entries: one ? [name] : zipEntries(r.bytes) };
    },
    favorites: () => call("GET", "/api/favorites"),
    setFavorite: (id, on) => post("/api/favorites", { id, on }),
    orderFavorites: (ids) => post("/api/favorites/order", { ids }),
    orders: () => call("GET", "/api/orders"),
    setOrders: (ids) => post("/api/orders", { ids }),
    settings: () => call("GET", "/api/settings"),
    putSettings: (partial) => call("PUT", "/api/settings", { json: partial }),
    llm: () => call("GET", "/api/llm"),
    llmStop: () => post("/api/llm/stop"),
    // 🎨 a page's drawing (CONTRACT §5 …/draw/{page}): the lettered page and the layers as RGBA pictures
    drawInfo: (id, page) => call("GET", drawPath(id, page)),
    async drawLoad(id, page) {
      const m = await call("GET", drawPath(id, page));
      const pg = await png(ch(id, `/file/out/${enc(page)}`));
      let stale = !!m.stale_size;
      const out = { ...m, page: pg, mul: null, top: null };
      for (const k of LAYERS) {
        const addr = m.layers?.[k];
        if (stale || typeof addr !== "string" || !addr.startsWith("/api/")) continue;
        const pic = await png(addr);
        if (pic.width !== pg.width || pic.height !== pg.height) stale = true; else out[k] = pic;
      }
      if (stale) { out.mul = out.top = null; }   // layers of another page size are replaced by the next change
      out.stale_size = stale;
      return out;
    },
    /** b: {base_rev, frames?, mul?, top?, frames_png?}; a picture, null = remove, left out = unchanged -> {rev, parts} */
    drawSave(id, page, b) {
      const body = { base_rev: b.base_rev };
      if (b.frames !== undefined) body.frames = b.frames;
      for (const k of ["mul", "top", "frames_png"]) if (b[k] !== undefined) body[k] = b[k] === null ? null : b64(b[k]);
      return call("PUT", drawPath(id, page), { json: body });
    },
    // the old drawing undo: the server undoes the page's newest history step when it is a drawing step, else no_undo
    async drawUndo(id, page, rev) {   // rev given: only when the drawing still has it (else stale)
      try { return await post(drawPath(id, page) + "/undo", rev == null ? {} : { base_rev: rev }); }
      catch (e) { if (e.code === "no_undo") throw new ToolError("nothing_to_do", e.message); throw e; }
    },
    // ↶ ↷ the page's one history, shared with the page's buttons: {page, cursor, steps, can_undo, can_redo, locked}
    history: (id, page) => call("GET", ch(id, `/history/${enc(page)}`)),
    historyUndo: (id, page) => post(ch(id, `/history/${enc(page)}/undo`), {}),
    historyRedo: (id, page) => post(ch(id, `/history/${enc(page)}/redo`), {}),
    // ☑ marked lines: the project's mark set {v, rev, seq, pages: {page: {note?, lines: {line: mark}}}}; an agent's one
    // change is its answer to a mark (the set after it). Its edit of a marked line marks it done on the server.
    async marks(id) {
      try { return await call("GET", `/api/projects/${enc(id)}/marks`); }
      catch (e) {
        if (/^the app answered 40[45]$/.test(e.message)) throw new ToolError("not_available", "this Willtoon app has no marked lines yet: update the app (the bridge is newer than it)");
        throw e;
      }
    },
    markReply: (id, page, line, text) => post(`/api/projects/${enc(id)}/marks`, { ops: [{ op: "reply", page, line, text }] }),
    drawClear: (id, page) => call("DELETE", drawPath(id, page)),
    async create({ files, urls, title, options }) {
      const fd = new FormData();
      fd.append("urls", (urls || []).join("\n"));
      fd.append("title", title || "");
      fd.append("options", JSON.stringify(options || {}));
      for (const f of files) fd.append("pages", new Blob([f.bytes]), f.name);
      return call("POST", "/api/projects", { form: fd });
    },
  };
}

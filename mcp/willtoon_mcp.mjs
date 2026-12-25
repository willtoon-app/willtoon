#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-only
// willtoon-mcp: the local bridge (route A, docs/MCP.md). The user's AI agent app starts it; it speaks the Model Context
// Protocol over stdio and carries every tool of mcp/tools.json out against the local Willtoon app's HTTP API.
//
//   node mcp/willtoon_mcp.mjs --server http://127.0.0.1:8190 [--token KEY] [--export-dir DIR] [--no-pictures]
//   (or WILLTOON_SERVER / WILLTOON_TOKEN in the environment; a key in the environment stays out of the process list)
//
// Plain Node 18+, no dependency. Protocol: MCP 2026-07-28 (per-request `_meta`, server/discover) and, for agent apps that
// still open with `initialize`, the earlier revisions 2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05 (dual era).
// Framing (stdio binding): one JSON-RPC message per line, UTF-8, no embedded newlines; nothing but messages on stdout;
// stderr carries one start line and fatal errors only, never a line, a title or a file name of the user's.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { Worker } from "node:worker_threads";
import { localBackend } from "./backend_local.mjs";
import { PromptError, makePrompts } from "./prompts.mjs";
import { encodePNG } from "./draw_core.mjs";
import { FIND_OPS, ToolError, makeTools } from "./tools.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MODERN = "2026-07-28";
const LEGACY = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
// the version: here and nowhere else (tools/make_mcp_package.py reads it for the npm package and the registry entry)
const SERVER_INFO = { name: "willtoon-mcp", title: "Willtoon (local bridge)", version: "1.0.0" };
const MAX_LINE = 256 * 1024 * 1024;   // one message (a new project's pages inline can be big); more = refused
const MAX_FILE = 1024 * 1024 * 1024;  // a page file read for new_project
const META = { version: "io.modelcontextprotocol/protocolVersion", caps: "io.modelcontextprotocol/clientCapabilities",
  server: "io.modelcontextprotocol/serverInfo" };
const INSTRUCTIONS = "Willtoon translates comic projects from and into many languages and letters the translation into the pages. "
  + "Start with list_projects, then get_project and get_page_lines (text only; get_page_picture only when the text is not enough). "
  + "Change lines with edit_line, set_line_keep, set_line_style, correct_source or apply_page_edits (several lines, one lettering). "
  + "Over a whole project: find_in_project, then replace_in_project (dry_run first; expect_total guards against a changed project); "
  + "get_names and set_name keep a name written the same on every page. "
  + "Move a line's letters with move_line (dx, dy), or move or resize its text frame with set_line_frame, and a page's panel frames with set_panel_frames (page pixels). "
  + "Draw on a page above its lettering (the lettered page never changes): list_fill_areas then fill_area, draw_strokes "
  + "(brush, erasers; two points = a straight line), set_frame_shape / remove_frame_shape, undo_drawing, clear_page_drawing; "
  + "get_page_colors gives the colour and the line's width at points (to redraw an erased edge); a stale answer = read again. "
  + "Tools marked willtoon/costs start a model run (reading or translating); follow it with wait_for_project. "
  + "Lines the user ticked in the page to be done again: list_marked_lines (each with the user's comment); change a line and it is marked done, reply_to_mark where you change nothing. "
  + "Every result that changed something lists it under `changed`: tell the user what you changed. "
  + "Ask the user before delete_project and before page_action delete (neither can be undone).";

// ---------------------------------------------------------------- command line
function parseArgs(argv) {
  const o = { server: process.env.WILLTOON_SERVER || "http://127.0.0.1:8190", token: process.env.WILLTOON_TOKEN || "",
    exportDir: "", pictures: true, tools: path.join(HERE, "tools.json"), prompts: path.join(HERE, "prompts.json") };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i], next = () => { if (i + 1 >= argv.length) throw new Error(`${a} needs a value`); return argv[++i]; };
    if (a === "--server") o.server = next();
    else if (a === "--token") o.token = next();
    else if (a === "--export-dir") o.exportDir = next();
    else if (a === "--no-pictures") o.pictures = false;
    else if (a === "--tools") o.tools = next();
    else if (a === "--prompts") o.prompts = next();
    else if (a === "--help" || a === "-h") o.help = true;
    else if (a === "--version") o.version = true;
    else throw new Error(`unknown argument ${a} (see --help)`);
  }
  if (!/^https?:\/\/[^\s/]+/.test(o.server)) throw new Error("--server: an address like http://127.0.0.1:8190");
  return o;
}
const HELP = `willtoon-mcp ${SERVER_INFO.version}: the Willtoon tools for your AI agent (MCP over stdio).
  --server URL      the local app (default http://127.0.0.1:8190; env WILLTOON_SERVER)
  --token KEY       the app's access key, if it has one (env WILLTOON_TOKEN keeps it out of the process list)
  --export-dir DIR  where export_project saves .cbz files (default: ~/Downloads, else the home folder)
  --no-pictures     the agent gets no page pictures (get_page_picture is refused)
Your agent app starts this program, not you. How to add it to your app: https://willtoon.com/connect`;

// ---------------------------------------------------------------- 🔍 a search with a pattern, off the main thread
// A regular expression from an agent can run for a very long time on some text (the bridge would answer nothing else
// meanwhile). So a pattern search runs in a worker thread that is ended after FIND_LIMIT_MS: slow_pattern. The worker's
// whole program is the text below: it loads the find core, makes the one call and answers once (messages as the
// page's search worker: {id, op, args} -> {id, ok: true, r} | {id, ok: false, code, message}).
const FIND_CORE = pathToFileURL(path.join(HERE, "find_core.mjs")).href;
const FIND_LIMIT_MS = 5000;
const FIND_WORKER = `
const { parentPort, workerData } = require("node:worker_threads");
parentPort.once("message", (m) => {
  import(workerData.core).then((F) => {
    if (!workerData.ops.includes(m.op)) throw Object.assign(new Error("unknown call"), { code: "bad_query" });
    parentPort.postMessage({ id: m.id, ok: true, r: F[m.op](...m.args) });
  }).catch((e) => parentPort.postMessage({ id: m.id, ok: false, code: String((e && e.code) || ""), message: String((e && e.message) || e) }));
});`;
/** One call of the find core (op of FIND_OPS, args its arguments) in a worker thread -> its result; rejects with
 *  {code, message}: the core's own refusal, or slow_pattern after `limit` ms. */
export function runFind(op, args, limit = FIND_LIMIT_MS) {
  return new Promise((ok, bad) => {
    let w, timer = null, over = false;
    const end = (fn, v) => { if (over) return; over = true; clearTimeout(timer); w?.terminate(); fn(v); };
    // (stdout / stderr: kept in the worker's own streams, so nothing but messages reaches the bridge's stdout)
    try { w = new Worker(FIND_WORKER, { eval: true, workerData: { core: FIND_CORE, ops: FIND_OPS }, stdout: true, stderr: true }); }
    catch (e) { return bad(new ToolError("server_error", "the search could not start on this computer")); }
    timer = setTimeout(() => end(bad, Object.assign(new Error("the pattern takes too long"), { code: "slow_pattern" })), limit);
    w.once("message", (m) => (m && m.ok ? end(ok, m.r) : end(bad, Object.assign(new Error(String(m?.message || "the search failed")), { code: String(m?.code || "server_error") }))));
    w.once("error", () => end(bad, new ToolError("server_error", "the search stopped before it answered")));
    w.once("exit", () => end(bad, new ToolError("server_error", "the search stopped before it answered")));
    w.postMessage({ id: 1, op, args });
  });
}

// ---------------------------------------------------------------- what the bridge's own computer can do for the tools
/** mcp/lettering.json, or null when it is missing or unreadable (the guide is then empty; nothing else changes). */
function readLettering() {
  try { return JSON.parse(fs.readFileSync(path.join(HERE, "lettering.json"), "utf8")); } catch (e) { return null; }
}
function nodeHost(opts) {
  const exportDir = () => {
    if (opts.exportDir) return opts.exportDir;
    const dl = path.join(os.homedir(), "Downloads");
    return fs.existsSync(dl) ? dl : os.homedir();
  };
  return {
    route: "local",
    picturesAllowed: opts.pictures,
    runFind,
    // 🤖 the lettering guide's data (mcp/lettering.json; the tab fetches its copy web/mcp/lettering.json) and the PNG
    // writer of the review pictures (mcp/review_core.mjs composes them; a browser encodes with a canvas)
    lettering: readLettering(),
    encodePNG,
    async readFile(p) {
      if (!path.isAbsolute(p)) throw new ToolError("file_error", `${p}: give the full path of the file`);
      let st;
      try { st = await fs.promises.stat(p); } catch (e) { throw new ToolError("file_error", `${p}: no such file`); }
      if (!st.isFile()) throw new ToolError("file_error", `${p}: not a file`);
      if (st.size > MAX_FILE) throw new ToolError("too_big", `${p}: more than ${MAX_FILE / 1048576} MB`);
      try { return { name: path.basename(p), bytes: new Uint8Array(await fs.promises.readFile(p)) }; }
      catch (e) { throw new ToolError("file_error", `${p}: cannot be read`); }
    },
    // a new file only, never over an existing one: "name.cbz", else "name (2).cbz" …
    async saveFile(folder, name, bytes) {
      const dir = folder || exportDir();
      if (!path.isAbsolute(dir)) throw new ToolError("file_error", `${dir}: give the full path of the folder`);
      let st;
      try { st = await fs.promises.stat(dir); } catch (e) { throw new ToolError("file_error", `${dir}: no such folder`); }
      if (!st.isDirectory()) throw new ToolError("file_error", `${dir}: not a folder`);
      const safe = path.basename(String(name)).replace(/[\u0000-\u001f<>:"|?*]/g, "_") || "project.cbz";
      const ext = path.extname(safe), stem = safe.slice(0, safe.length - ext.length);
      for (let n = 1; n < 1000; n++) {
        const p = path.join(dir, n === 1 ? safe : `${stem} (${n})${ext}`);
        try { await fs.promises.writeFile(p, bytes, { flag: "wx" }); return p; }
        catch (e) { if (e.code !== "EEXIST") throw new ToolError("file_error", `${dir}: cannot write there`); }
      }
      throw new ToolError("file_error", `${dir}: too many files named ${safe}`);
    },
  };
}

// ---------------------------------------------------------------- JSON-RPC over stdio
const ERR = { parse: -32700, request: -32600, method: -32601, params: -32602, internal: -32603, version: -32022 };

const CAPABILITIES = { tools: { listChanged: false }, prompts: { listChanged: false } };

/** tools: makeTools(...); write(line): one message out; prompts: makePrompts(...) (left out = no prompts). */
export function makeServer(tools, write, prompts = makePrompts([], "local")) {
  let legacy = null;           // the revision an `initialize` chose (this process speaks it to requests without `_meta`)
  const inflight = new Map();  // request id -> {cancelled}
  const pending = new Set();

  const send = (msg) => write(JSON.stringify(msg));
  const fail = (id, code, message, data) => send({ jsonrpc: "2.0", id: id ?? null, error: data === undefined ? { code, message } : { code, message, data } });

  // which era a request speaks: "modern" (valid per-request _meta), "legacy" (after initialize, no _meta), or an error
  function eraOf(msg) {
    const meta = msg.params && typeof msg.params === "object" ? msg.params._meta : undefined;
    if (meta && typeof meta === "object" && META.version in meta) {
      const v = meta[META.version];
      if (v !== MODERN) return { error: [ERR.version, "Unsupported protocol version", { supported: [MODERN], requested: v }] };
      if (!meta[META.caps] || typeof meta[META.caps] !== "object") return { error: [ERR.params, `_meta: ${META.caps} is required`] };
      return { era: "modern" };
    }
    if (legacy) return { era: "legacy" };
    return { error: [ERR.params, `_meta: ${META.version} is required (this server speaks ${MODERN}; or send initialize first for ${LEGACY.join(", ")})`] };
  }
  const done = (era, body) => (era === "modern" ? { resultType: "complete", ...body, _meta: { [META.server]: SERVER_INFO } } : body);

  async function handle(msg) {
    const id = msg.id, m = msg.method;
    if (m === "initialize") {
      const asked = msg.params?.protocolVersion;
      legacy = LEGACY.includes(asked) ? asked : LEGACY[0];
      return send({ jsonrpc: "2.0", id, result: { protocolVersion: legacy, capabilities: CAPABILITIES,
        serverInfo: SERVER_INFO, instructions: INSTRUCTIONS } });
    }
    if (m === "ping") return send({ jsonrpc: "2.0", id, result: msg.params?._meta ? done("modern", {}) : {} });
    const e = eraOf(msg);
    if (e.error) return fail(id, ...e.error);
    const era = e.era, params = msg.params || {};
    if (m === "server/discover") {
      return send({ jsonrpc: "2.0", id, result: done(era, { supportedVersions: [MODERN], capabilities: CAPABILITIES,
        instructions: INSTRUCTIONS, ttlMs: 3600000, cacheScope: "public" }) });
    }
    if (m === "tools/list") {
      if (params.cursor !== undefined && params.cursor !== null && params.cursor !== "") return fail(id, ERR.params, "unknown cursor");
      const body = { tools: tools.list() };
      return send({ jsonrpc: "2.0", id, result: era === "modern" ? done(era, { ...body, ttlMs: 3600000, cacheScope: "public" }) : body });
    }
    if (m === "tools/call") {
      if (typeof params.name !== "string" || !params.name) return fail(id, ERR.params, "tools/call: params.name must be a tool name");
      if (params.arguments !== undefined && (params.arguments === null || typeof params.arguments !== "object" || Array.isArray(params.arguments)))
        return fail(id, ERR.params, "tools/call: params.arguments must be an object");
      if (!tools.has(params.name)) return fail(id, ERR.params, `Unknown tool: ${params.name}`);
      const state = { cancelled: false };
      inflight.set(id, state);
      let res;
      try { res = await tools.call(params.name, params.arguments || {}, { cancelled: () => state.cancelled }); }
      finally { inflight.delete(id); }
      if (state.cancelled) return;   // a cancelled request gets no answer (cancellation pattern)
      return send({ jsonrpc: "2.0", id, result: done(era, res) });
    }
    // ready-made requests an agent app shows its user (mcp/prompts.json): static text and the arguments sent with it
    if (m === "prompts/list") {
      if (params.cursor !== undefined && params.cursor !== null && params.cursor !== "") return fail(id, ERR.params, "unknown cursor");
      const body = { prompts: prompts.list() };
      return send({ jsonrpc: "2.0", id, result: era === "modern" ? done(era, { ...body, ttlMs: 3600000, cacheScope: "public" }) : body });
    }
    if (m === "prompts/get") {
      if (typeof params.name !== "string" || !params.name) return fail(id, ERR.params, "prompts/get: params.name must be a prompt name");
      let res;
      try { res = prompts.get(params.name, params.arguments); }
      catch (e) { if (e instanceof PromptError) return fail(id, ERR.params, e.message); throw e; }
      return send({ jsonrpc: "2.0", id, result: done(era, res) });
    }
    return fail(id, ERR.method, `Method not found: ${m}`);
  }

  function onNotification(msg) {
    if (msg.method === "notifications/cancelled") {
      const s = inflight.get(msg.params?.requestId);
      if (s) s.cancelled = true;
    }
    // notifications/initialized and any other notification: nothing to do (never answered)
  }

  /** One line from stdin (a Buffer or string, without its newline). */
  function onLine(raw) {
    const text = String(raw).replace(/\r$/, "");
    if (!text.trim()) return;
    let msg;
    try { msg = JSON.parse(text); } catch (e) { return fail(null, ERR.parse, "Parse error: not JSON"); }
    if (Array.isArray(msg)) return fail(null, ERR.request, "Invalid Request: batches are not supported; send one message per line");
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
      // a response sent to us (we never ask anything) is dropped; anything else is an invalid request
      if (msg && typeof msg === "object" && msg.jsonrpc === "2.0" && ("result" in msg || "error" in msg)) return;
      const id = msg && typeof msg === "object" && (typeof msg.id === "string" || typeof msg.id === "number") ? msg.id : null;
      return fail(id, ERR.request, "Invalid Request: a JSON-RPC 2.0 object with a method");
    }
    if (!("id" in msg)) return onNotification(msg);
    if (!(typeof msg.id === "string" || (typeof msg.id === "number" && Number.isFinite(msg.id))))
      return fail(null, ERR.request, "Invalid Request: id must be a string or a number");
    if (msg.params !== undefined && (msg.params === null || typeof msg.params !== "object" || Array.isArray(msg.params)))
      return fail(msg.id, ERR.params, "params must be an object");
    const p = handle(msg).catch((err) => fail(msg.id, ERR.internal, `Internal error: ${err && err.message ? err.message : err}`));
    pending.add(p);
    p.finally(() => pending.delete(p));
  }

  return { onLine, idle: () => Promise.allSettled([...pending]) };
}

// ---------------------------------------------------------------- start
function main() {
  let opts;
  try { opts = parseArgs(process.argv.slice(2)); } catch (e) { process.stderr.write(`willtoon-mcp: ${e.message}\n`); process.exit(2); }
  if (opts.help) { process.stdout.write(HELP + "\n"); return; }
  if (opts.version) { process.stdout.write(SERVER_INFO.version + "\n"); return; }
  const defs = JSON.parse(fs.readFileSync(opts.tools, "utf8")).tools;
  const tools = makeTools(defs, localBackend({ server: opts.server, token: opts.token }), nodeHost(opts));
  // the prompts list is beside the tools list; a bridge copied without it offers no prompts (the tools work alike)
  let promptDefs = [];
  try { promptDefs = JSON.parse(fs.readFileSync(opts.prompts, "utf8")).prompts; } catch (e) { promptDefs = []; }
  const server = makeServer(tools, (line) => process.stdout.write(line + "\n"), makePrompts(promptDefs, "local"));

  // read stdin as bytes and cut at "\n" (a UTF-8 character never contains that byte, so no character is split)
  let parts = [], size = 0, skipping = false;
  process.stdin.on("data", (chunk) => {
    let start = 0;
    for (let i = chunk.indexOf(10); i !== -1; i = chunk.indexOf(10, start)) {
      const piece = chunk.subarray(start, i);
      if (skipping) skipping = false;
      else server.onLine(parts.length ? Buffer.concat([...parts, piece]).toString("utf8") : piece.toString("utf8"));
      parts = []; size = 0; start = i + 1;
    }
    if (start < chunk.length && !skipping) {
      parts.push(chunk.subarray(start)); size += chunk.length - start;
      if (size > MAX_LINE) {   // too long: answered once, the rest of that line is skipped
        parts = []; size = 0; skipping = true;
        process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id: null, error: { code: ERR.request, message: `Invalid Request: a message over ${MAX_LINE / 1048576} MB` } }) + "\n");
      }
    }
  });
  process.stdin.on("end", async () => {   // the agent app closed our input: finish what runs, then leave
    if (parts.length && !skipping) server.onLine(Buffer.concat(parts).toString("utf8"));
    await server.idle();
    process.stdout.write("", () => process.exit(0));
  });
  process.stderr.write(`willtoon-mcp ${SERVER_INFO.version}: ready (MCP ${MODERN}; app at ${opts.server}${opts.pictures ? "" : "; pictures off"})\n`);
  if (process.stdin.isTTY) process.stderr.write("This program waits for an AI agent app; started by hand it does nothing. "
    + "How to add it to your app: https://willtoon.com/connect (Ctrl+C ends it.)\n");
}

/** Started as a program, not imported? npm starts it through a link in node_modules/.bin, so both paths are followed
 *  to the file itself. */
function startedAsProgram() {
  try { return fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url)); } catch (e) { return false; }
}

if (startedAsProgram()) main();

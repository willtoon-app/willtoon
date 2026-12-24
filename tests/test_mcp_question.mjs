// SPDX-License-Identifier: AGPL-3.0-only
// The question on the page language in the agent's tools (mcp/tools.mjs) over a made-up back end: a project whose first
// pages clearly speak another language than the one chosen waits, and every tool that tells a project's state says what
// it asks, how it is answered and that nothing runs or costs anything meanwhile; continue_project answers it on the local
// app (source_language), nobody else's call goes on; on the hosted service the user answers in their tab, and a row of the
// list never names the language found. No server, no models.
// Usage: node tests/test_mcp_question.mjs        (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const { makeTools, ToolError } = await import(pathToFileURL(path.join(REPO, "mcp", "tools.mjs")).href);
const { localBackend } = await import(pathToFileURL(path.join(REPO, "mcp", "backend_local.mjs")).href);
const TOOLS = JSON.parse(fs.readFileSync(path.join(REPO, "mcp", "tools.json"), "utf8"));

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const J = (v) => JSON.stringify(v);
const sc = (r) => r.structuredContent || {};
const code = (r) => (r.isError ? sc(r).error?.code : null);
const text = (r) => r.content[0].text;   // (the sentence; the data follow it once more as text)

const PID = "20990101-000000_madeup";
/** route "local": rows and the detail carry other_lang; "hosted": the row has the clear word only, the opened detail both */
function backend(route, state = "asks") {
  const calls = [], b = { state, src: "ko", calls };
  const job = (detail) => ({ id: PID, title: "ZZ made-up", options: { src: b.src, dst: "en", font: "" }, n_pages: 3, n_done: 0, pages: [],
    ...(b.state === "asks" ? { state: "awaiting", ...(route === "hosted" ? { note_code: "other_lang" } : {}),
      ...(route === "local" || detail ? { other_lang: { found: "ja", src: b.src } } : {}) } : { state: b.state }) });
  return Object.assign(b, {
    async project(id) { if (id !== PID) throw new ToolError("not_found", "no such project"); return job(true); },
    async listProjects() { return { jobs: [job(false)], current: null, queue: [] }; },
    async favorites() { return { projects: {} }; },
    async orders() { return { projects: [] }; },
    async resume(id, src) { calls.push(["resume", id, src]); if (src) b.src = src; b.state = "queued"; },
  });
}
const tools = (b, route) => makeTools(TOOLS.tools, b, { route, picturesAllowed: true });
const call = (t, name, args = {}) => t.call(name, args, { cancelled: () => false });
const HOW = "the text on its pages looks like Japanese (\"ja\"), but Korean (\"ko\") was chosen. Until it is answered nothing runs and nothing is charged: ";
const LOCAL = HOW + "ask the user, then answer with continue_project: source_language \"ja\" changes the project to it, \"ko\" keeps it.";
const HOSTED = HOW + "the user answers it in the project's page in their Willtoon tab.";

// ---------------------------------------------------------------- the local app
{
  const b = backend("local"), t = tools(b, "local");
  const q = { about: "source_language", found: "ja", chosen: "ko", how: LOCAL };
  let r = await call(t, "get_project", { project_id: PID });
  check(J(sc(r).question) === J(q) && text(r).includes(LOCAL) && sc(r).state === "awaiting", `get_project says what it asks (${text(r)})`);
  r = await call(t, "list_projects");
  check(J(sc(r).projects[0].question) === J(q), "list_projects: the row carries the question");
  r = await call(t, "wait_for_project", { project_id: PID, timeout_seconds: 30 });
  check(sc(r).still_working === false && J(sc(r).question) === J(q) && text(r).endsWith("It waits for an answer: " + LOCAL), `wait_for_project ends at once with it (${text(r)})`);
  r = await call(t, "continue_project", { project_id: PID });
  check(code(r) === "refused" && sc(r).error.message.includes(LOCAL) && b.calls.length === 0, `continue_project without the answer: refused with the same words, nothing sent (${sc(r).error?.message})`);
  r = await call(t, "continue_project", { project_id: PID, source_language: "de" });
  check(code(r) === "bad_arguments" && b.calls.length === 0, "a third language: bad_arguments, nothing sent");
  r = await call(t, "continue_project", { project_id: PID, source_language: "ja" });
  check(!r.isError && J(b.calls) === J([["resume", PID, "ja"]]) && sc(r).from === "ja" && !("question" in sc(r)) && sc(r).changed[0].includes("ko → ja"),
    `source_language "ja": changed and continued (${text(r)})`);
}
{
  const b = backend("local"), t = tools(b, "local");
  let r = await call(t, "continue_project", { project_id: PID, source_language: "ko" });
  check(!r.isError && J(b.calls) === J([["resume", PID, "ko"]]) && sc(r).from === "ko" && sc(r).changed[0].includes("kept"), `source_language "ko": kept and continued (${text(r)})`);
  const s = backend("local", "stopped"), u = tools(s, "local");
  r = await call(u, "continue_project", { project_id: PID, source_language: "ja" });
  check(code(r) === "bad_arguments" && s.calls.length === 0, "a project that does not ask: source_language is refused, nothing sent");
  r = await call(u, "get_project", { project_id: PID });
  check(!("question" in sc(r)) && !text(r).includes("waits for an answer"), "a project that does not ask: no question anywhere");
  r = await call(u, "continue_project", { project_id: PID });
  check(!r.isError && J(s.calls) === J([["resume", PID, null]]) && J(sc(r).changed) === J(["continued"]), "a stopped project continues as ever");
  const w = backend("local", "awaiting"), v = tools(w, "local");
  r = await call(v, "get_project", { project_id: PID });
  check(!("question" in sc(r)), "a project that waits for translations (awaiting too) is not mistaken for it");
}

// ---------------------------------------------------------------- the hosted service
{
  const b = backend("hosted"), t = tools(b, "hosted");
  let r = await call(t, "list_projects");
  const row = sc(r).projects[0].question;
  check(row && row.found === null && row.chosen === "ko" && row.how.includes("nothing is charged") && !J(sc(r)).includes("ja"), `the hosted list says only that it asks (${J(row)})`);
  r = await call(t, "wait_for_project", { project_id: PID, timeout_seconds: 30 });
  check(sc(r).question.found === "ja" && sc(r).question.how === HOSTED && text(r).endsWith("It waits for an answer: " + HOSTED), `wait_for_project names both languages, and who answers (${text(r)})`);
  r = await call(t, "get_project", { project_id: PID });
  check(sc(r).question.how === HOSTED && !text(r).includes("continue_project"), "get_project: the user answers in their tab, no tool is named that this route does not have");
  const no = await call(t, "continue_project", { project_id: PID, source_language: "ja" }).catch((e) => e);
  check(no?.code === "unknown_tool" && b.calls.length === 0, "continue_project is not on the hosted route");
}

// ---------------------------------------------------------------- what the local back end sends
{
  const sent = [], was = globalThis.fetch;
  globalThis.fetch = async (url, o = {}) => { sent.push([new URL(url).pathname, o.body ? JSON.parse(o.body) : null]); return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }); };
  try {
    const l = localBackend({ server: "http://127.0.0.1:9", token: "" });
    await l.resume(PID); await l.resume(PID, "ja");
  } finally { globalThis.fetch = was; }
  const p = `/api/projects/${PID}/resume`;
  check(J(sent.filter(([u]) => u === p)) === J([[p, {}], [p, { src: "ja" }]]), `POST …/resume: {} for a plain continue, {src} for the answer (${J(sent)})`);
}

console.log(`${pass}/${pass + fails.length} passed`);
fails.forEach((f) => console.log("  failed:", f));
process.exit(fails.length ? 1 : 0);

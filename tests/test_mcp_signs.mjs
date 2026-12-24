// SPDX-License-Identifier: AGPL-3.0-only
// The second round of the app on your own PC (transapp/signs_later.py) in the agent's tools (mcp/tools.mjs) over a made-up back
// end: every page is lettered and the project is done while its signs and sound effects are still being improved. Every tool that
// tells a project's state says how many pages are to come; wait_for_project waits for them and says what can be done meanwhile; an
// export made before says so; a project that waits for the agent's own translations, a stopped one and one with nothing to come are
// answered as ever. No server, no models.
// Usage: node tests/test_mcp_signs.mjs        (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const { makeTools, ToolError } = await import(pathToFileURL(path.join(REPO, "mcp", "tools.mjs")).href);
const TOOLS = JSON.parse(fs.readFileSync(path.join(REPO, "mcp", "tools.json"), "utf8"));

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const J = (v) => JSON.stringify(v);
const sc = (r) => r.structuredContent || {};
const text = (r) => r.content[0].text;

const PID = "20990101-000000_madeup";
/** `left` = the pages still to come at each look at the list, the last one for good */
function backend(state, left) {
  let looks = 0;
  const now = () => left[Math.min(looks, left.length - 1)];
  const job = () => ({ id: PID, title: "ZZ made-up", state, options: { src: "ja", dst: "en", font: "" }, n_pages: 2, n_done: 2,
    pages: ["001", "002"].map((name) => ({ name, done: true, units: [], w: 800, h: 1100 })), ...(now() ? { signs: { left: now(), of: 2 } } : {}) });
  return { looks: () => looks,
    async project(id) { if (id !== PID) throw new ToolError("not_found", "no such project"); return job(); },
    async listProjects() { const j = job(); looks++; return { jobs: [j], current: null, queue: [] }; },
    async favorites() { return { projects: {} }; },
    async orders() { return { projects: [] }; },
    async exportProject() { return { name: "a.cbz", bytes: new Uint8Array(4) }; },
    async exportLayer(id, page) { return page ? { name: "a.psd", single: true, bytes: new Uint8Array(4) } : { name: "a.zip", bytes: new Uint8Array(4), entries: ["001.psd", "002.psd"] }; } };
}
const tools = (b) => makeTools(TOOLS.tools, b, { route: "local", picturesAllowed: true, saveFile: async (folder, name) => "/x/" + name });
const call = (t, name, args = {}, cancelled = () => false) => t.call(name, { project_id: PID, ...args }, { cancelled });

{
  const b = backend("done", [2]), t = tools(b);
  let r = await call(t, "get_project");
  check(sc(r).state === "done" && J(sc(r).signs_to_come) === J({ left: 2, of: 2 }), `get_project: done, with two pages to come (${J(sc(r).signs_to_come)})`);
  r = await t.call("list_projects", {}, { cancelled: () => false });
  check(J(sc(r).projects[0].signs_to_come) === J({ left: 2, of: 2 }), "list_projects: the row carries it");
  let asked = 0;
  r = await call(t, "wait_for_project", { timeout_seconds: 600 }, () => ++asked > 1);
  check(sc(r).still_working === true && sc(r).state === "done" && b.looks() >= 3 && text(r).includes("done: 2/2 pages lettered") && text(r).includes("2 page(s) are still being improved") && text(r).includes("wait again"),
    `wait_for_project goes on waiting; called off, it says what is to come and what can be done now (${text(r).split("\n")[0]})`);
  r = await call(t, "export_project");
  check(text(r).includes("2 page(s) are still being improved") && J(sc(r).signs_to_come) === J({ left: 2, of: 2 }) && sc(r).pages === 2, `an export made now says so (${text(r).split("\n")[0]})`);
  const p = await call(t, "export_psd"), one = await call(t, "export_psd", { page: "001" });
  check([p, one].every((x) => text(x).includes("still being improved") && sc(x).signs_to_come), "… the layered pages too");
}
{
  const b = backend("done", [2, 1, 0]), t = tools(b);
  let r = await call(t, "wait_for_project", { timeout_seconds: 60 });
  check(sc(r).still_working === false && !("signs_to_come" in sc(r)) && b.looks() === 3 && !text(r).includes("improved"), `wait_for_project ends when the last page has its signs (${text(r).split("\n")[0]})`);
  r = await call(t, "export_project");
  check(!text(r).includes("improved") && !("signs_to_come" in sc(r)), "an export then says nothing of it");
}
for (const state of ["awaiting", "stopped", "failed"]) {
  const b = backend(state, [2]), t = tools(b), r = await call(t, "wait_for_project", { timeout_seconds: 60 });
  check(sc(r).still_working === false && b.looks() === 1 && sc(r).signs_to_come?.left === 2 && !text(r).includes("still being improved"), `a project ${state} with signs to come: answered at once, as ever`);
}

console.log(`${pass}/${pass + fails.length} passed`);
fails.forEach((f) => console.log("  failed:", f));
process.exit(fails.length ? 1 : 0);

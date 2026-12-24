// SPDX-License-Identifier: AGPL-3.0-only
// 🔍 The page's search worker: a search or a replace plan with a pattern (a regular expression), off the page's thread.
// A pattern can run for a very long time on some text; whoever starts this worker ends it after a time limit (the Find
// bar, web/find.js, and the agent tools of the open tab, web/agent_backend.js: 3 s, then "slow_pattern"). Plain
// searches do not come here.
// Messages: {id, op, args} -> {id, ok: true, r} | {id, ok: false, code, message}; op = "findInProject" | "replacePlan",
// args = that function's arguments (web/mcp/find_core.mjs: the project detail, the query, …). Nothing else is run.
import * as F from "./mcp/find_core.mjs";
const OPS = ["findInProject", "replacePlan"];
self.onmessage = (e) => {
  const { id, op, args } = e.data || {};
  try {
    if (!OPS.includes(op)) throw Object.assign(new Error("unknown call"), { code: "bad_query" });
    self.postMessage({ id, ok: true, r: F[op](...(Array.isArray(args) ? args : [])) });
  } catch (err) {
    self.postMessage({ id, ok: false, code: String((err && err.code) || ""), message: String((err && err.message) || err) });
  }
};

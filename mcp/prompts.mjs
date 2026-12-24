// SPDX-License-Identifier: AGPL-3.0-only
// The prompts of mcp/prompts.json as MCP answers (prompts/list, prompts/get): ready-made requests an agent app shows its
// user ("Do my marked lines"). One module for the local bridge (mcp/willtoon_mcp.mjs reads the list from
// the file). Plain JavaScript without imports.
//
// A prompt is static text plus the arguments the agent app sends. An argument is one short line of plain text (a
// project's id): control characters and line breaks are refused, so an argument cannot add lines of its own to the
// request the user's agent is given. Nothing is read from the app and nothing is stored.

export const ARG_MAX = 200;   // characters of one argument

/** A refusal of prompts/get: the sentence of the JSON-RPC -32602 (Invalid params) answer. */
export class PromptError extends Error {}

const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
// every {name} of `text` that `parts` has, in one pass: a value is put in as it is ("$" stays itself, and a {name}
// inside a value is not filled in turn)
const fill = (text, parts) => String(text).replace(/\{([a-z][a-z0-9_]{0,63})\}/g, (all, k) => (Object.hasOwn(parts, k) ? parts[k] : all));

/** The list as it may be used: entries that are not well-formed prompts are left out (never an error). */
export function cleanPrompts(defs) {
  const out = [], seen = new Set();
  for (const d of Array.isArray(defs) ? defs : []) {
    if (!isObj(d) || typeof d.name !== "string" || !/^[a-z][a-z0-9_]{0,63}$/.test(d.name) || seen.has(d.name)) continue;
    if (typeof d.text !== "string" || !d.text) continue;
    const args = (Array.isArray(d.arguments) ? d.arguments : []).filter((a) => isObj(a) && typeof a.name === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(a.name));
    seen.add(d.name);
    out.push({ name: d.name, title: typeof d.title === "string" ? d.title : d.name, description: typeof d.description === "string" ? d.description : "",
      text: d.text, routes: Array.isArray(d.routes) ? d.routes : ["local", "hosted"],
      arguments: args.map((a) => ({ name: a.name, description: typeof a.description === "string" ? a.description : "", required: a.required === true,
        said: typeof a.said === "string" ? a.said : "{value}", unsaid: typeof a.unsaid === "string" ? a.unsaid : "" })) });
  }
  return out;
}

/** defs: the `prompts` list of mcp/prompts.json; route: "local" | "hosted". */
export function makePrompts(defs, route) {
  const byName = new Map(cleanPrompts(defs).filter((d) => d.routes.includes(route)).map((d) => [d.name, d]));
  return {
    has: (name) => byName.has(name),
    /** The MCP Prompt objects (name, title, description, arguments: name, description, required). */
    list: () => [...byName.values()].map((d) => ({ name: d.name, title: d.title, description: d.description,
      arguments: d.arguments.map((a) => ({ name: a.name, description: a.description, required: a.required })) })),
    /** prompts/get -> {description, messages: [one user message]}; throws PromptError with the sentence to answer. */
    get(name, given) {
      const d = typeof name === "string" ? byName.get(name) : null;
      if (!d) throw new PromptError(`Unknown prompt: ${String(name).slice(0, 80)}`);
      if (given !== undefined && given !== null && !isObj(given)) throw new PromptError("prompts/get: params.arguments must be an object");
      const args = given || {};
      for (const k of Object.keys(args)) if (!d.arguments.some((a) => a.name === k)) throw new PromptError(`arguments.${k.slice(0, 80)}: not an argument of this prompt`);
      const parts = {};
      for (const a of d.arguments) {
        const v = args[a.name];
        if (v === undefined || v === null || v === "") {
          if (a.required) throw new PromptError(`arguments.${a.name}: missing`);
          parts[a.name] = a.unsaid;
          continue;
        }
        if (typeof v !== "string") throw new PromptError(`arguments.${a.name}: must be text`);
        const value = v.normalize("NFC").trim();
        if (!value || [...value].length > ARG_MAX) throw new PromptError(`arguments.${a.name}: 1 to ${ARG_MAX} characters`);
        // one line of plain text: no control character, no line or paragraph separator, no bidi override
        if (/[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(value)) throw new PromptError(`arguments.${a.name}: one line of plain text`);
        parts[a.name] = fill(a.said, { value });
      }
      return { description: d.description, messages: [{ role: "user", content: { type: "text", text: fill(d.text, parts) } }] };
    },
  };
}

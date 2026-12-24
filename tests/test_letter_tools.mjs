// SPDX-License-Identifier: AGPL-3.0-only
// mcp/letter_tools.mjs under Node, behind a made-up back end: get_project_text (flags, who, waiting lines,
// style note and names, totals, the filters, paging by whole pages with next_cursor, the byte limit), hand_in_translations
// and letter_lines (the one body sent to backend.letter, skipped / clamps / changed, the pages read again on the local
// route, nothing read again on the hosted one, the refusals before anything is sent), get_lettering_guide (host.lettering),
// get_lettering_facts, get_line_review and letter_lines' review pictures (a made-up crop, the real PNG writer: the
// panels, the corner marks' pixels, the picture and byte limits, left_out, pictures off, a crop that fails after the
// write), add_text_box, and the lettering field of get_page_lines. Every line is made up.
// Usage: node tests/test_letter_tools.mjs        (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const M = await import(pathToFileURL(path.join(REPO, "mcp", "tools.mjs")).href);
const L = await import(pathToFileURL(path.join(REPO, "mcp", "letter_tools.mjs")).href);
const D = await import(pathToFileURL(path.join(REPO, "mcp", "draw_core.mjs")).href);
const DEFS = JSON.parse(fs.readFileSync(path.join(REPO, "mcp", "tools.json"), "utf8")).tools;
const NEW = ["get_project_text", "hand_in_translations", "get_lettering_guide", "get_lettering_facts", "letter_lines", "get_line_review", "add_text_box"];

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const SPEC = { face: "comic", fill: "#000000", letter_height_px: 30, lines: ["HELLO"] };
function detail() {
  return { id: "p1", title: "Made up", state: "awaiting", options: { src: "ja", dst: "en", font: "comic", style_note: "Keep it casual." },
    glossary: { "ミナ": "Mina", "empty": "" }, awaiting: { agent: { pages: 2, pages_done: 0, lines: 4, filled: 1, lettered: 1 } },
    pages: [
      { name: "001", w: 800, h: 1100, done: true, who: "agent", lines: { of: 3, filled: 1, lettered: 1 },
        panels: [[0, 0, 800, 550], [0, 550, 800, 1100]],
        units: [
          { id: 1, kind: null, bubble: true, bbox: [40, 40, 240, 140], src: "あいさつ", tr: "Hello", keep: false, area: [50, 50, 230, 130],
            fit: { size: 30, mode: "agent", src_px: 28, src_dir: "v", src_fill: "#000000" }, lettering: "agent",
            look: { state: "agent", by: "agent", t: 1, spec: SPEC }, balloon: [30, 30, 250, 150] },
          { id: 2, kind: null, bubble: true, bbox: [300, 40, 500, 140], src: "げんき", tr: "", keep: false,
            facts: { src_px: 26, src_fill: "#111111", src_dir: "h", src_stacked: false }, balloon: [290, 30, 510, 150] },
          { id: 3, kind: null, bubble: false, bbox: [100, 600, 300, 700], src: "どん", tr: "", keep: false, low: true },
          { id: 4, kind: "sfx", bubble: false, bbox: [500, 600, 700, 700], src: "", tr: "", keep: true },
        ] },
      { name: "002", w: 800, h: 1100, done: true, who: "app", panels: [],
        units: [
          { id: 1, kind: null, bubble: true, bbox: [10, 10, 100, 60], src: "はい", tr: "Yes", keep: false, fit: { size: 24, src_px: 20 }, area: [12, 12, 98, 58] },
          { id: 2, kind: null, bubble: true, bbox: [10, 100, 100, 160], src: "いいえ", tr: "No", keep: false, fit: { size: 22, faults: ["small"] }, lettering: "stale" },
        ] },
      { name: "003", w: 800, h: 1100, done: true, who: "agent", hidden: true, units: [{ id: 1, kind: null, bubble: true, bbox: [1, 1, 50, 50], src: "かくれ", tr: "" }] },
      { name: "004", w: 800, h: 1100, done: false, who: "agent", units: [{ id: 1, kind: null, bubble: true, bbox: [1, 1, 50, 50], src: "まだ", tr: "", pending: true }] },
    ] };
}

/** A made-up back end; its letter() applies the body to the detail as the app would (spec / svg -> agent, "app" ->
 *  app_by_agent), or answers what opts.letter returns. */
function backend(opts = {}) {
  const calls = [];
  let job = detail();
  const b = {
    calls,
    job: () => job,
    async info() {
      return { version: "test", langs: { en: { target: { directions: ["horizontal"], default_font: "comic", ...(opts.targetFonts ? { fonts: opts.targetFonts } : {}) } } },
        features: { edits: true, letter: true, letter_svg: !!opts.svg, addbox: true, ...(opts.features || {}) } };
    },
    async project(id) {
      calls.push(["project", id]);
      if (id !== "p1") { const e = new Error("no project"); e.code = "not_found"; throw e; }
      return structuredClone(job);
    },
    async letter(id, body) {
      calls.push(["letter", id, structuredClone(body)]);
      if (opts.letter) return opts.letter(body, job);
      const pages = [];
      for (const pg of body.pages) {
        const p = job.pages.find((x) => x.name === pg.page);
        delete p.lines;   // (the app makes these counts again; here the tools count the lines themselves)
        for (const o of pg.lines) {
          const u = p.units.find((x) => x.id === o.id);
          if ("tr" in o) u.tr = o.tr;
          if ("lettering" in o) {
            u.lettering = o.lettering === "app" ? "app_by_agent" : "agent";
            u.fit = { size: 30, src_px: 25, faults: o.lettering === "app" ? [] : ["outside"], ...(o.lettering?.spec?.font ? { font: "fallback_key" } : {}) };
            u.area = [1.4, 2.6, 30, 40];
          }
        }
        pages.push({ page: pg.page, lines: pg.lines.length, step: "s0007" });
      }
      return { pages, lines: pages.reduce((s, p) => s + p.lines, 0), skipped: [], clamped: [], lettering: "done" };
    },
    async addBox(id, page, body) {
      calls.push(["addBox", id, page, structuredClone(body)]);
      if (body.dry) return { src: body.src ?? "よみ", tr: body.tr ?? "Read" };
      const p = job.pages.find((x) => x.name === page);
      p.units.push({ id: p.units.length + 1, kind: null, bubble: false, bbox: body.box, src: body.src ?? "よみ", tr: body.tr ?? "Read", hand: true });
      return { unit: p.units.length, queued: !body.src };
    },
    // a part of an 800 × 1100 page picture, one grey per kind (src = 200, out = 255, clean = 230), as the app cuts it: kept
    // on the page, whole pixels, scaled to maxSide (up to 2 ×)
    async crop(id, kind, name, rect, side) {
      calls.push(["crop", id, kind, name, rect.slice(), side]);
      if (opts.cropFails) throw new Error("made-up crop failure");
      const r = [Math.max(0, Math.floor(rect[0])), Math.max(0, Math.floor(rect[1])), Math.min(800, Math.ceil(rect[2])), Math.min(1100, Math.ceil(rect[3]))];
      const s = Math.min(2, side / Math.max(r[2] - r[0], r[3] - r[1]));
      const width = Math.max(1, Math.round((r[2] - r[0]) * s)), height = Math.max(1, Math.round((r[3] - r[1]) * s));
      const g = { src: 200, out: 255, clean: 230 }[kind], data = new Uint8Array(width * height * 4);
      for (let i = 0; i < data.length; i += 4) { data[i] = g; data[i + 1] = g; data[i + 2] = g; data[i + 3] = 255; }
      return { width, height, data, rect: r };
    },
  };
  if (opts.noLetter) { delete b.letter; delete b.addBox; }
  if (opts.noCrop) delete b.crop;
  return b;
}
const tools = (be, route = "local", pictures = false, extra = {}) => M.makeTools(DEFS, be, { route, picturesAllowed: pictures, ...extra });
const PNG_HOST = { encodePNG: D.encodePNG };
const imagesOf = (r) => r.content.filter((c) => c.type === "image");
const picOf = (img) => D.decodePNG(Buffer.from(img.data, "base64"));
const px = (p, x, y) => Array.from(p.data.subarray((y * p.width + x) * 4, (y * p.width + x) * 4 + 4));
const sc = (r) => r.structuredContent;
const errOf = (r) => (r.isError ? r.structuredContent.error.code : null);

// ---------------------------------------------------------------- the definitions
{
  const by = Object.fromEntries(DEFS.map((d) => [d.name, d]));
  check(NEW.every((n) => by[n] && eq(by[n].routes, ["local", "hosted"])), "the seven tools are in tools.json, on both routes");
  check(NEW.filter((n) => by[n].costs).join() === "add_text_box", "only add_text_box may start a model run (a box without its texts)");
  check(by.get_line_review.pictures === "required" && by.letter_lines.pictures === "optional" && by.get_page_picture.pictures === "required"
    && NEW.filter((n) => by[n].pictures).join() === "letter_lines,get_line_review", "the picture flag the tab's gate reads: required / optional");
  check(eq(by.letter_lines.inputSchema.properties.review.enum, ["lines", "page", "none"]) && by.get_line_review.inputSchema.properties.lines.maxItems === 8,
    "letter_lines review = lines | page | none; get_line_review takes at most 8 lines");
  check(["get_project_text", "get_lettering_guide", "get_lettering_facts", "get_line_review"].every((n) => by[n].annotations.readOnlyHint === true)
    && ["hand_in_translations", "letter_lines", "add_text_box"].every((n) => by[n].annotations.readOnlyHint === false
      && by[n].annotations.destructiveHint === false), "readers read-only; writers not destructive");
  check(NEW.every((n) => "project_id" in by[n].inputSchema.properties && !JSON.stringify(by[n]).includes("chapter")),
    "project_id, and no 'chapter' in the new tools");
  const t = tools(backend()), hosted = tools(backend(), "hosted");
  check(NEW.every((n) => t.has(n) && hosted.has(n)), "offered on the local route and the hosted one");
  check(M.BACKEND_METHODS.includes("letter") && M.BACKEND_METHODS.includes("addBox") && M.BACKEND_METHODS.includes("crop"),
    "BACKEND_METHODS lists letter, addBox, crop");
  check(M.stepText({ who: "agent", what: "letter", n: 2 }) === "Agent — lettering of 2 lines", "a letter step in words: " + M.stepText({ who: "agent", what: "letter", n: 2 }));
}

// ---------------------------------------------------------------- get_project_text
{
  const be = backend(), t = tools(be);
  const r = sc(await t.call("get_project_text", { project_id: "p1" }));
  check(r.style_note === "Keep it casual." && eq(r.names, [{ source: "ミナ", reading: "Mina" }]) && r.from === "ja" && r.to === "en",
    "the style note and the names (an empty reading left out) come with the text");
  check(eq(r.pages.map((p) => p.page), ["001", "002", "004"]) && eq(r.pages.map((p) => p.position), [1, 2, 3]),
    "every shown page in reading order, positions over the shown pages (the hidden page left out)");
  const p1 = r.pages[0], l = Object.fromEntries(p1.lines.map((x) => [x.line, x]));
  check(p1.who === "agent" && p1.waiting_lines === 2 && p1.lettered === true, `page 001: who agent, 2 lines waiting (the page's counts) ${JSON.stringify([p1.who, p1.waiting_lines])}`);
  check(l[1].lettering === "agent" && !("needs_translation" in l[1]) && l[1].translation === "Hello"
    && l[2].needs_translation === true && l[2].lettering === null && l[3].unsure === true && l[3].kind === "caption"
    && l[4].unread === true && l[4].keep === true && l[4].kind === "sound effect" && !("needs_translation" in l[4]),
    "per line: lettering, needs_translation, unsure, unread, keep, kind (flags only when true)");
  const p2 = r.pages[1].lines;
  check(p2[0].lettering === "app" && p2[1].lettering === "agent_stale" && r.pages[1].waiting_lines === 0 && r.pages[1].who === "app",
    "app = this app's letterer; a stale look = agent_stale; an app page has no waiting lines");
  check(r.pages[2].lines[0].waiting === true && !("needs_translation" in r.pages[2].lines[0]) && r.pages[2].waiting_lines === 0,
    "a line waiting for the translator model needs no translation from the agent");
  check(eq(r.totals, { pages: 3, lines: 6, translated: 3, untranslated: 2, agent_lettered: 1, waiting_for_lettering: 0 })
    && r.next_cursor === null && r.state === "awaiting" && r.awaiting.agent.lines === 4,
    `totals over the pages asked for, no next page, the waiting counts ${JSON.stringify(r.totals)}`);
  const u = sc(await t.call("get_project_text", { project_id: "p1", only: "untranslated" }));
  check(eq(u.pages.map((p) => [p.page, p.lines.map((x) => x.line)]), [["001", [2, 3]]]), "only untranslated: the lines that need a translation, pages without any left out");
  const ag = sc(await t.call("get_project_text", { project_id: "p1", only: "agent_pages", pages: [1, "002"] }));
  check(eq(ag.pages.map((p) => p.page), ["001"]) && ag.totals.pages === 1, "only agent_pages together with pages: page 001 alone");
  const a1 = sc(await t.call("get_project_text", { project_id: "p1", max_lines: 3 }));
  check(eq(a1.pages.map((p) => p.page), ["001"]) && a1.next_cursor === "2", `max_lines 3: whole page 001 (4 lines, the first page always comes), next_cursor "2" (${a1.next_cursor})`);
  const a2 = sc(await t.call("get_project_text", { project_id: "p1", max_lines: 3, cursor: a1.next_cursor }));
  check(eq(a2.pages.map((p) => p.page), ["002", "004"]) && a2.next_cursor === null, "… the next call: pages 002 and 004 (3 lines), no next");
  const a3 = sc(await t.call("get_project_text", { project_id: "p1", max_lines: 1, cursor: "2" }));
  check(eq(a3.pages.map((p) => p.page), ["002"]) && a3.next_cursor === "3", "max_lines 1 from cursor 2: page 002 alone (2 lines), next_cursor 3");
  check(errOf(await t.call("get_project_text", { project_id: "p1", cursor: "x" })) === "bad_arguments"
    && errOf(await t.call("get_project_text", { project_id: "p1", only: "some" })) === "bad_arguments"
    && errOf(await t.call("get_project_text", { project_id: "nope" })) === "not_found", "a bad cursor, a bad only, an unknown project are refused");
  // the byte limit: long lines make pages stop the answer before max_lines
  const big = backend(); const j = big.job();
  j.pages = Array.from({ length: 6 }, (_, i) => ({ name: String(i + 1).padStart(3, "0"), w: 800, h: 1100, done: true, who: "agent",
    units: Array.from({ length: 10 }, (_, k) => ({ id: k + 1, bubble: true, bbox: [0, 0, 10, 10], src: "あ".repeat(400), tr: "x".repeat(1500) })) }));
  const rb = sc(await tools(big).call("get_project_text", { project_id: "p1" }));
  const size = new TextEncoder().encode(JSON.stringify(rb)).length;
  check(rb.pages.length >= 1 && rb.pages.length < 6 && rb.next_cursor === String(rb.pages.length + 1) && size <= L.LETTER_LIMITS.answer_bytes + 100,
    `about 100 KB of data per answer: ${rb.pages.length} of 6 pages, ${size} bytes, next_cursor ${rb.next_cursor}`);
}

// ---------------------------------------------------------------- hand_in_translations
{
  const be = backend(), t = tools(be);
  const res = await t.call("hand_in_translations", { project_id: "p1", pages: [
    { page: 1, lines: [{ line: 2, text: "How are you?", was: "" }, { line: 3, text: "BOOM", lettering: "app" }] }] });
  const r = sc(res), sent = be.calls.find((c) => c[0] === "letter");
  check(!res.isError && eq(sent[2], { pages: [{ page: "001", lines: [{ id: 2, tr: "How are you?", was: "" }, { id: 3, tr: "BOOM", lettering: "app" }] }] }),
    "the one body: a page position becomes its name, line -> id, text -> tr, was and lettering passed on " + JSON.stringify(sent && sent[2]));
  check(r.lines === 2 && r.lettering === "done" && eq(r.pages, [{ page: "001", lines: 2, step: "s0007", lettered: true, waiting_lines: 0 }])
    && r.changed.length === 2 && r.changed[1].includes("this app's letterer") && r.changed[0].includes("How are you?")
    && eq(r.filled, { lines: 5, of: 6 }) && !("lines_now" in r.pages[0]),
    "answer: the page's step, lettered and waiting lines read again, changed as sentences, filled " + JSON.stringify(r.pages));
  check(be.calls.filter((c) => c[0] === "project").length === 2, "the project read once before and once after (local route)");
  // the core's skipped and clamps, the hosted route
  const be2 = backend({ letter: () => ({ pages: [], lines: 0, lettering: "none",
    skipped: [{ page: "003", line: 1, why: "page_hidden" }, { page: "001", line: 2, why: "changed" }],
    clamped: [{ page: "001", line: 3, notes: ["letter_height_px 900 -> 400"] }] }) });
  const r2 = sc(await tools(be2, "hosted").call("hand_in_translations", { project_id: "p1", pages: [
    { page: "003", lines: [{ line: 1, text: "Hidden" }] }, { page: "001", lines: [{ line: 2, text: "Hi", was: "Old" }] }] }));
  check(eq(r2.skipped, [{ page: "003", line: 1, why: "hidden" }, { page: "001", line: 2, why: "changed" }]) && r2.changed.length === 0
    && eq(r2.clamps, [{ page: "001", line: 3, said: ["letter_height_px 900 -> 400"] }]) && r2.lettering === "none" && !("filled" in r2),
    "skipped (page_hidden -> hidden), clamps (notes -> said), nothing counted as changed, nothing read again on the hosted route");
  check(be2.calls.filter((c) => c[0] === "project").length === 1, "… the hosted route reads the project once");
  const be3 = backend({ letter: (body) => ({ pages: body.pages.map((p) => ({ page: p.page, lines: p.lines.length, step: null })), lines: 1, lettering: "queued" }) });
  const r3 = await tools(be3, "hosted").call("hand_in_translations", { project_id: "p1", pages: [{ page: "001", lines: [{ line: 2, text: "Hi" }] }] });
  check(sc(r3).lettering === "queued" && r3.content[0].text.includes("wait_for_project") && !("lettered" in sc(r3).pages[0]),
    "queued: the answer says to follow it with wait_for_project");
  // refusals before anything is sent
  const refuse = async (args, code, msg, be4 = backend(), route = "local") => {
    const rr = await tools(be4, route).call("hand_in_translations", { project_id: "p1", ...args });
    check(errOf(rr) === code && !be4.calls.some((c) => c[0] === "letter"), `${msg}: ${code} and nothing sent (${errOf(rr)}: ${rr.isError ? rr.structuredContent.error.message : ""})`);
  };
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a" }, { line: 2, text: "b" }] }] }, "bad_arguments", "a line given twice");
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a" }] }, { page: 1, lines: [{ line: 3, text: "b" }] }] }, "bad_arguments", "a page given twice (name and position)");
  await refuse({ pages: [{ page: "001", lines: [{ line: 9, text: "a" }] }] }, "not_found", "a line the page does not have");
  await refuse({ pages: [{ page: "099", lines: [{ line: 1, text: "a" }] }] }, "not_found", "a page the project does not have");
  await refuse({ pages: [{ page: "001", lines: [{ line: 2 }] }] }, "bad_arguments", "a line without text (schema)");
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a", lettering: "mine" }] }] }, "bad_arguments", "a lettering that is neither spec, svg nor app");
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a", lettering: { spec: SPEC, svg: "<svg/>" } }] }] }, "bad_arguments", "spec and svg at once");
  await refuse({ pages: Array.from({ length: 2 }, (_, i) => ({ page: i + 1, lines: Array.from({ length: 251 }, (_, k) => ({ line: 1 + (k % 2), text: "a" })) })) },
    "bad_arguments", "more than 500 lines in one call");
  const fat = backend(); fat.job().pages[0].units = Array.from({ length: 120 }, (_, k) => ({ id: k + 1, bubble: true, bbox: [0, 0, 9, 9], src: "あ", tr: "" }));
  await refuse({ pages: [{ page: "001", lines: Array.from({ length: 120 }, (_, k) => ({ line: k + 1, text: "y".repeat(1900) })) }] }, "bad_arguments", "more than 200 KB in one call", fat);
  const busy = backend(); busy.job().state = "translating";
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a" }] }] }, "busy", "the project at work", busy);
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a" }] }] }, "not_available", "a back end without letter", backend({ noLetter: true }));
  await refuse({ pages: [{ page: "001", lines: [{ line: 2, text: "a" }] }] }, "not_available", "features.letter false", backend({ features: { letter: false } }), "hosted");
  // a refusal of the app comes back with its code and sentence
  const be5 = backend({ letter: () => { throw new M.ToolError("bad_arguments", "page 001, line 2: the lettering does not write the line's translation"); } });
  const r5 = await tools(be5).call("letter_lines", { project_id: "p1", pages: [{ page: "001", lines: [{ line: 2, lettering: { spec: SPEC } }] }] });
  check(errOf(r5) === "bad_arguments" && r5.structuredContent.error.message.includes("does not write"), "the app's refusal is passed on with its sentence");
}

// ---------------------------------------------------------------- letter_lines
{
  const be = backend({ svg: true }), t = tools(be);
  const res = await t.call("letter_lines", { project_id: "p1", pages: [{ page: "001", lines: [
    { line: 1, lettering: { spec: { ...SPEC, font: "x" } } }, { line: 2, lettering: { svg: "<svg viewBox='0 0 10 10'><text>Hi</text></svg>" }, text: "Hi" },
    { line: 3, lettering: "app", was: "" }] }] });
  const r = sc(res), sent = be.calls.find((c) => c[0] === "letter")[2];
  check(!res.isError && eq(sent.pages[0].lines.map((o) => Object.keys(o).sort().join("+")), ["id+lettering", "id+lettering+tr", "id+lettering+was"]),
    "letter_lines sends lettering (and text -> tr, was) per line");
  const now = Object.fromEntries((r.pages[0].lines_now || []).map((x) => [x.line, x]));
  check(now[1]?.lettered === "agent" && now[1].letter_height_px === 30 && now[1].original_px === 25 && now[1].size_ratio === 1.2
    && eq(now[1].faults, ["outside"]) && now[1].font_used === "fallback_key" && eq(now[1].area, [1, 3, 30, 40])
    && now[3]?.lettered === "app_by_agent" && !("font_used" in now[3]),
    "lines_now: who letters it, letter height, original size, ratio, faults, the covering face, the area in whole pixels " + JSON.stringify(now[1]));
  check(r.changed.some((s) => s.includes("own lettering (SVG)")) && r.changed.some((s) => s.includes("own lettering (spec)")) && res.content[0].text.includes("lettered"),
    "changed says which kind of lettering each line got");
  check(errOf(await t.call("letter_lines", { project_id: "p1", pages: [{ page: "001", lines: [{ line: 1, text: "Hi" }] }] })) === "bad_arguments",
    "letter_lines without a lettering is refused (schema)");
}

// ---------------------------------------------------------------- get_lettering_guide, get_lettering_facts
{
  const t = tools(backend({ svg: true }));
  const g = sc(await t.call("get_lettering_guide", { project_id: "p1" }));
  check(g.svg.available === true && g.target === "en" && eq(g.directions, ["horizontal"]) && g.project_font === "comic" && g.style_note === "Keep it casual."
    && "guide" in g && "spec_fields" in g && Array.isArray(g.faces), "the guide: SVG available as the app says, the project's language, directions, font, style note");
  const g0 = sc(await tools(backend()).call("get_lettering_guide", {}));
  check(g0.svg.available === false && !("target" in g0), "without a project: no project fields; SVG off where the app says so");
  const f = sc(await t.call("get_lettering_facts", { project_id: "p1", page: "001" }));
  const by = Object.fromEntries(f.lines.map((x) => [x.line, x]));
  check(eq(f.lines.map((x) => x.line), [1, 2, 3]) && f.size.w === 800 && f.style_note === "Keep it casual." && f.pictures_allowed === false,
    "facts: every line with text (the unread one left out), the page size, the style note, pictures_allowed");
  check(eq(by[1].original, { letter_px: 28, fill: "#000000", outline: null, outline_px: null, angle_deg: null, writing: "vertical", stacked: null })
    && by[1].now.by === "agent" && by[1].now.size_px === 30 && eq(by[1].now.look.spec, SPEC) && eq(by[1].balloon, [30, 30, 250, 150]) && eq(by[1].panel, [0, 0, 800, 550]),
    "a lettered line: the original from the fit report, now with its stored look, the balloon, the panel");
  check(by[2].original.letter_px === 26 && by[2].original.writing === "horizontal" && by[2].original.fill === "#111111" && by[2].now.by === null,
    "a line not lettered yet: the original from the facts file");
  check(by[3].original === null && by[3].balloon === null && eq(by[3].panel, [0, 550, 800, 1100]), "no measures yet: original null; outside balloons: balloon null");
  const f2 = sc(await t.call("get_lettering_facts", { project_id: "p1", page: 1, lines: [4] }));
  check(eq(f2.lines.map((x) => x.line), [4]), "lines asks for a line by number, the unread one too");
  check(errOf(await t.call("get_lettering_facts", { project_id: "p1", page: "001", lines: [9] })) === "not_found"
    && errOf(await t.call("get_lettering_facts", { project_id: "p1", page: "003" })) === "hidden", "an unknown line: not_found; a hidden page: hidden");
  check(!("widths" in by[1]) && g0.guide === "" && eq(g0.faces, []), "no lettering data on the host: an empty guide, no widths");
}

// ---------------------------------------------------------------- host.lettering (mcp/lettering.json; the tab's copy)
{
  const LET = { version: 1, guide: "Made-up guide.", spec_fields: { face: { type: "string" } }, faces: [{ face: "comic" }], faces_hosted: [{ face: "hosted_comic" }],
    fonts: { comic: { label: "Comic", langs: ["en", "es"], letter_per_size: { latin: 0.5, ko: 0.8 }, advance: { latin_upper: 0.3, latin_lower: 0.25, space: 0.15, punct: 0.15, hangul: 0.8 } },
      serif: { label: "Serif", langs: ["en"], machine: true, letter_per_size: { latin: 0.7 }, advance: { latin_lower: 0.5 } },
      kofont: { label: "Ko", langs: ["ko"], letter_per_size: { ko: 0.9 }, advance: { hangul: 0.9 } } }, svg: { rules: "Made-up rules." } };
  const g = sc(await tools(backend(), "local", false, { lettering: LET }).call("get_lettering_guide", {}));
  const gh = sc(await tools(backend(), "hosted", false, { lettering: LET }).call("get_lettering_guide", {}));
  check(g.guide === "Made-up guide." && eq(g.faces, [{ face: "comic" }]) && g.svg.rules === "Made-up rules." && eq(g.spec_fields, LET.spec_fields)
    && eq(gh.faces, [{ face: "hosted_comic" }]), "the guide from host.lettering; the hosted route lists its own faces");
  check(eq(g.fonts, { comic: { label: "Comic", langs: ["en", "es"] }, serif: { label: "Serif", langs: ["en"] }, kofont: { label: "Ko", langs: ["ko"] } })
    && eq(Object.keys(gh.fonts), ["comic", "kofont"]), "no project: every font's label and languages only; the hosted route leaves out the computer's fonts");
  const gp = sc(await tools(backend(), "local", false, { lettering: LET }).call("get_lettering_guide", { project_id: "p1" }));
  const gph = sc(await tools(backend(), "hosted", false, { lettering: LET }).call("get_lettering_guide", { project_id: "p1" }));
  check(eq(Object.keys(gp.fonts), ["comic", "serif"]) && eq(gp.fonts.comic, { label: "Comic", letter_per_size: LET.fonts.comic.letter_per_size, advance: LET.fonts.comic.advance })
    && eq(Object.keys(gph.fonts), ["comic"]) && gp.target === "en" && gp.project_font === "comic", "with a project: the fonts of its language with their measures (hosted: bundled ones only)");
  const gpa = sc(await tools(backend({ targetFonts: { serif: "Serif", other: "Other" } }), "local", false, { lettering: LET }).call("get_lettering_guide", { project_id: "p1" }));
  check(eq(gpa.fonts, { serif: { label: "Serif", letter_per_size: { latin: 0.7 }, advance: { latin_lower: 0.5 } }, other: { label: "Other" } }),
    "the app's own font list for the language wins (installed here); a font without measures keeps its label");
  check(LET.fonts.comic.langs.length === 2 && LET.fonts.serif.machine === true, "the guide's answer does not change the data it was made from");
  const gh2 = sc(await tools(backend(), "hosted", false, { lettering: { ...LET, faces_hosted: [] } }).call("get_lettering_guide", {}));
  check(eq(gh2.faces, [{ face: "comic" }]), "no hosted faces in the data: the hosted route lists the faces");
  const f = sc(await tools(backend(), "local", false, { lettering: LET }).call("get_lettering_facts", { project_id: "p1", page: "001", lines: [1] }));
  check(eq(f.lines[0].widths, { font: "comic", one_line: 2.6, two_lines: 1.3, three_lines: 0.87 }), "widths from the font's measures (advance ÷ letter_per_size of the script): " + JSON.stringify(f.lines[0].widths));
  // a Hangul line is sized by the syllable (ko), a class the font lacks gets a typical width, accents count as their letter
  const be = backend();
  be.job().pages[0].units[0].tr = "안녕 é";
  const fk = sc(await tools(be, "local", false, { lettering: LET }).call("get_lettering_facts", { project_id: "p1", page: "001", lines: [1] }));
  check(eq(fk.lines[0].widths, { font: "comic", one_line: 2.5, two_lines: 1.25, three_lines: 0.83 }), "a Hangul line: widths in syllable heights: " + JSON.stringify(fk.lines[0].widths));
  const LET2 = { ...LET, fonts: { comic: { label: "Comic", advance: { latin_lower: 0.5 } } } };
  const f2 = sc(await tools(backend(), "local", false, { lettering: LET2 }).call("get_lettering_facts", { project_id: "p1", page: "001", lines: [1] }));
  check(!("widths" in f2.lines[0]), "a font without letter_per_size: no widths");
}

// ---------------------------------------------------------------- get_line_review
{
  check(errOf(await tools(backend(), "local", false, PNG_HOST).call("get_line_review", { project_id: "p1", page: "001" })) === "pictures_off",
    "pictures not allowed: pictures_off");
  check(errOf(await tools(backend({ noCrop: true }), "local", true, PNG_HOST).call("get_line_review", { project_id: "p1", page: "001" })) === "not_available"
    && errOf(await tools(backend(), "local", true).call("get_line_review", { project_id: "p1", page: "001" })) === "not_available",
    "a back end without crop, or a host without encodePNG: not_available");
  const be = backend(), t = tools(be, "local", true, PNG_HOST);
  const res = await t.call("get_line_review", { project_id: "p1", page: "001" });
  const r = sc(res), imgs = imagesOf(res), crops = be.calls.filter((c) => c[0] === "crop");
  // line 1: bbox [40, 40, 240, 140] ∪ area [50, 50, 230, 130] grown by 40 % of 200 = 80 -> [0, 0, 320, 220] on the page;
  // 512 / 320 = 1.6 -> each panel 512 × 352, the sheet 512 + 6 + 512
  check(!res.isError && imgs.length === 1 && eq(r.pictures.map((x) => x.line), [1]) && eq(r.panels, ["original", "now"]),
    "by default the lines the agent lettered (line 1), ORIGINAL | NOW");
  check(eq(crops.map((c) => [c[2], c[3], c[4], c[5]]), [["src", "001", [0, 0, 320, 220], 512], ["out", "001", [0, 0, 320, 220], 512]]),
    "the same part of the original and of the page now, at most 512 px: " + JSON.stringify(crops.map((c) => c.slice(2))));
  const p = picOf(imgs[0]), v = r.pictures[0];
  check(p.width === 1030 && p.height === 352 && v.width === 1030 && v.height === 352 && eq(v.crop, [0, 0, 320, 220]) && v.scale === 1.6,
    `the sheet: two panels and the gap; crop and scale said (${p.width} × ${p.height}, ${v.scale})`);
  // the bbox's top-left (40, 40) is at (64, 64) in a panel: the mark's corner square 1 px outside it, at (61..62, 61..62)
  check(eq(px(p, 62, 62), [255, 0, 255, 255]) && eq(px(p, 518 + 62, 62), [255, 0, 255, 255]) && eq(px(p, 100, 100), [200, 200, 200, 255])
    && eq(px(p, 518 + 100, 100), [255, 255, 255, 255]) && eq(px(p, 514, 100), [128, 128, 128, 255]),
    "magenta corners at the original's place in both panels; the original's and the page's own pixels; the grey gap");
  check(v.original_px === 28 && v.size_px === 30 && v.size_ratio === 1.07 && v.by === "agent" && eq(v.faults, [])
    && res.content[0].type === "text" && res.content[2].type === "text" && res.content[2].text.includes("ORIGINAL | NOW")
    && res.content[2].text.includes("top-left at 0, 0") && res.content[res.content.length - 1].type === "text",
    "the numbers per line, and a caption after each picture");
  be.calls.length = 0;
  const e3 = await t.call("get_line_review", { project_id: "p1", page: "001", lines: [2, 2], with_erased: true });
  check(!e3.isError && eq(sc(e3).panels, ["original", "now", "erased"]) && picOf(imagesOf(e3)[0]).width > 1030 && sc(e3).pictures.length === 1
    && be.calls.filter((c) => c[0] === "crop").map((c) => c[2]).join() === "src,out,clean" && sc(e3).pictures[0].by === null,
    "lines (a line given twice counts once), with_erased: the erased page as a third panel; a line not lettered yet by nobody");
  const wp = sc(await t.call("get_line_review", { project_id: "p1", page: "001", whole_page: true }));
  check(wp.pictures.length === 1 && eq(wp.pictures[0].crop, [0, 0, 800, 1100]) && wp.pictures[0].scale === 1 && eq(wp.pictures[0].lines, [1]),
    "whole_page: one picture of the page at its own size (never enlarged) with the marks of the agent's lines");
  check(errOf(await t.call("get_line_review", { project_id: "p1", page: "004" })) === "not_found"
    && errOf(await t.call("get_line_review", { project_id: "p1", page: "001", lines: [9] })) === "not_found"
    && errOf(await t.call("get_line_review", { project_id: "p1", page: "001", lines: [1, 2, 3, 4, 5, 6, 7, 8, 9] })) === "bad_arguments",
    "a page not lettered yet, an unknown line: not_found; more than 8 lines: refused (schema)");
  const all = sc(await t.call("get_line_review", { project_id: "p1", page: "002" }));
  check(eq(all.pictures.map((x) => x.line), [1, 2]) && all.pictures[1].by === "agent_stale", "no line of the agent's: every lettered line");
  // ten lines lettered by the agent: 8 pictures, 2 left out
  const be10 = backend(), t10 = tools(be10, "local", true, PNG_HOST);
  for (let i = 0; i < 10; i++) be10.job().pages[1].units.push({ id: 3 + i, kind: null, bubble: true, bbox: [10, 200 + i * 80, 200, 260 + i * 80], src: "x", tr: "X", lettering: "agent", fit: { size: 20 } });
  const r10 = await t10.call("get_line_review", { project_id: "p1", page: "002" });
  check(imagesOf(r10).length === 8 && eq(sc(r10).left_out, [11, 12]) && r10.content[0].text.includes("2 more line(s) not shown"),
    "at most 8 pictures; left_out names the rest");
  const big = tools(be10, "local", true, { encodePNG: () => new Uint8Array(3 * 1024 * 1024) });
  const rb = await big.call("get_line_review", { project_id: "p1", page: "002" });
  check(imagesOf(rb).length === 1 && sc(rb).left_out.length === 9, "4 MB per answer: a 3 MB picture, the next ones left out");
}

// ---------------------------------------------------------------- letter_lines: the review pictures in the same answer
{
  const send = (t, review) => t.call("letter_lines", { project_id: "p1", ...(review ? { review } : {}), pages: [{ page: "001", lines: [
    { line: 1, lettering: { spec: SPEC } }, { line: 3, lettering: "app", was: "" }] }] });
  const be = backend(), t = tools(be, "local", true, PNG_HOST);
  const res = await send(t);
  const r = sc(res);
  check(!res.isError && imagesOf(res).length === 2 && r.review.pictures === 2 && eq(r.review.shown.map((x) => x.line), [1, 3])
    && res.content[0].text.includes("Review pictures below") && eq(res.content.map((c) => c.type), ["text", "image", "text", "image", "text", "text"]),
    "review lines (default): one picture per lettered line, after the summary, each with its caption, the data last");
  check(be.calls.findIndex((c) => c[0] === "crop") > be.calls.findIndex((c) => c[0] === "letter"), "the pictures are cut after the write");
  const rp = await send(tools(backend(), "local", true, PNG_HOST), "page");
  check(imagesOf(rp).length === 1 && eq(sc(rp).review.shown[0].lines, [1, 3]) && eq(sc(rp).review.shown[0].crop, [0, 0, 800, 1100]),
    "review page: one picture of the whole page with both lines' marks");
  const rn = await send(tools(backend(), "local", true, PNG_HOST), "none");
  check(imagesOf(rn).length === 0 && sc(rn).review.pictures === 0, "review none: numbers only");
  const off = await send(tools(backend(), "local", false, PNG_HOST));
  check(imagesOf(off).length === 0 && sc(off).review.why.startsWith("pictures_off") && sc(off).pages[0].lines_now.length === 2,
    "pictures not allowed: the numbers in lines_now, the review says why");
  const bad = await send(tools(backend({ cropFails: true }), "local", true, PNG_HOST));
  check(!bad.isError && sc(bad).lines === 2 && sc(bad).review.pictures === 0 && sc(bad).review.why.includes("made-up crop failure"),
    "a picture that cannot be made after the write: the write stands, the review says so");
  const hb = backend({ letter: () => ({ pages: [{ page: "001", lines: 2, step: null }], lines: 2, skipped: [], clamped: [], lettering: "queued" }) });
  const hres = await send(tools(hb, "hosted", true, PNG_HOST));
  check(imagesOf(hres).length === 0 && !("review" in sc(hres)) && hres.content[0].text.includes("wait_for_project, then look with get_line_review")
    && !hb.calls.some((c) => c[0] === "crop"), "hosted (queued): no pictures yet; follow it with wait_for_project, then get_line_review");
}

// ---------------------------------------------------------------- add_text_box
{
  const be = backend(), t = tools(be);
  const d = await t.call("add_text_box", { project_id: "p1", page: "002", box: [100, 200, 300, 260], dry_run: true });
  check(eq(be.calls.find((c) => c[0] === "addBox").slice(1), ["p1", "002", { box: [100, 200, 300, 260], dry: true }])
    && sc(d).source === "よみ" && sc(d).translation === "Read" && sc(d).dry_run === true && be.job().pages[1].units.length === 2,
    "dry_run: the box only, what it would say, nothing written");
  const r = sc(await t.call("add_text_box", { project_id: "p1", page: 2, box: [100, 200, 300, 260], source: "ばん", translation: "Bang", kind: "sfx" }));
  check(eq(be.calls.filter((c) => c[0] === "addBox")[1].slice(1), ["p1", "002", { box: [100, 200, 300, 260], src: "ばん", tr: "Bang", kind: "sfx" }])
    && r.line === 3 && r.source === "ばん" && r.translation === "Bang" && r.lettering === "done", "a box with its texts: line 3, lettered");
  const r2 = await t.call("add_text_box", { project_id: "p1", page: "002", box: [100, 300, 300, 360] });
  check(sc(r2).lettering === "queued" && r2.content[0].text.includes("wait_for_project"), "a box without its texts: read and translated first (queued)");
  check(errOf(await tools(backend({ noLetter: true })).call("add_text_box", { project_id: "p1", page: "002", box: [1, 2, 30, 40] })) === "not_available",
    "a back end without addBox: not_available");
  check(errOf(await t.call("add_text_box", { project_id: "p1", page: "002", box: [1, 2, 3] })) === "bad_arguments", "a box of three numbers: refused (schema)");
}

// ---------------------------------------------------------------- get_page_lines: the lettering field
{
  const r = sc(await tools(backend()).call("get_page_lines", { project_id: "p1", page: "002" }));
  check(eq(r.lines.map((x) => x.lettering), ["app", "agent_stale"]), "get_page_lines carries lettering per line");
}

// ---------------------------------------------------------------- the prompt translate_project (mcp/prompts.json)
{
  const PR = await import(pathToFileURL(path.join(REPO, "mcp", "prompts.mjs")).href);
  const defs = JSON.parse(fs.readFileSync(path.join(REPO, "mcp", "prompts.json"), "utf8")).prompts;
  const P = PR.makePrompts(defs, "local"), H = PR.makePrompts(defs, "hosted");
  const e = P.list().find((p) => p.name === "translate_project");
  check(e && e.title === "Translate a project end to end" && e.description
    && eq(e.arguments.map((a) => [a.name, a.required]), [["project_id", false], ["note", false]])
    && eq(H.list().find((p) => p.name === "translate_project"), e), "translate_project: listed on both routes, two optional arguments");
  const text = (args) => P.get("translate_project", args).messages[0].content.text;
  const t1 = text({ project_id: "20990101-000000_abcdef", note: "Keep the made-up hero's lisp." });
  check(t1.startsWith("Translate and letter Willtoon project 20990101-000000_abcdef for me.") && t1.includes("My wish for this run: Keep the made-up hero's lisp.")
    && !/\{[a-z_]+\}/.test(t1), "translate_project with both arguments: filled in, no placeholder left");
  const t0 = text(undefined);
  check(t0.includes("my Willtoon project (ask me which one") && t0.includes("No extra wish for this run") && !/\{[a-z_]+\}/.test(t0),
    "translate_project with no arguments: the agent asks which project; no placeholder left");
  const named = new Set(DEFS.map((d) => d.name));
  const used = ["get_lettering_guide", "get_lettering_facts", "get_project_text", "set_name", "apply_page_edits", "add_text_box", "get_page_picture",
    "letter_lines", "wait_for_project", "list_projects"];
  check(used.every((n) => t0.includes(n) && named.has(n)), "every tool the procedure names is in its text and in tools.json");
  check(!JSON.stringify(defs).toLowerCase().includes("chapter") && !t1.includes("Keep it casual"),
    "the prompts say project; the style note is not in the prompt (get_project_text carries it)");
  let why = null;
  try { P.get("translate_project", { note: "two\nlines" }); } catch (err) { why = err instanceof PR.PromptError ? err.message : "other"; }
  check(/one line of plain text/.test(why || ""), "a note of two lines: refused (one line of plain text)");
}

console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) process.exit(1);

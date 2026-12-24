// SPDX-License-Identifier: AGPL-3.0-only
// 🤖 The user's own AI agent translates and letters a project itself: what the tools get_project_text,
// hand_in_translations, get_lettering_guide, get_lettering_facts, letter_lines, get_line_review and add_text_box do
// (docs/MCP.md §6). The review pictures are composed by mcp/review_core.mjs from backend.crop(id, kind, name, rect,
// maxSide) -> {width, height, data (RGBA), rect (the page px it covers)} and encoded by host.encodePNG(picture) -> bytes
// (may be async); a route without either answers not_available for them.
// Plain JavaScript without Node imports, like tools.mjs, which spreads these handlers into its own (makeTools): the
// same file runs behind the local bridge and the user's open tab. Nothing here runs a model.
//
// The seam (docs/MCP.md "The seam"): backend.letter(id, {pages: [{page, lines: [{id, tr?, was?, lettering?}]}]}) — the
// one write behind both lettering tools (local: POST …/letter, transapp/letter_write.py; route C: a queued
// task); backend.addBox(id, page, {box, src?, tr?, kind?, dry?}) — ➕ a text box the reader missed. A back
// end without them (or info().features.letter false) answers not_available. The project detail's units carry what the
// lettering tools read: `lettering` ("agent" | "app_by_agent" | "stale"), `look` (the stored lettering without its SVG
// text), `facts` (the original lettering's measures for a line not lettered yet) and `balloon`.
//
// host.lettering: mcp/lettering.json, made by tools/lettering_data.py (the bridge reads it; the tab fetches its byte copy
// web/mcp/lettering.json), null when missing: {version, guide (the lettering guidance, text), spec_fields ({field:
// {type, means, default?, range? / values?, required?}} of a lettering spec, page pixels), faces ([{face, for, latin,
// cyrillic, ja, ko, zh_hans, zh_hant, svg_letter_per_size}]; faces_hosted: the hosted service's bundled fonts), fonts
// ({font key: {label, langs, machine?, letter_per_size: {latin, cyrillic, ko, cjk}, advance: {class: width ÷
// font-size}}}), svg: {rules}}.
import { REVIEW, reviewRect, reviewSheet, scaleOf } from "./review_core.mjs";

const NO_LETTERING = { guide: "", spec_fields: {}, faces: [], faces_hosted: [], fonts: {}, svg: { rules: "" } };

export const LETTER_LIMITS = {
  lines: 500,                  // lines of one hand_in_translations / letter_lines call
  call_bytes: 200 * 1024,      // that call's pages as JSON (the relay's body limit is 256 KiB; transapp line_looks CALL_BYTES)
  // get_project_text: the data of one answer. A tool answer carries its data twice (structuredContent and the text copy
  // of it), so 100 KB of data keeps the whole answer under the relay's 256 KiB
  answer_bytes: 100 * 1024,
  max_lines: 5000, default_lines: 2000,
  changed: 50,                 // sentences in `changed`
};

const STATE_WORD = { agent: "agent", app_by_agent: "app_by_agent", stale: "agent_stale" };
const TEXT_ENC = new TextEncoder();
const bytesOf = (v) => TEXT_ENC.encode(JSON.stringify(v)).length;
const blank = (s) => !String(s ?? "").trim();

// The script a line is sized by (letter_spec.script_of / _probe_char): a Hangul syllable, a full-height Han letter (for
// kana too), a capital Н or H — the keys of a font's letter_per_size.
const scriptOf = (s) => (/[ᄀ-ᇿ㄰-㆏가-힣]/.test(s) ? "ko"
  : /[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]/.test(s) ? "cjk"
  : /[Ѐ-ԯ]/.test(s) ? "cyrillic" : "latin");
/** The class of one character for the width estimate (tools/lettering_data.py CLASSES); accents count as their letter. */
function charClass(ch) {
  if (/\s/.test(ch)) return "space";
  const c = ch.codePointAt(0);
  if ((c >= 0xac00 && c <= 0xd7a3) || (c >= 0x1100 && c <= 0x11ff) || (c >= 0x3130 && c <= 0x318f)) return "hangul";
  if ((c >= 0x3040 && c <= 0x30ff) || (c >= 0x31f0 && c <= 0x31ff)) return "kana";
  if ((c >= 0x3400 && c <= 0x4dbf) || (c >= 0x4e00 && c <= 0x9fff) || (c >= 0xf900 && c <= 0xfaff)) return "han";
  if ((c >= 0x3000 && c <= 0x303f) || (c >= 0xff00 && c <= 0xffef)) return "punct_wide";
  const b = ch.normalize("NFD")[0];
  if (/[a-z]/.test(b)) return "latin_lower";
  if (/[A-Z]/.test(b)) return "latin_upper";
  if (/[0-9]/.test(b)) return "digit";
  if (/[а-џ]/.test(b)) return "cyrillic_lower";
  if (/[Ѐ-Я]/.test(b)) return "cyrillic_upper";
  return "punct";
}
// a class the font has no letter of (another face letters those): a typical width ÷ font-size
const ADVANCE_GUESS = { space: 0.28, hangul: 0.92, kana: 0.95, han: 0.95, punct_wide: 0.95, latin_lower: 0.5, latin_upper: 0.65,
  digit: 0.55, cyrillic_lower: 0.55, cyrillic_upper: 0.68, punct: 0.3 };

/** k: what makeTools shares — {backend, host, info, project (the project detail), pageOf, unitOf, shown, head, atWork,
 *  faultsOf, ToolError, result, q, kindOf, ints, toBase64}. -> the handlers by tool name. */
export function letterTools(k) {
  const { backend, host, info, pageOf, unitOf, shown, atWork, faultsOf, ToolError, result, q, kindOf, ints, toBase64 } = k;
  const project = k.project;
  const LET = () => (host.lettering && typeof host.lettering === "object" ? { ...NO_LETTERING, ...host.lettering } : NO_LETTERING);

  /** Who letters a line now: "agent" (its own lettering), "app_by_agent" (this app's letterer, the agent's choice),
   *  "agent_stale" (its own lettering no longer matches the translation: this app letters it), "app" (this app's
   *  letterer), null (nothing lettered: no translation, kept as drawn, or the page is not lettered yet). */
  const letteringOf = (u) => STATE_WORD[u.lettering] || (u.fit && !u.keep && !blank(u.tr) ? "app" : null);
  const unread = (u) => blank(u.src) && blank(u.tr);
  const needsText = (u) => !u.keep && !blank(u.src) && blank(u.tr) && !u.pending;
  const ownLettered = (u) => u.lettering === "agent" || u.lettering === "app_by_agent";
  const whoOf = (p) => p.who || "app";
  const styleNote = (j) => (typeof j.options?.style_note === "string" && j.options.style_note ? j.options.style_note : null);
  const namesOf = (j) => Object.entries(j.glossary && typeof j.glossary === "object" ? j.glossary : {})
    .filter(([, v]) => typeof v === "string" && v).map(([source, reading]) => ({ source, reading }));
  /** 🤖 / ✍ pages: their lines still without a translation (the counts the detail gives, when it has them). */
  const waitingLines = (p) => {
    if (whoOf(p) === "app") return 0;
    const c = p.lines;
    if (c && Number.isInteger(c.of) && Number.isInteger(c.filled)) return Math.max(0, c.of - c.filled);
    return p.units.filter(needsText).length;
  };
  /** A page by its name (a hidden one too: the write skips it and says so) or its position among the shown pages. */
  function findPage(j, page) {
    if (typeof page === "number") return pageOf(j, page);
    return (j.pages || []).find((x) => x.name === String(page)) || pageOf(j, page);
  }
  async function canLetter(what) {
    if (typeof backend.letter !== "function" || (await info()).features?.letter === false)
      throw new ToolError("not_available", `this Willtoon cannot take ${what} from an agent yet (update the app)`);
  }

  // ---------------------------------------------------------------- get_project_text
  function lineText(u) {
    const v = { line: u.id, kind: kindOf(u), source: u.src ?? "", translation: u.tr ?? "", lettering: letteringOf(u) };
    if (u.keep) v.keep = true;
    if (unread(u)) v.unread = true;
    if (u.low) v.unsure = true;
    if (u.pending) v.waiting = true;
    if (needsText(u)) v.needs_translation = true;
    return v;
  }

  // ---------------------------------------------------------------- the review pictures (get_line_review, letter_lines)
  const PANEL_WORD = { src: "original", out: "now", clean: "erased" };
  /** null = review pictures can be made here; else why not ("pictures_off" | "not_available"). */
  const reviewBlocked = () => (!host.picturesAllowed ? "pictures_off"
    : typeof backend.crop !== "function" || typeof host.encodePNG !== "function" ? "not_available" : null);
  function lineNumbers(u) {
    const size = u.fit?.size ?? null, orig = u.fit?.src_px ?? u.facts?.src_px ?? null;
    return { by: letteringOf(u), area: ints(u.area), size_px: size, original_px: orig,
      size_ratio: size && orig ? Math.round((size / orig) * 100) / 100 : null, faults: faultsOf(u) };
  }
  /** What one picture shows: one line (its part of the page) or a whole page with the lines' marks. */
  function reviewItem(p, units, whole) {
    // (a whole page is never enlarged: at most its own size)
    if (whole) return { p, units, whole, rect: [0, 0, p.w || 100000, p.h || 100000], side: Math.min(REVIEW.whole, Math.max(p.w || 0, p.h || 0) || REVIEW.whole) };
    const u = units[0], rect = reviewRect([u.bbox, u.area, u.look?.region], p.w, p.h);
    return rect ? { p, units, whole, rect, side: REVIEW.panel } : null;
  }
  /** The pictures, at most REVIEW.pictures and REVIEW.answer_bytes; the rest listed in left_out. kinds: the panels in
   *  their order. -> {content (image + caption per picture), pictures (their numbers), left_out [{page, line}]} */
  async function reviewPictures(j, items, kinds) {
    const content = [], pictures = [], leftOut = [];
    let bytes = 0;
    const panels = kinds.map((k) => PANEL_WORD[k]);
    for (const it of items) {
      const skip = () => leftOut.push(...it.units.map((u) => ({ page: it.p.name, line: u.id })));
      if (pictures.length >= REVIEW.pictures || bytes >= REVIEW.answer_bytes) { skip(); continue; }
      const parts = [];
      for (const kind of kinds) parts.push(await backend.crop(j.id, kind, kind === "src" ? it.p.src || it.p.name : it.p.name, it.rect, it.side));
      const sheet = reviewSheet(parts, it.units.map((u) => u.bbox));
      const png = await host.encodePNG(sheet);
      if (pictures.length && bytes + png.length > REVIEW.answer_bytes) { skip(); continue; }
      bytes += png.length;
      const at = parts[0].rect, scale = scaleOf(parts[0]);
      const v = { page: it.p.name, panels, crop: ints(at), scale, width: sheet.width, height: sheet.height, bytes: png.length };
      let caption;
      if (it.whole) {
        v.lines = it.units.map((u) => u.id);
        caption = `Page ${it.p.name}, the whole page: ${panels.join(" | ").toUpperCase()} side by side (scale ${scale}); `
          + `magenta corners = where the original lettering of line${v.lines.length === 1 ? "" : "s"} ${v.lines.join(", ") || "-"} was.`;
      } else {
        const u = it.units[0], n = lineNumbers(u);
        Object.assign(v, { line: u.id }, n);
        caption = `Page ${it.p.name} line ${u.id}: ${panels.join(" | ").toUpperCase()} side by side, the same part of the page `
          + `(top-left at ${at[0]}, ${at[1]} page px; scale ${scale}); magenta corners = where the original lettering was. `
          + `Original ${n.original_px ?? "?"} px, now ${n.size_px ?? "?"} px${n.size_ratio ? ` (${n.size_ratio} ×)` : ""}; `
          + `faults: ${n.faults.join(", ") || "none"}; lettered by ${n.by ?? "nobody yet"}.`;
      }
      content.push({ type: "image", data: toBase64(png), mimeType: "image/png" }, { type: "text", text: caption });
      pictures.push(v);
    }
    return { content, pictures, left_out: leftOut };
  }
  /** A result with pictures: the summary, then image + caption per picture, then the data as text. */
  function withPictures(summary, data, content) {
    const r = result(summary, data);
    r.content.splice(1, 0, ...content);
    return r;
  }

  // ---------------------------------------------------------------- hand_in_translations, letter_lines
  function letteringArg(v, at) {
    if (v === "app") return "app";
    if (v && typeof v === "object" && !Array.isArray(v)) {
      const keys = Object.keys(v);
      if (keys.length === 1 && keys[0] === "spec" && v.spec && typeof v.spec === "object" && !Array.isArray(v.spec)) return v;
      if (keys.length === 1 && keys[0] === "svg" && typeof v.svg === "string") return v;
    }
    throw new ToolError("bad_arguments", `${at}: lettering is {"spec": {…}}, {"svg": "<svg …>"} or "app" (get_lettering_guide)`);
  }
  const lookWord = (L) => (L === "app" ? "this app's letterer (your choice)" : L.spec ? "its own lettering (spec)" : "its own lettering (SVG)");

  /** The one write of both tools: the body checked and sent; the pages read again (local) for what the lettering did. */
  async function sendLetter(a, toolWord) {
    await canLetter(toolWord === "letter" ? "a lettering" : "translations");
    const j = await project(a.project_id);
    if (atWork(j)) throw new ToolError("busy", `project ${j.id} is being worked on right now (${j.state}); try again when it is done, or stop it first`);
    const n = a.pages.reduce((s, p) => s + p.lines.length, 0);
    if (n > LETTER_LIMITS.lines) throw new ToolError("bad_arguments", `${n} lines in one call; at most ${LETTER_LIMITS.lines}: send the rest in another call`);
    const size = bytesOf(a.pages);
    if (size > LETTER_LIMITS.call_bytes)
      throw new ToolError("bad_arguments", `the pages are ${size} bytes as JSON, more than the ${LETTER_LIMITS.call_bytes} of one call: send fewer lines at a time`);
    const body = [], asked = [], pagesSeen = new Set();
    for (const pg of a.pages) {
      const p = findPage(j, pg.page);
      if (pagesSeen.has(p.name)) throw new ToolError("bad_arguments", `page ${p.name} is given twice: put all its lines in one entry`);
      pagesSeen.add(p.name);
      const lines = [], ids = new Set();
      for (const L of pg.lines) {
        const at = `page ${p.name} line ${L.line}`;
        if (ids.has(L.line)) throw new ToolError("bad_arguments", `${at} is given twice`);
        ids.add(L.line);
        const u = unitOf(j, p, L.line), o = { id: u.id };
        if ("text" in L) o.tr = L.text;
        if ("was" in L) o.was = L.was;
        if ("lettering" in L) o.lettering = letteringArg(L.lettering, at);
        lines.push(o);
        asked.push({ page: p.name, u, o });
      }
      body.push({ page: p.name, lines });
    }
    const r = (await backend.letter(j.id, { pages: body })) || {};
    const skippedRaw = Array.isArray(r.skipped) ? r.skipped : [];
    const skipped = skippedRaw.map((s) => ({ page: s.page, line: s.line, why: s.why === "page_hidden" ? "hidden" : s.why }));
    const left = new Set(skippedRaw.map((s) => `${s.page}\u0000${s.line}`));
    const steps = new Map((Array.isArray(r.pages) ? r.pages : []).map((p) => [p.page, p]));
    const lettering = r.lettering || (steps.size ? (host.route === "local" ? "done" : "queued") : "none");
    let after = null;   // the project read again: only where the lettering is done by now (the local app)
    if (host.route === "local" && lettering === "done") { try { after = await project(j.id); } catch (e) { after = null; } }
    const afterPage = (name) => (after ? (after.pages || []).find((x) => x.name === name) : null);
    const changed = [];
    let nChanged = 0;
    for (const { page, u, o } of asked) {
      if (left.has(`${page}\u0000${u.id}`)) continue;
      const at = `page ${page} line ${u.id}`, says = [];
      if ("tr" in o && o.tr !== (u.tr ?? "")) says.push(`translation ${q(u.tr)} → ${q(o.tr)}`);
      if ("lettering" in o) says.push(`lettered by ${lookWord(o.lettering)}`);
      if (!says.length) continue;
      nChanged++;
      if (changed.length < LETTER_LIMITS.changed) changed.push(`${at}: ${says.join("; ")}`);
    }
    if (nChanged > LETTER_LIMITS.changed) changed.push(`… and ${nChanged - LETTER_LIMITS.changed} more`);
    const pages = body.map(({ page, lines }) => {
      const s = steps.get(page), pa = afterPage(page);
      const v = { page, lines: s ? s.lines : 0, step: s ? s.step ?? null : null };
      if (pa) { v.lettered = !!pa.done; v.waiting_lines = waitingLines(pa); }
      if (toolWord === "letter" && pa) {
        v.lines_now = lines.filter((o) => !left.has(`${page}\u0000${o.id}`)).map((o) => {
          const ua = pa.units.find((x) => x.id === o.id) || {};
          const size = ua.fit?.size ?? null, orig = ua.fit?.src_px ?? ua.facts?.src_px ?? null;
          const lv = { line: o.id, lettered: ua.lettering === "agent" ? "agent" : ua.lettering === "app_by_agent" ? "app_by_agent" : "app",
            area: ints(ua.area), letter_height_px: size, original_px: orig,
            size_ratio: size && orig ? Math.round((size / orig) * 100) / 100 : null, faults: faultsOf(ua) };
          if (ua.fit?.font) lv.font_used = ua.fit.font;   // a covering face drew it instead of the one asked for
          return lv;
        });
      }
      return v;
    });
    const clamps = (Array.isArray(r.clamped) ? r.clamped : []).map((c) => ({ page: c.page, line: c.line, said: c.notes ?? c.said ?? [] }));
    const data = { project_id: j.id, pages, lines: Number.isInteger(r.lines) ? r.lines : pages.reduce((s, p) => s + p.lines, 0),
      skipped, changed, lettering };
    if (clamps.length) data.clamps = clamps;
    if (after) {
      const all = shown(after).flatMap((p) => p.units).filter((u) => !u.keep && !blank(u.src));
      data.filled = { lines: all.filter((u) => !blank(u.tr)).length, of: all.length };
    }
    const parts = [`Project ${j.id}: ${data.lines} line(s) on ${pages.filter((p) => p.lines).length} page(s) ${toolWord === "letter" ? "lettered" : "handed in"}`];
    if (skipped.length) parts.push(`${skipped.length} skipped (see skipped)`);
    if (clamps.length) parts.push(`${clamps.length} lettering value(s) held to their limits (see clamps)`);
    const tail = lettering === "queued" ? ` The pages are lettered as a task: follow it with wait_for_project${toolWord === "letter" ? ", then look with get_line_review" : ""}.`
      : lettering === "done" ? " Lettered." : "";
    // the review step: the original beside the result, written into the same answer (letter_lines, the local app; the
    // write is done whatever happens here, so a picture that cannot be made is only said)
    let pics = null;
    if (toolWord === "letter" && after) {
      const mode = a.review || "lines", blocked = reviewBlocked();
      if (mode === "none") data.review = { pictures: 0, why: "none asked" };
      else if (blocked) data.review = { pictures: 0, why: blocked === "pictures_off" ? "pictures_off (the numbers in lines_now say it)" : "not_available here" };
      else {
        const items = [];
        for (const pg of pages) {
          const pa = afterPage(pg.page);
          if (!pa || !pa.done || !pg.lines_now?.length) continue;
          const us = pg.lines_now.map((l) => pa.units.find((x) => x.id === l.line)).filter(Boolean);
          if (mode === "page") items.push(reviewItem(pa, us, true));
          else for (const u of us) items.push(reviewItem(pa, [u], false));
        }
        try {
          pics = await reviewPictures(j, items.filter(Boolean), ["src", "out"]);
          data.review = { pictures: pics.pictures.length, shown: pics.pictures };
          if (pics.left_out.length) data.review.left_out = pics.left_out;
        } catch (e) {
          pics = null;
          data.review = { pictures: 0, why: `the pictures could not be made (${e.message}); get_line_review can try again` };
        }
      }
    }
    const said = `${parts.join("; ")}.${tail}`;
    if (pics && pics.content.length) {
      const more = pics.left_out.length ? ` ${pics.left_out.length} line(s) not shown (at most ${REVIEW.pictures} pictures): get_line_review shows them.` : "";
      return withPictures(`${said} Review pictures below: ORIGINAL | NOW per line; correct what is off with one more letter_lines for those lines only.${more}`, data, pics.content);
    }
    return result(said, data);
  }

  // ---------------------------------------------------------------- get_lettering_facts
  function originalOf(u) {
    const f = u.facts || (u.fit && "src_px" in u.fit ? u.fit : null);
    if (!f) return null;
    return { letter_px: f.src_px ?? null, fill: f.src_fill ?? null, outline: f.src_outline ?? null, outline_px: f.src_outline_px ?? null,
      angle_deg: f.src_angle ?? null, writing: f.src_dir === "v" ? "vertical" : f.src_dir === "h" ? "horizontal" : null,
      stacked: f.src_stacked ?? null };
  }
  /** The panel frame holding the line's middle (else the one it overlaps most), or null. */
  function panelOf(p, bbox) {
    const b = ints(bbox);
    if (!b || !Array.isArray(p.panels) || !p.panels.length) return null;
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    let best = null, most = 0;
    for (const f of p.panels) {
      if (!Array.isArray(f) || f.length !== 4) continue;
      if (cx >= f[0] && cx <= f[2] && cy >= f[1] && cy <= f[3]) return ints(f);
      const o = Math.max(0, Math.min(b[2], f[2]) - Math.max(b[0], f[0])) * Math.max(0, Math.min(b[3], f[3]) - Math.max(b[1], f[1]));
      if (o > most) { most = o; best = f; }
    }
    return best ? ints(best) : null;
  }
  /** Estimated widths of a horizontal line of this text in 1, 2 and 3 lines, in letter heights (the width ÷ the
   *  height of a full letter of the text's script, the letter_height_px a spec gives), from the font's measures in
   *  lettering.json; null without measures for that font. */
  function widthsOf(text, fontKey) {
    const f = LET().fonts?.[fontKey], adv = f?.advance, lps = f?.letter_per_size;
    if (!adv || !lps || blank(text)) return null;
    const h = lps[scriptOf(String(text))] || lps.latin;
    if (!(h > 0)) return null;
    let w = 0;
    for (const ch of String(text)) {
      const cls = charClass(ch);
      w += adv[cls] ?? ADVANCE_GUESS[cls];
    }
    const r = (x) => Math.round((x / h) * 100) / 100;
    return { font: fontKey, one_line: r(w), two_lines: r(w / 2), three_lines: r(w / 3) };
  }

  const T = {
    async get_project_text(a) {
      const j = await project(a.project_id);
      let sel = shown(j).map((p, i) => ({ p, position: i + 1 }));
      if (a.pages) {
        const want = new Set(a.pages.map((x) => pageOf(j, x).name));
        sel = sel.filter((s) => want.has(s.p.name));
      }
      const only = a.only || "all";
      if (only === "agent_pages") sel = sel.filter((s) => whoOf(s.p) === "agent");
      const views = [], totals = { pages: 0, lines: 0, translated: 0, untranslated: 0, agent_lettered: 0, waiting_for_lettering: 0 };
      for (const { p, position } of sel) {
        const units = p.units.filter((u) => !unread(u));
        totals.pages++;
        totals.lines += units.length;
        for (const u of units) {
          if (!u.keep && !blank(u.tr)) totals.translated++;
          if (needsText(u)) totals.untranslated++;
          if (ownLettered(u)) totals.agent_lettered++;
          else if (whoOf(p) === "agent" && !u.keep && !blank(u.tr)) totals.waiting_for_lettering++;
        }
        const lines = (only === "untranslated" ? p.units.filter(needsText) : p.units).map(lineText);
        if (only === "untranslated" && !lines.length) continue;
        views.push({ page: p.name, position, who: whoOf(p), lettered: !!p.done, waiting_lines: waitingLines(p), lines });
      }
      let start = 0;
      if (a.cursor != null) {
        if (!/^[1-9][0-9]{0,5}$/.test(a.cursor)) throw new ToolError("bad_arguments", "cursor: the next_cursor an earlier answer gave");
        const c = Number(a.cursor);
        start = views.findIndex((v) => v.position >= c);
        if (start < 0) start = views.length;
      }
      const maxLines = a.max_lines || LETTER_LIMITS.default_lines;
      const data = { project_id: j.id, from: j.options?.src, to: j.options?.dst, title: j.title || "", state: j.state,
        style_note: styleNote(j), names: namesOf(j), totals, pages: [], next_cursor: null };
      let used = bytesOf(data), nLines = 0, i = start;
      for (; i < views.length; i++) {
        const v = views[i], b = bytesOf(v) + 1;
        // whole pages only; the first page always comes (one page can pass the limits alone)
        if (data.pages.length && (nLines + v.lines.length > maxLines || used + b > LETTER_LIMITS.answer_bytes)) break;
        data.pages.push(v); nLines += v.lines.length; used += b;
      }
      data.next_cursor = i < views.length ? String(views[i].position) : null;
      if (j.awaiting) data.awaiting = j.awaiting;
      const span = data.pages.length ? `pages ${data.pages[0].page} … ${data.pages[data.pages.length - 1].page}` : "no pages";
      return result(`Project ${j.id} (${data.from} → ${data.to}): ${span}, ${nLines} line(s); ${totals.untranslated} of ${totals.lines} line(s) `
        + `still need a translation${data.next_cursor ? `; more: call again with cursor "${data.next_cursor}"` : ""}.`, data);
    },

    hand_in_translations: (a) => sendLetter(a, "hand_in"),
    letter_lines: (a) => sendLetter(a, "letter"),

    async get_line_review(a) {
      const blocked = reviewBlocked();
      if (blocked === "pictures_off") throw new ToolError("pictures_off", "the user has not allowed this agent to see the pictures; the numbers are in get_lettering_facts");
      if (blocked) throw new ToolError("not_available", "this Willtoon cannot make review pictures yet (update the app)");
      const j = await project(a.project_id), p = pageOf(j, a.page);
      if (!p.done) throw new ToolError("not_found", `page ${p.name} is not lettered yet: there is nothing to look at (letter it, or wait_for_project)`);
      let units, picked;
      if (a.lines) {
        units = [...new Set(a.lines)].map((id) => unitOf(j, p, id));
        picked = "the lines asked for";
      } else {
        units = p.units.filter(ownLettered);
        picked = "the lines you lettered";
        if (!units.length) { units = p.units.filter((u) => letteringOf(u)); picked = "every lettered line (none is yours)"; }
      }
      const boxed = units.filter((u) => ints(u.bbox) || ints(u.area));
      const items = a.whole_page ? [reviewItem(p, boxed, true)] : boxed.map((u) => reviewItem(p, [u], false)).filter(Boolean);
      if (!items.length) {
        throw new ToolError("not_found", `page ${p.name}: no lettered line to look at${a.lines ? " among the lines asked for" : ""}`);
      }
      const kinds = ["src", "out", ...(a.with_erased ? ["clean"] : [])];
      const pics = await reviewPictures(j, items, kinds);
      const noPlace = units.filter((u) => !boxed.includes(u)).map((u) => u.id);
      const data = { project_id: j.id, page: p.name, panels: kinds.map((k) => PANEL_WORD[k]), pictures: pics.pictures };
      if (pics.left_out.length) data.left_out = pics.left_out.map((x) => x.line);
      if (noPlace.length) data.no_place = noPlace;
      const more = pics.left_out.length ? ` ${pics.left_out.length} more line(s) not shown (at most ${REVIEW.pictures} pictures, ${REVIEW.answer_bytes / 1048576} MB): name them in lines.` : "";
      const none = noPlace.length ? ` Line(s) ${noPlace.join(", ")} have no place on the page to show.` : "";
      return withPictures(`Project ${j.id} page ${p.name}: ${pics.pictures.length} review picture(s) of ${picked}, `
        + `${data.panels.join(" | ").toUpperCase()} side by side.${more}${none}`, data, pics.content);
    },

    async get_lettering_guide(a) {
      const i = await info(), L = LET(), all = L.fonts && typeof L.fonts === "object" ? L.fonts : {};
      const data = { guide: L.guide || "", spec_fields: L.spec_fields || {},
        faces: (host.route === "local" ? L.faces : L.faces_hosted?.length ? L.faces_hosted : L.faces) || [],
        fonts: {}, svg: { available: !!i.features?.letter_svg, rules: L.svg?.rules || "" } };
      if (a.project_id) {
        const j = await project(a.project_id), dst = j.options?.dst, t = i.langs?.[dst]?.target || {};
        Object.assign(data, { project_id: j.id, target: dst, directions: t.directions || ["horizontal"], project_font: j.options?.font || t.default_font || "",
          style_note: styleNote(j) });
        // the fonts this Willtoon letters the project's language in (the app's own list: installed here, or bundled with
        // the hosted service), with their measures; else the data's fonts for that language
        const here = t.fonts && typeof t.fonts === "object" ? Object.keys(t.fonts) : null;
        const keys = here?.length ? here : Object.keys(all).filter((k) => (all[k]?.langs || []).includes(dst) && !(host.route !== "local" && all[k]?.machine));
        for (const k of keys) data.fonts[k] = all[k] ? { ...all[k] } : { label: t.fonts?.[k] || k };
        for (const e of Object.values(data.fonts)) { delete e.langs; delete e.machine; delete e.missing; }
      } else {
        // no project: the fonts' names and languages only (give project_id for the fonts of one language with their measures)
        for (const [k, e] of Object.entries(all)) if (!(host.route !== "local" && e?.machine)) data.fonts[k] = { label: e?.label || k, langs: e?.langs || [] };
      }
      return result(`How to letter lines yourself: the spec's fields, ${data.faces.length} face(s), ${Object.keys(data.fonts).length} font(s)`
        + `${a.project_id ? ` for ${data.target}` : " (give project_id for one language's fonts with their measures)"}, SVG ${data.svg.available ? "allowed" : "not available here"}.`, data);
    },

    async get_lettering_facts(a) {
      const j = await project(a.project_id), p = pageOf(j, a.page);
      if (a.lines) for (const id of a.lines) unitOf(j, p, id);
      const want = a.lines ? new Set(a.lines) : null;
      // the font this app letters the project in: its own choice, else the language's default (what the widths are for)
      const font = j.options?.font || (await info()).langs?.[j.options?.dst]?.target?.default_font || "";
      const lines = p.units.filter((u) => (want ? want.has(u.id) : !unread(u))).map((u) => {
        const v = { line: u.id, kind: kindOf(u), translation: u.tr ?? "", bbox: ints(u.bbox), balloon: u.balloon ?? null,
          panel: panelOf(p, u.bbox), original: originalOf(u),
          now: { by: letteringOf(u), area: ints(u.area), size_px: u.fit?.size ?? null, faults: faultsOf(u) } };
        if (u.look) v.now.look = u.look;
        const w = widthsOf(u.tr, u.font || font);
        if (w) v.widths = w;
        return v;
      });
      const data = { project_id: j.id, page: p.name, size: { w: p.w ?? null, h: p.h ?? null }, lettered: !!p.done,
        pictures_allowed: !!host.picturesAllowed, style_note: styleNote(j), names: namesOf(j), lines };
      const noFacts = lines.filter((l) => !l.original).length;
      return result(`Project ${j.id} page ${p.name}: the original lettering of ${lines.length} line(s)`
        + `${noFacts ? ` (${noFacts} without measures: the page is not cleared yet, or the line has no letters of its own)` : ""}.`, data);
    },

    async add_text_box(a) {
      if (typeof backend.addBox !== "function" || (await info()).features?.addbox === false)
        throw new ToolError("not_available", "this Willtoon cannot add a text box through an agent yet");
      const j = await project(a.project_id), p = pageOf(j, a.page);
      if (atWork(j)) throw new ToolError("busy", `project ${j.id} is being worked on right now (${j.state}); try again when it is done, or stop it first`);
      const b = { box: a.box };
      if (a.source != null) b.src = a.source;
      if (a.translation != null) b.tr = a.translation;
      if (a.kind) b.kind = a.kind;
      if (a.dry_run) b.dry = true;
      const r = (await backend.addBox(j.id, p.name, b)) || {};
      if (a.dry_run) {
        return result(`Project ${j.id} page ${p.name}: the box would say ${q(r.src ?? "")} → ${q(r.tr ?? "")} (nothing written).`,
          { project_id: j.id, page: p.name, dry_run: true, source: r.src ?? "", translation: r.tr ?? "", changed: [] });
      }
      const queued = !!r.queued || host.route !== "local";
      let line = Number.isInteger(r.unit) ? r.unit : null, u = null;
      if (host.route === "local") { try { u = (await project(j.id)).pages.find((x) => x.name === p.name)?.units.find((x) => x.id === line) || null; } catch (e) { u = null; } }
      // existing: an earlier call with this very box made the line (its answer was lost, e.g. a retry after busy or
      // server_unreachable): nothing was added again
      const again = !!r.existing;
      const data = { project_id: j.id, page: p.name, line, source: u?.src ?? a.source ?? "", translation: u?.tr ?? a.translation ?? "",
        lettering: queued ? "queued" : "done", ...(again ? { existing: true } : {}),
        changed: again ? [] : [`page ${p.name}: a text box added${line != null ? ` (line ${line})` : ""}`] };
      if (again)
        return result(`Project ${j.id} page ${p.name}: this box was added already (line ${line}, by an earlier call); nothing added again.`
          + (queued ? " It is still read, translated or lettered: follow it with wait_for_project." : ""), data);
      return result(`Project ${j.id} page ${p.name}: a text box added${line != null ? ` as line ${line}` : ""}.`
        + (queued ? " It is read, translated and lettered as a task: follow it with wait_for_project." : " Lettered; letter_lines can give it a lettering of its own."), data);
    },
  };
  return T;
}

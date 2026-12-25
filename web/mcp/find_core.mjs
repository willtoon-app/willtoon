// SPDX-License-Identifier: AGPL-3.0-only
// Find and replace over a project, and the names list's sums: the one search engine of Willtoon.
//
// Plain JavaScript without imports, without a DOM: the same file runs in the page (web/mcp/ holds a copy), in the page's
// search worker, behind the tools of the open browser tab and in Node (the local bridge). The search exists in JavaScript
// only, on purpose: a server never gets a pattern, it gets the finished new text of each line (and checks `was`).
//
// job = the project detail the caller already holds (GET /api/projects/{id}, or the opened detail.enc):
//   {options: {src, dst}, glossary: {source: reading}, names: {set, off, later}, pages: [{name, units: [{id, src, tr, keep,
//   pending}]}]}. Nothing here changes it.
// q = {query, in: "translation" | "source", match_case, whole_word, regex, source_contains?, pages?: [name], limit?}.
// A line's text is searched as stored; the query is taken exactly (spaces count) after normalize("NFC"). Offsets are
// UTF-16 units of the searched text. Wide and narrow letters, and the kana kinds, are different letters.
//
// A pattern (regex: true) can run for a very long time on some texts: a host runs findInProject / replacePlan with a
// pattern off its main thread, with a time limit (the page and the tab: a module worker; the bridge: a worker thread).

export const LIMITS = Object.freeze({ query: 200, replacement: 500, hits: 2000, line: 2000, names: 200, name: 40 });
const PREVIEW = 200;   // lines shown before / after in a plan's preview

/** A refused search: code = bad_pattern (the pattern does not compile; message = the engine's own) | bad_query (a
 *  wrong argument) | slow_pattern (the engine gave the pattern up on a text) | bad_name (a name that is not 1 – 40 characters on one line, without control characters:
 *  badName); message = a plain sentence. */
export class FindError extends Error {
  constructor(code, message) { super(message); this.name = "FindError"; this.code = code; }
}
const fail = (code, message) => { throw new FindError(code, message); };
const chars = (s) => { let n = 0; for (const c of s) n++; return n; };   // code points, as the server counts a text
const text = (v) => (typeof v === "string" ? v : "");
const lower = (s) => s.toLowerCase();

// ---------------------------------------------------------------- the query
const SYNTAX = /[\\^$.*+?()[\]{}|/]/g;   // what the "u" flag lets a pattern escape
const literal = (s) => s.replace(SYNTAX, "\\$&");

/** The query as a RegExp (flags g, u and, without match_case, i). Plain mode escapes it; pattern mode compiles it as
 *  written. Throws FindError: bad_query (no text, over 200 characters), bad_pattern (with the engine's message). */
export function compile(q) {
  const o = q && typeof q === "object" ? q : {};
  if (typeof o.query !== "string") fail("bad_query", "query: a text is needed");
  const query = o.query.normalize("NFC");
  if (!query) fail("bad_query", "query: at least one character");
  if (chars(query) > LIMITS.query) fail("bad_query", `query: at most ${LIMITS.query} characters`);
  const flags = "gu" + (o.match_case ? "" : "i");
  if (!o.regex) return new RegExp(literal(query), flags);
  try { return new RegExp(query, flags); }
  catch (e) { return fail("bad_pattern", String(e && e.message ? e.message : e)); }
}

// ---------------------------------------------------------------- whole word
// A side of a hit passes when the hit has no neighbour there, or the neighbour is no letter, digit or "_", or the hit's
// own edge is none (nothing to bound), or the hit's edge is Han, hiragana or katakana and the neighbour is of another
// script class. So a text written with spaces behaves as in an editor, a kanji name followed by kana is a word, and a
// kanji run inside a longer kanji run is not. Korean is strict: a name with a particle attached is not a whole word.
const RE_WORD = /[\p{L}\p{N}_]/u, RE_LETTER = /\p{L}/u, RE_HAN = /\p{Script=Han}/u, RE_HIRA = /\p{Script=Hiragana}/u;
const RE_KATA = /[\p{Script=Katakana}ーｰ]/u, RE_HANGUL = /\p{Script=Hangul}/u, RE_LATIN = /\p{Script=Latin}/u, RE_DIGIT = /\p{N}/u;
function scriptOf(ch) {
  if (RE_KATA.test(ch)) return "kata";   // (with the long-vowel mark, which Unicode files under no script)
  if (RE_HAN.test(ch)) return "han";
  if (RE_HIRA.test(ch)) return "hira";
  if (RE_HANGUL.test(ch)) return "hangul";
  if (RE_LATIN.test(ch)) return "latin";
  if (RE_DIGIT.test(ch)) return "digit";
  return "other";
}
const hi = (c) => c >= 0xd800 && c <= 0xdbff, lo = (c) => c >= 0xdc00 && c <= 0xdfff;
/** The character (a whole code point) that ends right before index i, "" at the start. */
function charBefore(s, i) {
  if (i <= 0) return "";
  return i >= 2 && lo(s.charCodeAt(i - 1)) && hi(s.charCodeAt(i - 2)) ? s.slice(i - 2, i) : s[i - 1];
}
/** The character that starts at index i, "" at the end. */
function charAt(s, i) {
  if (i >= s.length) return "";
  return i + 1 < s.length && hi(s.charCodeAt(i)) && lo(s.charCodeAt(i + 1)) ? s.slice(i, i + 2) : s[i];
}
function sideOk(edge, neighbour) {
  if (!neighbour || !RE_WORD.test(neighbour) || !RE_WORD.test(edge)) return true;
  const e = scriptOf(edge);
  return (e === "han" || e === "hira" || e === "kata") && scriptOf(neighbour) !== e;
}
const wholeWord = (s, start, end) => sideOk(charAt(s, start), charBefore(s, start)) && sideOk(charBefore(s, end), charAt(s, end));

// ---------------------------------------------------------------- one text, one page after the other
/** The RegExp that scan runs for a query. An engine may give a pattern up on some text: WebKit's then answers "no match",
 *  as if there were none. So a pattern gets a last alternative that always matches at the text's end, with an empty group
 *  of its own as the last one: no match at all then means "given up". */
function searcher(o) {
  const re = compile(o);   // (the pattern alone first: what does not compile alone is refused)
  return o.regex ? new RegExp(`(?:${re.source})|$()`, re.flags) : re;
}
/** One step of scan: the next hit or null; slow_pattern when the engine gave up (no match at all, or its own error). */
function step(re, s, pattern) {
  if (!pattern) return re.exec(s);
  let m = null;
  try { m = re.exec(s); } catch (e) { /* given up with an error (Firefox: too much recursion) */ }
  if (!m) fail("slow_pattern", "the pattern takes too long");
  return m.pop() === undefined ? m : null;   // (the added group: only at the end, and never among the hit's own)
}
/** Every hit of re (searcher) in s, left to right, to each(m); empty matches are skipped (the index moves on one
 *  character). -> true when the pattern matched the empty string somewhere. */
function scan(re, s, whole, pattern, each) {
  let empty = false;
  re.lastIndex = 0;
  for (let m; (m = step(re, s, pattern)) !== null;) {
    if (m[0] === "") {
      empty = true;
      if (m.index >= s.length) break;
      re.lastIndex = m.index + charAt(s, m.index).length;
      continue;
    }
    if (!whole || wholeWord(s, m.index, m.index + m[0].length)) each(m);
  }
  return empty;
}
/** "ok", "kept" (kept as drawn: never lettered) or "waiting" (the translator model still owes the line). */
export const lineState = (u) => (u && u.keep ? "kept" : u && (u.pending || u.sent) ? "waiting" : "ok");
const bare = (s) => s.replace(/\s+/g, "");
function checkIn(o, onlyTranslation) {
  if (o.in != null && o.in !== "translation" && o.in !== "source") fail("bad_query", 'in: "translation" or "source"');
  if (onlyTranslation && o.in === "source") fail("bad_query", "replace changes the translation only");
  return o.in === "source";
}
/** fn(page, unit) for every line the query looks at: the pages named (all without `pages`), in the project's order, the
 *  lines in list order, only those whose source holds source_contains (any case; spaces do not count). */
function eachLine(job, o, fn) {
  if (o.pages != null && !Array.isArray(o.pages)) fail("bad_query", "pages: a list of page names");
  const want = o.pages ? new Set(o.pages.map(String)) : null;
  if (o.source_contains != null && typeof o.source_contains !== "string") fail("bad_query", "source_contains: a text");
  const need = o.source_contains ? lower(bare(o.source_contains.normalize("NFC"))) : "";
  if (need && chars(need) > LIMITS.query) fail("bad_query", `source_contains: at most ${LIMITS.query} characters`);
  for (const p of (job && Array.isArray(job.pages) ? job.pages : [])) {
    if (!p || (want && !want.has(String(p.name)))) continue;
    for (const u of Array.isArray(p.units) ? p.units : []) {
      if (!u || (need && !lower(bare(text(u.src))).includes(need))) continue;
      fn(p, u);
    }
  }
}

/** Find the query in every line of the project. -> {hits: [{page, line, start, end, match, state}], total, pages,
 *  truncated}: hits in the project's order (pages, lines, left to right), at most q.limit of them (default and most
 *  2000); total = all hits, pages = how many pages hold one; empty_pattern: true when the pattern matched nothing but
 *  the empty string. state: lineState of the hit's line. */
export function findInProject(job, q) {
  const o = q && typeof q === "object" ? q : {}, re = searcher(o), inSource = checkIn(o, false), whole = !!o.whole_word;
  const limit = Number.isInteger(o.limit) && o.limit >= 1 ? Math.min(o.limit, LIMITS.hits) : LIMITS.hits;
  const hits = [];
  let total = 0, pages = 0, empty = false, last = null;
  eachLine(job, o, (p, u) => {
    const s = text(inSource ? u.src : u.tr);
    if (!s) return;
    const state = lineState(u);
    const e = scan(re, s, whole, !!o.regex, (m) => {
      total++;
      if (last !== p) { last = p; pages++; }
      if (hits.length < limit) hits.push({ page: p.name, line: u.id, start: m.index, end: m.index + m[0].length, match: m[0], state });
    });
    empty = empty || e;
  });
  const out = { hits, total, pages, truncated: total > hits.length };
  if (!total && empty) out.empty_pattern = true;
  return out;
}

// ---------------------------------------------------------------- replace
/** The replacement of one hit in pattern mode: $$ = "$", $& = the hit, $1 … $99 = a group, $<name> = a named group;
 *  anything else stays as written (a group the pattern does not have, a "$" before another character). */
function expand(rep, m) {
  let out = "";
  for (let i = 0; i < rep.length; i++) {
    const c = rep[i], d = rep[i + 1];
    if (c !== "$" || d === undefined) { out += c; continue; }
    if (d === "$") { out += "$"; i++; }
    else if (d === "&") { out += m[0]; i++; }
    else if (d === "<") {
      const j = rep.indexOf(">", i + 2);
      if (j < 0 || !m.groups) { out += c; continue; }
      out += m.groups[rep.slice(i + 2, j)] ?? ""; i = j;
    } else if (d >= "0" && d <= "9") {
      const d2 = rep[i + 2], two = d2 >= "0" && d2 <= "9" ? Number(d + d2) : 0;
      const n = two >= 1 && two < m.length ? two : Number(d);
      if (n >= 1 && n < m.length) { out += m[n] ?? ""; i += n === two ? 2 : 1; } else out += c;
    } else out += c;
  }
  return out;
}
/** `only` ([{page, line, start?}]; left out = every hit) as a test (page, line, start) -> chosen. */
function chooser(only) {
  if (only == null) return null;
  if (!Array.isArray(only)) fail("bad_query", "only: a list of {page, line, start?}");
  const by = new Map();
  for (const it of only) {
    if (!it || typeof it !== "object") fail("bad_query", "only: a list of {page, line, start?}");
    const k = `${it.page}\u0000${it.line}`;
    if (it.start == null) by.set(k, null);   // every hit of that line
    else if (by.get(k) !== null) { if (!by.has(k)) by.set(k, new Set()); by.get(k).add(it.start); }
  }
  return (page, line, start) => { const s = by.get(`${page}\u0000${line}`); return s === null || (s !== undefined && s.has(start)); };
}
const newPlan = () => ({ pages: [], hits: 0, lines: 0, skipped: [], preview: [], per: [] });
/** One line's new text into the plan, or among the skipped with why. The new text loses the spaces at its two ends (the
 *  project shows a line without them). */
function planLine(plan, p, u, was, next, hits) {
  const tr = next.trim(), state = lineState(u);
  const why = state === "kept" ? "kept" : state === "waiting" ? "waiting" : tr === was ? "unchanged"
    : !/[\p{L}\p{N}]/u.test(tr) ? "would_empty" : chars(tr) > LIMITS.line ? "too_long" : "";
  if (why) { plan.skipped.push({ page: p.name, line: u.id, why }); return; }
  let pg = plan.pages[plan.pages.length - 1];
  if (!pg || pg.page !== p.name) plan.pages.push(pg = { page: p.name, units: [] });
  pg.units.push({ id: u.id, tr, was });   // (only id, tr and was: the server refuses any other key)
  plan.hits += hits; plan.lines++; plan.per.push(hits);
  if (plan.preview.length < PREVIEW) plan.preview.push({ page: p.name, line: u.id, before: was, after: tr });
}

/** What a replace would change, without changing it: the body of the multi-page edit (docs/CONTRACT.md §5 POST …/edits).
 *  -> {pages: [{page, units: [{id, tr, was}]}], hits, lines, skipped: [{page, line, why}], preview: [{page, line, before,
 *  after}] (the first 200), per: [hits of each planned line, in the plan's order], total}. Translation only.
 *  replacement: literal in plain mode; $1, $<name>, $& and $$ work in pattern mode. only = [{page, line, start?}]:
 *  these hits only (left out = every hit); per line the chosen hits are replaced at once. was = the line's
 *  translation before (the server changes a line only while it still reads so).
 *  why: kept | waiting | would_empty (no letter or digit would be left) | too_long (over 2000 characters) | unchanged.
 *  hits / lines count what the plan changes; total = every hit of the query (as findInProject's total). */
export function replacePlan(job, q, replacement, only) {
  const o = q && typeof q === "object" ? q : {};
  checkIn(o, true);
  if (typeof replacement !== "string") fail("bad_query", "replacement: a text is needed");
  const rep = replacement.normalize("NFC");
  if (chars(rep) > LIMITS.replacement) fail("bad_query", `replacement: at most ${LIMITS.replacement} characters`);
  const re = searcher(o), chosen = chooser(only), whole = !!o.whole_word, pattern = !!o.regex, plan = newPlan();
  plan.total = 0;
  eachLine(job, o, (p, u) => {
    const was = text(u.tr);
    if (!was) return;
    let next = "", at = 0, n = 0;
    scan(re, was, whole, pattern, (m) => {
      plan.total++;
      if (chosen && !chosen(p.name, u.id, m.index)) return;
      next += was.slice(at, m.index) + (pattern ? expand(rep, m) : rep);
      at = m.index + m[0].length; n++;
    });
    if (n) planLine(plan, p, u, was, next + was.slice(at), n);
  });
  return plan;
}

// ---------------------------------------------------------------- names
const RE_ASCII = /^[\x00-\x7f]*$/, RE_AZ = /[a-z]/;
/** Does a source line print this name? As the server's own check (transapp/checks.py name_faults): a name in ASCII
 *  letters as a whole word in any case ("US" is not in "RUSSIA"), any other name contained, compared without spaces.
 *  -> a test (source text, the same without spaces) -> bool. */
function printer(name) {
  const n = text(name);
  if (!bare(n)) return () => false;
  if (RE_ASCII.test(n)) {
    const want = lower(n);
    return (src) => {
      const s = lower(src);
      for (let i = s.indexOf(want); i >= 0; i = s.indexOf(want, i + 1))
        if (!RE_AZ.test(s[i - 1] || "") && !RE_AZ.test(s[i + want.length] || "")) return true;
      return false;
    };
  }
  const b = bare(n);
  return (src, bsrc) => bsrc.includes(b);
}
export const sourcePrints = (source, name) => { const s = text(source); return printer(name)(s, bare(s)); };

// what a name's source spelling or reading may not hold, as the server refuses it (transapp/names.py _name):
// a control character (a tab, a line end, U+0085), a line or paragraph separator
// (U+2028, U+2029), half a character (a lone surrogate), or a format character — invisible, and able to change how the
// rest of the name is displayed (U+202E right-to-left override, U+200B zero width space, U+00AD soft hyphen, …)
const NOT_IN_NAME = /[\p{Cc}\p{Zl}\p{Zp}\p{Cs}\p{Cf}]/u;
/** A name as it is checked and sent: its NFC form, trimmed ("" for what is not text). The server counts the code points
 *  it gets, so the page and the agent tools send this form, the one badName checks. */
export const nameForm = (v) => (typeof v === "string" ? v.normalize("NFC").trim() : "");
/** Is v no name the names list can take? (its nameForm: empty, over 40 characters, or with a character of NOT_IN_NAME) */
export const badName = (v) => { const s = nameForm(v); return !s || chars(s) > LIMITS.name || NOT_IN_NAME.test(s); };
function checkName(v, what) {
  if (badName(v)) fail("bad_name", `${what}: a name is 1 to ${LIMITS.name} characters on one line, without control characters`);
  return nameForm(v);
}
const langOf = (code) => lower(text(code)).split(/[-_]/)[0];
// how a language is written, for the checks of a model's entry (a language not listed here is written in Latin letters)
const WRITTEN = { ja: "ja", ko: "ko", zh: "zh", ru: "cyrillic", uk: "cyrillic", bg: "cyrillic", sr: "cyrillic", th: "other", ar: "other",
  he: "other", hi: "other", el: "other" };
const written = (code) => WRITTEN[langOf(code)] || "latin";

/** The project's names as the list shows them: one row per glossary entry, in the glossary's order ->
 *  [{source, reading, by, lines, pages, differs, first, check}]. by = "user" | "agent" (names.set) | "model";
 *  lines / pages = how many lines print the name, on how many pages; first = the first of those pages (null: none);
 *  differs = how many of those lines are translated without the reading (kept lines and lines without a translation say
 *  nothing); check = codes: "differs" (at least one), and for the model's own entries: "reading" (a name in Han
 *  characters only, from Japanese or Chinese: it can be read in more than one way), "spelling" (between Korean or
 *  Russian and Latin letters, or from Latin letters into Korean, Japanese, Chinese or Russian: more than one spelling is
 *  right), "characters" (Korean into Chinese or Japanese: the characters are a guess). */
export function nameRows(job) {
  const gl = job && job.glossary && typeof job.glossary === "object" ? job.glossary : {};
  const set = job && job.names && job.names.set && typeof job.names.set === "object" ? job.names.set : {};
  const src = written(job?.options?.src), dst = written(job?.options?.dst);
  const lines = [];
  (job && Array.isArray(job.pages) ? job.pages : []).forEach((p, pi) => {
    for (const u of (p && Array.isArray(p.units) ? p.units : [])) {
      const s = text(u.src), tr = text(u.tr);
      if (s) lines.push({ pi, page: p.name, src: s, bsrc: bare(s), tr: lower(tr), says: !u.keep && !!tr.trim() });
    }
  });
  const rows = [];
  for (const [source, value] of Object.entries(gl)) {
    const reading = text(value), want = lower(reading), prints = printer(source);
    let n = 0, pages = 0, differs = 0, last = -1, first = null;
    for (const L of lines) {
      if (!prints(L.src, L.bsrc)) continue;
      n++;
      if (L.pi !== last) { last = L.pi; pages++; if (first === null) first = L.page; }
      if (L.says && want && !L.tr.includes(want)) differs++;
    }
    const who = set[source] && set[source].by, by = who === "user" || who === "agent" ? who : "model";
    const check = differs ? ["differs"] : [];
    if (by === "model") {
      if ((src === "ja" || src === "zh") && /^\p{Script=Han}+$/u.test(source)) check.push("reading");
      if (((src === "ko" || src === "cyrillic") && dst === "latin") || (src === "latin" && ["ko", "ja", "zh", "cyrillic"].includes(dst))) check.push("spelling");
      if (src === "ko" && (dst === "zh" || dst === "ja")) check.push("characters");
    }
    rows.push({ source, reading, by, lines: n, pages, differs, first, check });
  }
  return rows;
}

// Korean: the particle glued to a name follows the name's last sound. [after a final consonant, after a vowel]
const PARTICLES = [["이랑", "랑"], ["이나", "나"], ["으로", "로"], ["은", "는"], ["이", "가"], ["을", "를"], ["과", "와"], ["아", "야"]];
/** How a Korean word ends: 0 = on a vowel, 1 = on a final consonant, 2 = on ㄹ, -1 = not a Hangul syllable. */
function ending(word) {
  const c = word.charCodeAt(word.length - 1);
  if (!(c >= 0xac00 && c <= 0xd7a3)) return -1;
  const j = (c - 0xac00) % 28;
  return j === 0 ? 0 : j === 8 ? 2 : 1;
}
const particle = (pair, end) => (pair[0] === "으로" ? (end === 1 ? "으로" : "로") : end ? pair[0] : pair[1]);   // (로 also after ㄹ)
/** The particle right after a replaced name when the new name ends differently: [the form to write, how many units of
 *  `rest` it replaces], or null. Only a particle followed by a space, a mark or the line's end is switched. */
function particleSwitch(before, after, rest) {
  const a = ending(before), b = ending(after);
  if (a < 0 || b < 0) return null;
  for (const pair of PARTICLES) {
    const has = particle(pair, a), want = particle(pair, b);
    if (has === want || !rest.startsWith(has)) continue;
    const next = charAt(rest, has.length);
    if (!next || !RE_WORD.test(next)) return [want, has.length];
  }
  return null;
}
const allCaps = (s) => s === s.toUpperCase() && s !== s.toLowerCase();

/** What a change of a name's reading would change in the lines, as replacePlan: the lines whose SOURCE prints `source`
 *  and whose translation holds one of `from` (the old spellings, any case) get each such spelling replaced by `to`.
 *  -> {pages, hits, lines, skipped, preview, unmatched: [{page, line}]}.
 *  - A target written with spaces (not Japanese / Chinese): a spelling counts where no letter stands before it and none
 *    after it, or 's / ’s / s before a non-letter (kept). Korean: letters may follow (particles), and a particle glued to
 *    the name and followed by a space, a mark or the line's end follows the new name's last sound (은/는, 이/가, 을/를,
 *    과/와, 으로/로, 아/야, 이랑/랑, 이나/나).
 *  - A spelling that already stands inside the new reading there ("Ren" in a line that says "Renji") is left alone.
 *  - A spelling written all in capitals where it was not given so gets the new reading in capitals.
 *  - unmatched: the lines that print the name, are lettered, and hold neither a countable old spelling nor `to`: they
 *    write the name another way (not guessed here). */
export function namePlan(job, source, from, to) {
  const name = checkName(source, "source"), reading = checkName(to, "to");
  if (from != null && !Array.isArray(from)) fail("bad_query", "from: a list of spellings");
  const olds = [...new Set((from || []).map((f) => text(f).normalize("NFC").trim()).filter((f) => f && f !== reading))];
  for (const f of olds) if (badName(f)) fail("bad_name", `from: a name is 1 to ${LIMITS.name} characters on one line, without control characters`);
  olds.sort((a, b) => b.length - a.length);   // the longest spelling first where two start at the same place
  const re = olds.length ? new RegExp(olds.map(literal).join("|"), "giu") : null;
  const dst = langOf(job?.options?.dst), spaced = dst !== "ja" && dst !== "zh", korean = dst === "ko";
  const prints = printer(name), lowTo = lower(reading), plan = newPlan();
  plan.unmatched = [];
  const counts = (s, i, end, occ) => {
    // a part of the new reading that already stands inside it there (the same letters in another case are replaced)
    for (let k = occ.length < reading.length ? lowTo.indexOf(lower(occ)) : -1; k >= 0; k = lowTo.indexOf(lower(occ), k + 1))
      if (i - k >= 0 && lower(s.slice(i - k, i - k + reading.length)) === lowTo) return false;
    if (!spaced) return true;
    if (RE_LETTER.test(charBefore(s, i))) return false;
    const next = charAt(s, end);
    if (!next || !RE_LETTER.test(next)) return true;
    if (korean && (RE_HANGUL.test(charBefore(s, end)) || RE_HANGUL.test(next))) return true;
    return /^(?:['’]s|s)(?!\p{L})/u.test(s.slice(end));
  };
  for (const p of (job && Array.isArray(job.pages) ? job.pages : [])) {
    for (const u of (p && Array.isArray(p.units) ? p.units : [])) {
      const src = text(u && u.src), was = text(u && u.tr);
      if (!was.trim() || !prints(src, bare(src))) continue;
      let next = "", at = 0, n = 0;
      if (re) {
        re.lastIndex = 0;
        for (let m; (m = re.exec(was)) !== null;) {
          const occ = m[0], i = m.index;
          let end = i + occ.length;
          if (i < at || !counts(was, i, end, occ)) continue;
          const given = olds.find((f) => lower(f) === lower(occ));
          let put = given !== occ && allCaps(occ) ? reading.toUpperCase() : reading;
          if (korean) {
            const sw = particleSwitch(occ, put, was.slice(end));
            if (sw) { put += sw[0]; end += sw[1]; }
          }
          next += was.slice(at, i) + put;
          at = end; n++;
        }
      }
      if (n) planLine(plan, p, u, was, next + was.slice(at), n);
      else if (!u.keep && !lower(was).includes(lowTo)) plan.unmatched.push({ page: p.name, line: u.id });
    }
  }
  return plan;
}

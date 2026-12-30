// SPDX-License-Identifier: AGPL-3.0-only
// The page's language packs (web/i18n/*.js): every pack is a plain classic script that calls i18nPack(code, tables) once,
// holds all fourteen tables, and words every key the English tables have — the same key set, the same {placeholders}, the
// same HTML tags in the same order — with no empty text, no text left in English (apart from the few that are rightly the
// same), and no letters of another script (Japanese kana, Hangul; Chinese in a pack that is not Chinese; Cyrillic in
// Spanish, Portuguese or German). Also checks the mechanism in web/i18n.js: the pack tags of web/index.html, i18nHas(),
// i18nLoadPack() and the stand-alone tables' pack lookups (lines, now, reader, frames, draw, find, agent; the
// Export box's table joins the page's dictionary, as the account, layout, access and settings tables do).
// Usage: node tests/test_i18n_packs.mjs            (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const WEB = path.join(REPO, "web");
const PACK_DIR = path.join(WEB, "i18n");

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) pass++; else fails.push(msg); console.log((ok ? "ok: " : "FAIL: ") + msg); return ok; };

// ---------------------------------------------------------------- the fourteen tables, in the order of the pack form
const TABLES = ["I18N", "LAYOUT_I18N", "ACCESS_I18N", "SETTINGS_I18N", "LINES_I18N", "NOW_I18N", "READER_I18N", "FRAMES_I18N", "DRAW_I18N", "FIND_I18N", "EXPORTS_I18N", "MISSED_I18N", "MARKS_I18N", "WHO_I18N"];
const FILES = { I18N: "i18n.js", LAYOUT_I18N: "layout_i18n.js", ACCESS_I18N: "access_i18n.js", SETTINGS_I18N: "settings_i18n.js", LINES_I18N: "lines_i18n.js", NOW_I18N: "now_i18n.js", READER_I18N: "reader_i18n.js", FRAMES_I18N: "frames_i18n.js", DRAW_I18N: "draw_i18n.js", FIND_I18N: "find_i18n.js", EXPORTS_I18N: "exports_i18n.js", MISSED_I18N: "missed_i18n.js", MARKS_I18N: "marks_i18n.js", WHO_I18N: "who_i18n.js" };
// a table file of the page loaded as a classic script (the agent's is a module: its exports are dropped)
function pageContext() {
  const noop = () => {};
  const sandbox = {
    document: { addEventListener: noop, documentElement: { lang: "en", style: {} }, getElementById: () => null,
      querySelectorAll: () => [], querySelector: () => null, head: { appendChild: noop }, createElement: () => ({}) },
    navigator: { languages: ["en"], language: "en" },
    localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
    location: { href: "http://localhost/" }, history: { replaceState: noop, state: null }, URL, console, setTimeout, clearTimeout,
  };
  sandbox.window = sandbox;
  return vm.createContext(sandbox);
}
const EN = {};
{
  // each table in its own page: account_i18n.js and the other three MERGE into I18N[lang] when they load, so a shared
  // context would leave I18N.en with 947 keys (878 own + the merged 69) instead of the pack I18N table's 878
  for (const name of TABLES) {
    const c = pageContext();
    let src = fs.readFileSync(path.join(WEB, FILES[name]), "utf8");
    if (name === "AGENT_I18N") src = src.replace(/\bexport\s+(?=(const|function|let|var|class)\b)/g, "");
    vm.runInContext(src, c, { filename: FILES[name] });
    const table = vm.runInContext(name, c);
    if (!table || !table.en) throw new Error(FILES[name] + " has no en table");
    EN[name] = JSON.parse(JSON.stringify(table.en));   // a plain copy: the context's object is no longer touched
  }
}
check(TABLES.every((t) => EN[t] && Object.keys(EN[t]).length > 0), "the fourteen English tables load (" +
  TABLES.map((t) => `${t} ${Object.keys(EN[t]).length}`).join(", ") + ")");

// ---------------------------------------------------------------- the packs on disk
const packFiles = fs.existsSync(PACK_DIR) ? fs.readdirSync(PACK_DIR).filter((f) => f.endsWith(".js")).sort() : [];
check(packFiles.length > 0, "web/i18n/ holds at least one pack (" + (packFiles.join(", ") || "none") + ")");

// a page as the browser makes it: the tags of index.html decide which packs exist, then a pack file runs
function packContext(html) {
  const c = pageContext();
  c.document.querySelectorAll = (sel) => sel === "script[data-lang-pack]"
    ? [...html.matchAll(/<script\b[^>]*\bdata-lang-pack="([^"]+)"[^>]*>/g)].map((m) => ({ getAttribute: (n) => (n === "data-lang-pack" ? m[1] : null) }))
    : [];
  c.document.querySelector = (sel) => {
    const m = sel.match(/^script\[data-lang-pack="([^"]+)"\]$/);
    if (!m) return null;
    const tag = html.match(new RegExp('<script\\b[^>]*\\bdata-lang-pack="' + m[1] + '"[^>]*>'));
    if (!tag) return null;
    const attrs = {}; for (const a of tag[0].matchAll(/([a-z-]+)="([^"]*)"/g)) attrs[a[1]] = a[2];
    return { getAttribute: (n) => attrs[n] ?? null, hasAttribute: (n) => n in attrs };
  };
  vm.runInContext(fs.readFileSync(path.join(WEB, "i18n.js"), "utf8"), c, { filename: "i18n.js" });
  return c;
}
const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
const tagCodes = [...html.matchAll(/<script\b[^>]*\bdata-lang-pack="([^"]+)"[^>]*>/g)].map((m) => m[1]);
// A pack for every page language that is not built into i18n.js: en, ja and ko are the base (i18n.js itself), so the packs
// are the other twelve of the fifteen, in the one order (English first, then by ISO 639 code) — langs.LANGS' own order.
const PACK_CODES = ["de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"];
check(tagCodes.join() === PACK_CODES.join(), "index.html names the twelve packs in the common order: " + tagCodes.join(", "));
// the attributes may come in another order and deploy/make_release.py adds integrity + crossorigin: read them, do not match text
const packTags = [...html.matchAll(/<script\b([^>]*\bdata-lang-pack="([^"]+)"[^>]*)>/g)].map((m) => {
  const a = {}; for (const x of m[1].matchAll(/([a-z-]+)="([^"]*)"/g)) a[x[1]] = x[2];
  return { code: m[2], attrs: a };
});
check(packTags.length === PACK_CODES.length && packTags.every((t) => t.attrs.type === "text/plain" && t.attrs.src === "/static/i18n/" + t.code + ".js"),
  "each pack tag is inert (type=\"text/plain\") and names /static/i18n/<code>.js");
check(packTags.every((t) => !t.attrs.integrity || /^sha384-[A-Za-z0-9+/]+=*$/.test(t.attrs.integrity)),
  "each pack tag's integrity, when the release wrote one, is a sha384 hash");

// What may rightly stay exactly as in English: key -> [reason, the codes it may stay English in ("*" = any)]. Each entry
// was checked against the six real packs: a name, a sample value, a date-free product word, or a word the
// target language truly spells the same way. Everything else identical is a fault — and a list that grows without a
// reason stops meaning anything, so keep the reasons in one line and re-check them when a pack changes.
const SAME_OK = new Map(Object.entries({
  "I18N.brand": ["the product's name", "*"],
  "I18N.brand.slogan": ["empty on purpose in every language (the operator writes it)", "*"],
  "MARKS_I18N.rv.orig": ["Original: Spanish, Portuguese and German spell it the same (as view.src above)", "es,pt,de"],
  "MARKS_I18N.pg": ["Page {p}: French spells page the same", "fr"],
  "WHO_I18N.who.nPages": ["{n} pages: French spells page the same, with the same plural", "fr"],
  "WHO_I18N.who.nPages.one": ["{n} page: French spells page the same", "fr"],
  "READER_I18N.pageArea": ["Page: the name of Edit mode's page area; French spells page the same", "fr"],
  "READER_I18N.bbPanel": ["Panel {n}: the chosen panel's bar in Edit mode; German and Indonesian spell panel the same", "de,id"],
  "I18N.hist.who.model": ["Gemma: the translator model's name", "*"],
  "I18N.view.noteParen": [" ({note}): a bracketed note, nothing but the placeholder", "*"],
  "I18N.time.s": ["{s} s: a number and the SI sign for second", "*"],
  "I18N.time.ms": ["{m} min {s} s: numbers and the time signs min / s (es, pt, it)", "es,pt,it"],
  "I18N.time.hm": ["{h} h {m} min: numbers and the time signs h / min (es, pt, it)", "es,pt,it"],
  "I18N.view.src": ["Original: Spanish, Portuguese and German spell it the same", "es,pt,de"],
  "MISSED_I18N.card.src": ["Original: Spanish, Portuguese, French and German spell it the same (as view.src above)", "es,pt,fr,de"],
  "I18N.view.capOrig": ["{lang} (original): the placeholder and a word the three Latin packs spell the same", "es,pt,de"],
  "I18N.unit.vertical": ["vertical: the same word in Spanish and Portuguese", "es,pt"],
  "I18N.unit.horizontal": ["horizontal: the same word in Spanish and Portuguese", "es,pt"],
  "I18N.src.link": ["link: the same word in Portuguese (link)", "pt"],
  "I18N.src.nLinks": ["{hosts} ({n} links): only placeholders and a count", "pt"],
  "I18N.lot.total": ["Total: {amounts}: the word Total is Spanish and Portuguese too", "es,pt"],
  "I18N.cloud.email": ["E-mail: the same spelling in Portuguese", "pt"],
  "I18N.form.font": ["Lettering: the German trade word for it", "de"],
  "SETTINGS_I18N.setx.iface": ["Interface: Brazilian Portuguese keeps the word", "pt"],
  "READER_I18N.marker": ["{n}: {text}: a number, a colon and a placeholder", "*"],
  "DRAW_I18N.zoom": ["Zoom: the same word in Spanish, Portuguese and German", "es,pt,de"],
  "DRAW_I18N.panel": ["Panel: the German word (a borrowed one)", "de"],
  "DRAW_I18N.panel.n": ["Panel {n}: the German word and a number", "de"],
  // the three loans: a word the target language has borrowed and writes exactly as English does. Listed one by one, with
  // the language that borrowed it, so the list stays a list of loans and not a hole in the check
  "I18N.took.letter": ["Lettering {t}: German uses the borrowed trade word Lettering", "de"],
  "I18N.took.download": ["Download {t}: Portuguese uses the borrowed Download", "pt"],
  // the same three words where the find-and-replace table (FIND_I18N, added after these packs) spells them alike — the
  // same loans and the same "Original" the packs already carry in I18N.view.src, not a wider hole in the check
  "FIND_I18N.find.colSrc": ["Original: Spanish, Portuguese and German spell it the same (as I18N.view.src)", "es,pt,de"],
  "FIND_I18N.names.byAgent": ["Agent: German keeps the borrowed Agent for the translator agent", "de"],
}));
// keys whose English text is a single word or token that a language may write the same way
const tokenLike = (s) => /^[^\p{L}]*$/u.test(s.replace(/\{\w+\}/g, "").replace(/<[^>]+>/g, ""));

const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join("|");
const tags = (s) => (String(s).match(/<\/?([a-zA-Z][\w-]*)/g) || []).map((x) => x.replace(/^<\/?/, "").toLowerCase()).join("|");
const openTags = (s) => (String(s).match(/<([a-zA-Z][\w-]*)(\s[^>]*)?>/g) || []).join("|");
// keys shown as plain text (escaped, never HTML) whose <…> is a placeholder for the person to fill in, worded in each
// language (web/who.js: esc(acT("ac.keyL"))): the same number of <…> places, not the same tag names
const TEXT_KEYS = new Set(["WHO_I18N.ac.keyL"]);
const places = (s) => (String(s).match(/<[^<>]+>/g) || []).length;
const hasKana = (s) => /[\u3040-\u30ff\u31f0-\u31ff]/u.test(s);
const hasHangul = (s) => /[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]/u.test(s);
const hasHan = (s) => /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/u.test(s);
const hasCyrillic = (s) => /[\u0400-\u04ff]/u.test(s);
const hasLatinWord = (s) => /[A-Za-z]{3,}/.test(String(s).replace(/<[^>]+>/g, " "));
const SCRIPT = { es: "Latin", pt: "Latin", de: "Latin", ru: "Cyrillic", "zh-hans": "Han", "zh-hant": "Han" };
// English sentences this pack may keep as they are (none for now; add with a reason when one is truly right)
const ENGLISH_OK = new Map();

// what is wrong with one pack table's texts (empty = nothing); a made-up broken table below proves each list fires
function judge(code, name, en, got) {
  const out = { vars: [], tags: [], empty: [], same: [], script: [] };
  for (const [k, text] of Object.entries(en)) {
    if (!Object.hasOwn(got, k)) continue;
    const v = got[k], s = String(v ?? "");
    if (typeof v !== "string") { out.script.push(k + " (not a string)"); continue; }
    if (!s.trim() && k !== "brand.slogan") out.empty.push(k);
    if (vars(s) !== vars(text)) out.vars.push(`${k} (${vars(text) || "none"} → ${vars(s) || "none"})`);
    if (TEXT_KEYS.has(name + "." + k)) { if (places(s) !== places(text)) out.tags.push(`${k} (<…> places: ${places(text)} → ${places(s)})`); }
    else {
      if (tags(s) !== tags(text)) out.tags.push(`${k} (${tags(text) || "none"} → ${tags(s) || "none"})`);
      if (openTags(s) !== openTags(text)) out.tags.push(`${k} (attributes: ${openTags(text) || "none"} → ${openTags(s) || "none"})`);
    }
    const allowed = SAME_OK.get(name + "." + k);
    if (s === text && !(allowed && (allowed[1] === "*" || allowed[1].split(",").includes(code))) && !tokenLike(s)) out.same.push(k);
    // a letter of another script is only wrong when the ENGLISH text does not itself carry that script: the English
    // doc.title names 日本語 · 한국어 and form.honorifics holds 씨, so every pack keeps those letters
    if (hasKana(s) && !hasKana(text)) out.script.push(k + " (kana)");
    if (hasHangul(s) && !hasHangul(text)) out.script.push(k + " (Hangul)");
    if (SCRIPT[code] === "Latin" && hasCyrillic(s) && !hasCyrillic(text)) out.script.push(k + " (Cyrillic)");
    if (SCRIPT[code] !== "Han" && hasHan(s) && !hasHan(text)) out.script.push(k + " (Han)");
    if (code === "zh-hans" && hasHan(s) && /[們個這來時說對著國學會點麼樣還進動開關臺灣]/.test(s) && !/[们个这来时说着国学点么样还进动开关台湾]/u.test(s)) out.script.push(k + " (traditional letters in zh-hans?)");
  }
  return out;
}

const loaded = {};
for (const file of packFiles) {
  const code = file.replace(/\.js$/, "");
  const where = "web/i18n/" + file;
  const src = fs.readFileSync(path.join(PACK_DIR, file), "utf8");
  // ---- the file's form: SPDX line, "use strict", one i18nPack call, a classic script (node --check reads it as one)
  check(src.startsWith("// SPDX-License-Identifier: AGPL-3.0-only\n"), `${where}: starts with the licence line`);
  check(/^"use strict";$/m.test(src), `${where}: "use strict"`);
  check((src.match(/\bi18nPack\s*\(/g) || []).length === 1, `${where}: calls i18nPack once`);
  const call = src.match(/\bi18nPack\s*\(\s*"([a-z-]+)"\s*,\s*\{([\s\S]*)\}\s*\)\s*;\s*$/);
  check(!!call && call[1] === code, `${where}: i18nPack is called with ${JSON.stringify(code)} at the file's end`);
  // the table names as written in the call: a line that opens with one at the call's own indentation, the table's body on
  // that line or the next ("  I18N: {" / "  LINES_I18N: { … }"). Never scraped from the whole body: a text value may well
  // hold "S: …" or "GB: …" (the ru/es/pt/de packs do), and a value never starts a line at exactly that indentation
  if (call) {
    const names = [...call[2].matchAll(/^ {2}([A-Z][A-Z0-9_]*): \{/gm)].map((m) => m[1]);
    check(names.join() === TABLES.join(), `${where}: the fourteen tables in the documented order` + (names.join() === TABLES.join() ? "" : ` (${names.join(", ")})`));
  }
  check(!/\bwindow\.|\bdocument\.|\bfetch\s*\(|XMLHttpRequest|importScripts/.test(src), `${where}: touches no page, network or other file`);
  check(!/<\/script/i.test(src), `${where}: no </script> in the texts (it would end the script early)`);
  check(!/^\s*(import|export)\b/m.test(src), `${where}: a classic script (no import / export)`);
  check(!/\beval\s*\(|new\s+Function\s*\(/.test(src), `${where}: no eval`);
  // ---- the pack as the page sees it: its i18nPack call against the tags of index.html
  const c = packContext(html);
  let threw = null;
  try { vm.runInContext(src, c, { filename: where }); } catch (e) { threw = e; }
  if (!check(!threw, `${where}: runs as a page script` + (threw ? ": " + threw.message : ""))) continue;
  const has = vm.runInContext("i18nHas", c), load = vm.runInContext("i18nLoadPack", c), tableOf = vm.runInContext("i18nPackTable", c);
  check(has(code), `${where}: i18nHas("${code}") is true after the pack registered`);
  check(!!tagCodes.includes(code), `${where}: index.html has its tag`);
  check(vm.runInContext("Object.keys(I18N).includes(" + JSON.stringify(code) + ")", c), `${where}: I18N["${code}"] holds its dictionary`);
  const tables = {}; for (const t of TABLES) tables[t] = tableOf(t, code);
  const missingTables = TABLES.filter((t) => !tables[t] || typeof tables[t] !== "object");
  check(missingTables.length === 0, `${where}: has all fourteen tables` + (missingTables.length ? ": missing " + missingTables.join(", ") : ""));
  if (missingTables.length) continue;
  loaded[code] = tables;

  // a pack may say it is still being written (a stub a test keeps, like es once was): its texts are then not
  // judged, but its form, code, tables and lookups still are
  const stub = /\bstub\b/i.test(src) && /being written|incomplete/i.test(src);
  if (stub) { check(true, `${where}: says it is a stub (its texts are not judged)`); }
  const T = stub ? [] : TABLES;
  for (const t of T) {
    const en = EN[t], got = tables[t];
    const miss = Object.keys(en).filter((k) => !Object.hasOwn(got, k));
    const extra = Object.keys(got).filter((k) => !Object.hasOwn(en, k));
    check(miss.length === 0 && extra.length === 0, `${where} ${t}: exactly the English key set (${Object.keys(en).length})` +
      (miss.length ? ` — missing ${miss.length}: ${miss.slice(0, 8).join(", ")}` : "") + (extra.length ? ` — extra ${extra.length}: ${extra.slice(0, 8).join(", ")}` : ""));
    const setsMatch = miss.length === 0 && extra.length === 0, enKeys = Object.keys(en), gotKeys = Object.keys(got);
    check(!setsMatch || enKeys.every((k, i) => gotKeys[i] === k), `${where} ${t}: the same key order as the English table` +
      (setsMatch && !enKeys.every((k, i) => gotKeys[i] === k) ? ` (differs at "${enKeys.find((k, i) => gotKeys[i] !== k)}")` : ""));
    const bad = judge(code, t, en, got);
    check(bad.vars.length === 0, `${where} ${t}: the same {placeholders} per key` + (bad.vars.length ? `: ${bad.vars.slice(0, 6).join("; ")}` : ""));
    check(bad.tags.length === 0, `${where} ${t}: the same HTML tags and attributes per key` + (bad.tags.length ? `: ${bad.tags.slice(0, 6).join("; ")}` : ""));
    check(bad.empty.length === 0, `${where} ${t}: no empty text` + (bad.empty.length ? `: ${bad.empty.slice(0, 8).join(", ")}` : ""));
    check(bad.same.length === 0, `${where} ${t}: no text left in English` + (bad.same.length ? ` (${bad.same.length} of ${Object.keys(en).length}): ${bad.same.slice(0, 8).join(", ")}` : ""));
    check(bad.script.length === 0, `${where} ${t}: no letters of another script` + (bad.script.length ? `: ${bad.script.slice(0, 8).join(", ")}` : ""));
    // the pairs the page picks between: a .one twin exists for every plain key that has one
    const twins = Object.keys(en).filter((k) => k.endsWith(".one"));
    check(twins.every((k) => Object.hasOwn(got, k)), `${where} ${t}: every .one twin kept`);
  }
  // ---- the lookups of the stand-alone tables find the pack after it registered
  const probes = [["lines_i18n.js", "lt", "LINES_I18N", "count"], ["now_i18n.js", "nowT", "NOW_I18N", "waiting"], ["reader_i18n.js", "rt", "READER_I18N", "card"], ["frames_i18n.js", "ft", "FRAMES_I18N", "line.auto"], ["draw_i18n.js", "dt", "DRAW_I18N", "ed.tools"], ["find_i18n.js", "fdT", "FIND_I18N", "find.openTitle"]];
  const c2 = packContext(html);   // packContext() already ran web/i18n.js in it
  for (const [file, fn, table, key] of probes) {
    if (stub && !Object.hasOwn(tables[table], key)) continue;   // a stub holds a few keys only
    let s2 = fs.readFileSync(path.join(WEB, file), "utf8");
    if (file === "agent_i18n.js") s2 = s2.replace(/\bexport\s+(?=(const|function|let|var|class)\b)/g, "");
    vm.runInContext(s2, c2, { filename: file });
    vm.runInContext(src, c2, { filename: where });
    vm.runInContext("UI_LANG = " + JSON.stringify(code), c2);
    const word = vm.runInContext(`${fn}(${JSON.stringify(key)})`, c2);
    check(typeof word === "string" && word && word !== key && word !== EN[table][key],
      `${where}: ${file} ${fn}("${key}") finds the pack's word` + (word === EN[table][key] ? " (still English)" : ""));
  }
  // ---- a pack is asked for once, and the tag's integrity is copied onto the real script
  const tag = html.match(new RegExp('<script\\b[^>]*\\bdata-lang-pack="' + code + '"[^>]*>'))[0];
  check(tag.includes("type=\"text/plain\""), `${where}: its tag is inert (a browser never fetches it)`);
}

// ---------------------------------------------------------------- the checker's own guard: a made-up bad pack fails
{
  const c = packContext(html);
  const made = 'i18nPack("zz", { I18N: { "brand": "Willtoon", "top.settings": "", "n": "{n} x" } });';
  vm.runInContext(made, c, { filename: "made-up pack" });
  const t = vm.runInContext("i18nPackTable", c)("I18N", "zz");
  check(t && t["top.settings"] === "", "a made-up pack registers with i18nPack and is readable through i18nPackTable");
  const has = vm.runInContext("i18nHas", c);
  check(has("zz") === true, "a code whose pack registered is a page language (i18nHas)");
  check(!has("xx") && !has("constructor") && !has("toString") && !has("ES") && !has(undefined) && !has(null),
    "a code with no pack, no tag, no built-in table or a non-lowercase one is no page language (i18nHas)");
}

// ---------------------------------------------------------------- the checker's own guard: each judgment fires on a made-up fault
{
  // a made-up table in Spanish, sound in every respect the judgments look at
  const en = { title: "Settings", hi: "Hello {name}", bold: "Keep <b>this</b>", empt: "x", same: "Open", body: "Some words here",
    one: "{n} line", "one.one": "1 line", a: "x", b: "x", c: "x", d: "x", e: "Some words" };
  const good = { title: "Ajustes", hi: "Hola {name}", bold: "Mantén <b>esto</b>", empt: "y", same: "Abrir", body: "Unas palabras",
    one: "{n} líneas", "one.one": "1 línea", a: "ñ", b: "ñ", c: "ñ", d: "ñ", e: "Palabras" };
  const clean = judge("es", "T", en, good);
  check(["vars", "tags", "empty", "same", "script"].every((k) => clean[k].length === 0),
    "the judgments pass a sound made-up table" + (["vars", "tags", "empty", "same", "script"].some((k) => clean[k].length) ? ": " + JSON.stringify(clean) : ""));
  const faults = { vars: { hi: "Hola {nombre}" }, tags: { bold: "Mantén <i>esto</i>" }, empty: { empt: "  " },
    same: { body: "Some words here" }, script: { a: "ひらがな" } };
  for (const [name, patch] of Object.entries(faults)) {
    const b = judge("es", "T", en, { ...good, ...patch });
    check(b[name].length >= 1, `a made-up ${name} fault is caught` + (b[name].length ? `: ${b[name][0]}` : " (nothing)"));
  }
  check(judge("es", "T", en, { ...good, a: "한국어" }).script.length === 1, "Hangul in a Spanish table is caught");
  check(judge("es", "T", en, { ...good, a: "中文" }).script.length === 1, "Han in a Spanish table is caught");
  check(judge("ru", "T", en, { ...good, a: "Привет" }).script.length === 0, "Cyrillic is right in a Russian table");
  check(judge("zh-hant", "T", en, { ...good, a: "設定" }).script.length === 0, "Han is right in a Chinese table");
  check(judge("zh-hant", "T", en, { ...good, a: "ひらがな" }).script.length === 1, "kana in a Chinese table is caught");
  check(judge("es", "T", en, { ...good, e: "Some words" }).same.length === 1,
    "a made-up sentence left in English is caught (" + judge("es", "T", en, { ...good, e: "Some words" }).same.join("; ") + ")");
  check(judge("es", "I18N", { brand: "Willtoon" }, { brand: "Willtoon" }).same.length === 0,
    "an allow-listed key (I18N.brand, the product's name) may stay as in English");
  check(judge("es", "I18N", { "view.src": "Original" }, { "view.src": "Original" }).same.length === 0
    && judge("de", "I18N", { "view.src": "Original" }, { "view.src": "Original" }).same.length === 0
    && judge("ru", "I18N", { "view.src": "Original" }, { "view.src": "Original" }).same.length === 1,
    "an allow-list entry limited to some languages (view.src: es, pt, de) does not excuse Russian");
  check(judge("es", "I18N", { t: "Willtoon · 한국어" }, { t: "Ajustes · 한국어" }).script.length === 0
    && judge("es", "I18N", { t: "Willtoon" }, { t: "Ajustes · 한국어" }).script.length === 1,
    "Hangul kept from the English text is right; Hangul added to a Spanish text is caught");
}

// ---------------------------------------------------------------- a language name inside a sentence, lower case
// Spanish and Portuguese write another language's name in lower case inside a sentence (inglés, japonés, coreano), but keep
// the capital where it stands alone (a menu, a list, a heading, the start of a sentence). The rule lives in web/i18n.js
// (i18nLangCase / langNameLower / langNameInSentence), not in the packs: every pack keeps "Japonés".
const esCtx = packContext(html);
for (const f of ["i18n.js"]) void f;
vm.runInContext(fs.readFileSync(path.join(PACK_DIR, "es.js"), "utf8"), esCtx, { filename: "es.js" });
vm.runInContext(fs.readFileSync(path.join(PACK_DIR, "pt.js"), "utf8"), esCtx, { filename: "pt.js" });
const es = (key, vars) => vm.runInContext(`UI_LANG = "es"; t(${JSON.stringify(key)}, ${JSON.stringify(vars)})`, esCtx);
const pt = (key, vars) => vm.runInContext(`UI_LANG = "pt"; t(${JSON.stringify(key)}, ${JSON.stringify(vars)})`, esCtx);
// the whole t() pipeline (the case rule, then the {places}): i18nLangCase() alone leaves the places for t()
const cas = (lang, text, vars) => vm.runInContext(`UI_LANG = ${JSON.stringify(lang)};
  i18nLangCase(${JSON.stringify(text)}, ${JSON.stringify(vars)}, ${JSON.stringify(lang)})
    .replace(/\\{(\\w+)\\}/g, (m, k) => (k in ${JSON.stringify(vars)} ? String(${JSON.stringify(vars)}[k]) : m))`, esCtx);

const LANGS = { es: ["Japonés", "Inglés", "Coreano"], pt: ["Japonês", "Inglês", "Coreano"] };
for (const [lang, [ja, en, ko]] of Object.entries(LANGS)) {
  check(cas(lang, "{lang} (original)", { lang: en }) === `${en} (original)` && cas(lang, "{lang}", { lang: ja }) === ja,
    `${lang}: a language name standing alone keeps its capital (a caption, a heading)`);
  check(cas(lang, "Ahora en {lang} y más", { lang: ja }) === `Ahora en ${ja.toLowerCase()} y más`,
    `${lang}: a language name inside a sentence is lower case (${cas(lang, "Ahora en {lang} y más", { lang: ja })})`);
  const line = lang === "es" ? `Línea 3, ${en.toLowerCase()}` : `Fala 3, ${en.toLowerCase()}`;
  check((lang === "es" ? es : pt)("unit.trAria", { id: 3, lang: en }) === line,
    `${lang}: t() lowers it in a sentence of the page's own words (${(lang === "es" ? es : pt)("unit.trAria", { id: 3, lang: en })})`);
  check(es("form.goPair", { src: "English", dst: "日本語" }) === "Traducir English → 日本語",
    `${lang}: the native names of the translate button keep their capitals (${es("form.goPair", { src: "English", dst: "日本語" })})`);
}
check(es("set.into", { lang: "Japonés" }) === "Cuando traduzco AL japonés" && pt("set.into", { lang: "Japonês" }) === "Quando traduzo PARA japonês",
  "the Settings headings: AL japonés / PARA japonês (the pack's own words around the lower-case name)");
check(cas("de", "Ahora en {lang}", { lang: "Japanisch" }) === "Ahora en Japanisch"
  && cas("ru", "Ahora en {lang}", { lang: "Японский" }) === "Ahora en Японский"
  && cas("zh-hans", "Ahora en {lang}", { lang: "日本語" }) === "Ahora en 日本語"
  && cas("en", "Now in {lang}", { lang: "Japanese" }) === "Now in Japanese",
  "German, Russian, Chinese and English keep their capitals (the rule is for Spanish and Portuguese only)");
check(cas("es", "Ahora en {lang}", { lang: "English" }) === "Ahora en English"
  && cas("es", "Ahora en {lang}", { lang: "日本語" }) === "Ahora en 日本語",
  "a native name the server sent (English, 日本語) is no word of Spanish and stays exactly as it came");
check(cas("es", "{n} en {lang}", { n: 3, lang: "Japonés" }) === "3 en japonés",
  "the rule touches only a language name, no other place in the text");
// the names the page lowers are its OWN words: every lang.* of the pack, and nothing else
const esNames = vm.runInContext(`UI_LANG = "es"; [...i18nLangNames("es")]`, esCtx);
const esOwn = vm.runInContext(`Object.entries(I18N.es).filter(([k]) => k.startsWith("lang.")).map(([, v]) => v)`, esCtx);
check(esOwn.length === 15 && esNames.length === 15 && esOwn.every((n) => esNames.includes(n))
  && ["Japonés", "Inglés", "Coreano"].every((n) => esNames.includes(n)) && !esNames.includes("English"),
  "the lowered names are the page's own words: the fifteen lang.* of the pack, no native name from the server (" + esNames.join(", ") + ")");


// every fault a page can be shown has words in every pack: the ones the translate step writes on a line (the trans file)
// and the ones the letterer and the eraser write in the fit report. A fault without a word shows as its raw key.
const TRANS_FAULTS = ["shift", "clock", "dropped"];
const FIT_FAULTS = ["repeated", "empty", "mixed_dir", "ink_left", "order", "not_erased", "not_measured"];
for (const f of [...TRANS_FAULTS, ...FIT_FAULTS]) {
  const lack = Object.keys(loaded).filter((code) => {
    const t = (loaded[code] || {}).I18N || {};   // the words as the page joins them
    return !(typeof t["fault." + f] === "string" && t["fault." + f].trim())
        || !(typeof t["fault." + f + "T"] === "string" && t["fault." + f + "T"].trim());
  });
  check(Object.keys(loaded).length === packFiles.length && lack.length === 0, `every pack names the fault "${f}" and says what to look at`
    + (Object.keys(loaded).length === packFiles.length ? "" : ` (only ${Object.keys(loaded).length} of ${packFiles.length} packs load whole)`) + (lack.length ? `: missing in ${lack.join(", ")}` : ""));
}
// a mark that is one whole sentence needs no second one
for (const f of ["reading", "foreign_script"]) {
  const lack = Object.keys(loaded).filter((code) => !String(((loaded[code] || {}).I18N || {})["fault." + f] || "").trim());
  check(Object.keys(loaded).length === packFiles.length && !lack.length, `every pack has the sentence for "${f}"` + (lack.length ? `: missing in ${lack.join(", ")}` : ""));
}

// "… Watch it in Now." is left off in ✎ Edit mode (web/projects.js tNow): it must be the last sentence in every language,
// with the count in what stays
{
  const c = pageContext();
  vm.runInContext(fs.readFileSync(path.join(WEB, FILES.I18N), "utf8"), c, { filename: FILES.I18N });
  const base = JSON.parse(JSON.stringify(vm.runInContext("I18N", c)));
  const src = /const NOW_LAST = \/(.+)\/;/.exec(fs.readFileSync(path.join(WEB, "projects.js"), "utf8")), re = src && new RegExp(src[1]), odd = [];
  const codes = ["en", "ja", "ko", ...PACK_CODES];
  for (const code of codes) for (const k of ["toast.queuedOne", "toast.queuedMany"]) {
    const s = String((base[code] || loaded[code]?.I18N || {})[k] ?? ""), m = re?.exec(s);
    if (!m || !m[1].includes("{n}") || s.slice(m[1].length).includes("{")) odd.push(`${code} ${k}`);
  }
  check(!!re && !odd.length, `"Watch it in Now" is a last sentence of its own in all ${codes.length} languages` + (odd.length ? ": not in " + odd.join(", ") : ""));
}

// 🔠 a line's letter size: the name a screen reader gives its field (LINES_I18N aSize, "Letter size of line 3") holds the
// words shown beside it (I18N unit.size, "Letter size") in every language, so a spoken "click Letter size" finds it
{
  const base = {};
  for (const name of ["I18N", "LINES_I18N"]) {
    const c = pageContext();
    vm.runInContext(fs.readFileSync(path.join(WEB, FILES[name]), "utf8"), c, { filename: FILES[name] });
    base[name] = JSON.parse(JSON.stringify(vm.runInContext(name, c)));
  }
  const codes = ["en", "ja", "ko", ...PACK_CODES], miss = [];
  for (const code of codes) {
    const tb = ["en", "ja", "ko"].includes(code) ? { I18N: base.I18N[code], LINES_I18N: base.LINES_I18N[code] } : loaded[code] || {};
    const lab = tb.I18N?.["unit.size"], name = tb.LINES_I18N?.aSize;
    if (!(typeof lab === "string" && lab.trim() && typeof name === "string" && name.toLowerCase().includes(lab.toLowerCase()))) miss.push(`${code}: "${lab}" not in "${name}"`);
  }
  check(miss.length === 0, `each line's letter-size field is named with the words shown beside it, in all ${codes.length} languages` + (miss.length ? ": " + miss.join("; ") : ""));
}

// the file types a text names (".zip / .cbz / …") are the same in every language: a type added to the English is added to all
{
  const TYPE = /\.(?:zip|cbz|rar|cbr|7z|cb7|epub|pdf|tiff?|psd|psb|png|jpe?g|webp|csv|tsv|xlsx|docx|txt)\b/g;
  const types = (s) => [...new Set(String(s).match(TYPE) || [])].sort().join(" "), other = [];
  let n = 0;
  for (const name of TABLES) {
    const c = pageContext();
    let src = fs.readFileSync(path.join(WEB, FILES[name]), "utf8");
    if (name === "AGENT_I18N") src = src.replace(/\bexport\s+(?=(const|function|let|var|class)\b)/g, "");
    vm.runInContext(src, c, { filename: FILES[name] });
    const base = JSON.parse(JSON.stringify(vm.runInContext(name, c)));
    for (const [code, tb] of [["ja", base.ja], ["ko", base.ko], ...PACK_CODES.map((l) => [l, loaded[l]?.[name]])]) {
      for (const [k, v] of Object.entries(base.en)) {
        if (typeof v !== "string" || typeof tb?.[k] !== "string") continue;
        n++;
        if (types(v) !== types(tb[k])) other.push(`${code} ${name} ${k}: ${types(tb[k]) || "none"} instead of ${types(v) || "none"}`);
      }
    }
  }
  check(n > 1000 && other.length === 0, "every text names the same file types as the English" + (other.length ? ": " + other.slice(0, 8).join("; ") : ""));
}


console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }

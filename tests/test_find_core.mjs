// SPDX-License-Identifier: AGPL-3.0-only
// mcp/find_core.mjs under Node: the query (plain, case, whole word in Latin, Cyrillic, Hangul and by the change of script
// in Japanese; a pattern; empty matches; offsets), the replace plan ($1, $$, a literal $, several hits in a line, lines
// that would be left empty or get too long, kept and waiting lines, `only`), the name plan (only lines whose source prints
// the name, the possessive, Korean particles both ways, a reading that holds the old one, lines written another way),
// the names list's rows and checks per language pair, and the time of a 200-page project.
// Every line is made up. Usage: node tests/test_find_core.mjs        (prints n/n passed; exit code 1 on a failure)
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const F = await import(pathToFileURL(path.join(REPO, "mcp", "find_core.mjs")).href);

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const codeOf = (fn) => { try { fn(); return null; } catch (e) { return e instanceof F.FindError ? e.code : "other: " + e.message; } };

/** A made-up project: pages = [[line, …], …], a line = a translation or {src, tr, keep, pending}. */
function project(src, dst, pages, extra = {}) {
  return { id: "made-up", options: { src, dst }, glossary: {}, ...extra,
    pages: pages.map((lines, i) => ({ name: String(i + 1).padStart(3, "0"),
      units: lines.map((l, k) => ({ id: k + 1, src: "", tr: "", keep: false, pending: false, ...(typeof l === "string" ? { tr: l } : l) })) })) };
}
const find = (job, query, o = {}) => F.findInProject(job, { query, ...o });
const at = (r) => r.hits.map((h) => [h.page, h.line, h.start, h.end]);
const trs = (plan) => plan.pages.flatMap((p) => p.units.map((u) => u.tr));

// ---------------------------------------------------------------- plain search, case, offsets, order
{
  const job = project("ja", "en", [["The harbour is quiet.", "A HARBOUR light. harbour!"], ["No ship today."], ["Back at the Harbour  again."]]);
  let r = find(job, "harbour");
  check(r.total === 4 && r.pages === 2 && r.truncated === false
    && eq(at(r), [["001", 1, 4, 11], ["001", 2, 2, 9], ["001", 2, 17, 24], ["003", 1, 12, 19]])
    && eq(r.hits.map((h) => h.match), ["harbour", "HARBOUR", "harbour", "Harbour"]) && r.hits.every((h) => h.state === "ok"),
    `plain search, any case: 4 hits on 2 pages, in the project's order, with offsets and the text as written (${JSON.stringify(at(r))})`);
  r = find(job, "harbour", { match_case: true });
  check(eq(at(r), [["001", 1, 4, 11], ["001", 2, 17, 24]]), "Match case: only the two written so");
  check(find(job, "Harbour  again").total === 1 && find(job, "Harbour again").total === 0, "spaces count: two spaces are not one");
  check(find(job, "a.c").total === 0 && find(project("ja", "en", [["a.c (x) [y] $1 ^ a|b \\ /"]]), "(x) [y] $1 ^ a|b \\ /").total === 1,
    "plain mode takes pattern signs as letters");
  r = find(job, "harbour", { limit: 2 });
  check(r.hits.length === 2 && r.total === 4 && r.truncated === true && r.pages === 2, "limit 2: two hits listed, total still 4, truncated");
  check(find(job, "harbour", { pages: ["003"] }).total === 1 && find(job, "harbour", { pages: ["009"] }).total === 0, "pages: only the pages named");
  check(find(job, "no hit here").total === 0 && find(job, "no hit here").empty_pattern === undefined, "no hit: total 0");
  const nfd = "가", nfc = "가";   // one Hangul syllable, written in two ways
  check(find(project("ja", "ko", [[`${nfc} ${nfc}`]]), nfd).total === 2, "the query is normalised (NFC) before the search");
  check(codeOf(() => find(job, "")) === "bad_query" && codeOf(() => find(job, "x".repeat(201))) === "bad_query"
    && codeOf(() => F.findInProject(job, { query: 5 })) === "bad_query" && codeOf(() => find(job, "x", { in: "both" })) === "bad_query"
    && codeOf(() => find(job, "x", { pages: "001" })) === "bad_query", "refused: no query, 201 characters, a number, an unknown `in`, pages not a list");
  check(find({}, "x").total === 0 && find({ pages: [{ name: "001" }, null] }, "x").total === 0, "a project without pages or lines: no hit, no crash");
}

// ---------------------------------------------------------------- the source side, the source filter, the line's state
{
  const job = project("ja", "en", [[{ src: "みなと の ひかり", tr: "Harbour light" }, { src: "みなとまち", tr: "Harbour town", keep: true },
    { src: "ふね", tr: "A ship in the harbour", pending: true }, { src: "うみ", tr: "The sea", sent: true }]]);
  let r = find(job, "みなと", { in: "source" });
  check(eq(at(r), [["001", 1, 0, 3], ["001", 2, 0, 3]]) && r.hits[1].state === "kept", "In the original: the source text is searched; a kept line is found and marked");
  r = find(job, "harbour");
  check(eq(r.hits.map((h) => h.state), ["ok", "kept", "waiting"]), "states: ok, kept, waiting (a line the translator still owes)");
  check(find(job, "sea").hits[0].state === "waiting", "a line just sent counts as waiting");
  r = find(job, "harbour", { source_contains: "みなとの" });
  check(eq(at(r), [["001", 1, 0, 7]]), "source_contains: only lines whose source holds it (spaces do not count)");
  check(find(job, "harbour", { source_contains: "ふね" }).total === 1 && find(job, "harbour", { source_contains: "やま" }).total === 0, "source_contains narrows to the lines that print it");
}

// ---------------------------------------------------------------- whole word
{
  const w = (dst, line, query, o = {}) => find(project("ja", dst, [[line]]), query, { whole_word: true, ...o }).hits.map((h) => h.start);
  check(eq(w("en", "cat concat cat's (cat) category Cat_1 cat", "cat"), [0, 11, 18, 38]),
    `Latin: a word between spaces, marks, an apostrophe or the line's ends; not inside a longer word (${w("en", "cat concat cat's (cat) category Cat_1 cat", "cat")})`);
  check(eq(w("ru", "кот котёнок, кот. Скот", "кот"), [0, 13]), "Cyrillic: the same rule");
  check(eq(w("ko", "민수 민수는 김민수 (민수)", "민수"), [0, 12]), "Hangul: strict, a name with a particle attached is not a whole word");
  check(eq(w("ja", "太郎は来た。山田太郎左衛門、太郎", "太郎"), [0, 14]), "Japanese: a kanji name before kana is a word; inside a longer kanji run it is not");
  check(eq(w("ja", "タロウは タロウズ タローだ", "タロウ"), [0]), "katakana before hiragana is a word; before more katakana it is not");
  check(eq(w("ja", "みなとまち みなと", "みなと"), [6]), "hiragana inside a hiragana run is not a word");
  check(eq(w("en", "12 312 12a 12", "12"), [0, 11]), "digits: not inside a longer number or a word");
  check(eq(w("en", "a!?b !?", "!?"), [1, 5]), "a hit that starts and ends on a mark has nothing to bound: found");
  check(eq(w("en", "\u{1f600}cat\u{1f600} catcat", "cat"), [2]), "a neighbour outside the basic plane is read as one character");
  check(eq(w("en", "Cat cat", "cat", { match_case: true }), [4]), "Whole word with Match case");
}

// ---------------------------------------------------------------- pattern mode, empty matches
{
  const job = project("ja", "en", [["harbour herbor harbor", "baab \u{1f600}a"], ["abc"]]);
  let r = find(job, "h(a|e)rbou?r", { regex: true });
  check(eq(at(r), [["001", 1, 0, 7], ["001", 1, 8, 14], ["001", 1, 15, 21]]), "a pattern: three spellings found");
  check(find(job, "HARBOU?R", { regex: true }).total === 2 && find(job, "HARBOU?R", { regex: true, match_case: true }).total === 0, "a pattern follows Match case");
  check(find(job, "\\bherbor\\b", { regex: true, whole_word: true }).total === 1, "a pattern with Whole word");
  check(codeOf(() => find(job, "(", { regex: true })) === "bad_pattern" && codeOf(() => find(job, "[a-", { regex: true })) === "bad_pattern"
    && find(job, "(").total === 0, "a pattern that does not compile: bad_pattern; the same text in plain mode is searched as letters");
  let msg = ""; try { find(job, "a{2,1}", { regex: true }); } catch (e) { msg = e.message; }
  check(/regular expression|quantifier|range/i.test(msg), `bad_pattern carries the engine's message ("${msg}")`);
  r = find(job, "a*", { regex: true });
  check(eq(at(r), [["001", 1, 1, 2], ["001", 1, 16, 17], ["001", 2, 1, 3], ["001", 2, 7, 8], ["002", 1, 0, 1]]) && r.empty_pattern === undefined,
    `a pattern that also matches nothing: the empty matches are skipped, also past a character outside the basic plane (${JSON.stringify(at(r))})`);
  r = find(job, "x*", { regex: true });
  check(r.total === 0 && r.empty_pattern === true && r.hits.length === 0, "a pattern with empty matches only: total 0, empty_pattern");
  r = find(job, "(?<first>b)(a+)", { regex: true });
  check(r.total === 1 && r.hits[0].match === "baa", "named groups compile");
}

// ---------------------------------------------------------------- a pattern the engine gives up on
{
  const job = project("ja", "en", [["aa one", "given up aa"], ["b two"]]), real = RegExp.prototype.exec;
  const as = (how, fn) => { RegExp.prototype.exec = function (s) { return String(s).startsWith("given up") ? how() : real.call(this, s); }; try { return codeOf(fn); } finally { RegExp.prototype.exec = real; } };
  const none = () => null, thrown = () => { throw new Error("too much recursion"); };
  const got = [none, thrown].flatMap((how) => [as(how, () => find(job, "a+", { regex: true })), as(how, () => F.replacePlan(job, { query: "a+", regex: true }, "c"))]);
  check(eq(got, ["slow_pattern", "slow_pattern", "slow_pattern", "slow_pattern"]), `an engine that gives a pattern up ("no match", as WebKit's, or an error): slow_pattern, never 0 hits (${got.join(", ")})`);
  check(eq(at(find(job, "one|aa$|^b", { regex: true })), [["001", 1, 3, 6], ["001", 2, 9, 11], ["002", 1, 0, 1]]), "a pattern with | , ^ and $: its own hits only");
  check(find(job, "$", { regex: true }).empty_pattern === true && find(job, "zz", { regex: true }).empty_pattern === undefined, "the end of a line counts as an empty match only where the pattern asks for it");
  check(eq(trs(F.replacePlan(job, { query: "(b) (?<w>two)", regex: true }, "$<w> $1 $3")), ["two b $3"]), "$3 without a third group stays as written");
  check(codeOf(() => find(job, "(a)\\2", { regex: true })) === "bad_pattern", "a reference to a group the pattern does not have: bad_pattern");
}

// ---------------------------------------------------------------- the replace plan
{
  const long = "x".repeat(1990) + " ab";
  const job = project("ja", "en", [
    ["The cost is high. Cost again.", "No change here.", { tr: "cost kept", keep: true }, { tr: "cost waits", pending: true }],
    ["Hm", "… Hm …", long, "cost cost cost", "same same"],
  ]);
  let p = F.replacePlan(job, { query: "cost" }, "price");
  check(eq(p.pages, [{ page: "001", units: [{ id: 1, tr: "The price is high. price again.", was: "The cost is high. Cost again." }] },
    { page: "002", units: [{ id: 4, tr: "price price price", was: "cost cost cost" }] }]) && p.hits === 5 && p.lines === 2 && p.total === 7
    && eq(p.skipped, [{ page: "001", line: 3, why: "kept" }, { page: "001", line: 4, why: "waiting" }])
    && eq(p.preview[0], { page: "001", line: 1, before: "The cost is high. Cost again.", after: "The price is high. price again." }) && p.preview.length === 2,
    `replacePlan: the new text and \`was\` per line, grouped by page; kept and waiting lines listed, not changed (hits ${p.hits}, lines ${p.lines}, total ${p.total})`);
  p = F.replacePlan(job, { query: "cost", match_case: true }, "$1 & $$ $&");
  check(eq(trs(p), ["The $1 & $$ $& is high. Cost again.", "$1 & $$ $& $1 & $$ $& $1 & $$ $&"]), "plain mode: the replacement is taken letter for letter, a $ too");
  p = F.replacePlan(project("ja", "en", [["anna@home and bo@sea"]]), { query: "(\\w+)@(?<place>\\w+)", regex: true }, "$2 of $1 [$&] $$5 $<place> $3 $<none>$");
  check(eq(trs(p), ["home of anna [anna@home] $5 home $3 $ and sea of bo [bo@sea] $5 sea $3 $"]),
    `pattern mode: $1, $2, $&, $$ and $<name>; a group the pattern lacks stays as written (${trs(p)[0]})`);
  p = F.replacePlan(project("ja", "en", [["abcdefghijkl"]]), { query: "(a)(b)(c)(d)(e)(f)(g)(h)(i)(j)(k)", regex: true }, "$11-$1-$012");
  check(eq(trs(p), ["k-a-a2l"]), `two-digit groups: $11 = the eleventh, $01 = the first (${trs(p)[0]})`);
  p = F.replacePlan(project("ja", "en", [["aXbXXc"]]), { query: "X" }, "long");
  check(eq(trs(p), ["alongblonglongc"]) && p.hits === 3, "several hits in one line, each replaced once (lengths differ)");
  p = F.replacePlan(job, { query: "Hm" }, "");
  check(p.pages.length === 0 && eq(p.skipped, [{ page: "002", line: 1, why: "would_empty" }, { page: "002", line: 2, why: "would_empty" }]),
    "a replace that would leave no letter or digit in a line: would_empty, not changed");
  p = F.replacePlan(job, { query: " ab" }, " abcdefghijklmnop");
  check(eq(p.skipped, [{ page: "002", line: 3, why: "too_long" }]) && p.pages.length === 0, "a line that would pass 2000 characters: too_long");
  p = F.replacePlan(job, { query: " ab" }, " abcdefghi");
  check(p.lines === 1 && [...p.pages[0].units[0].tr].length === 2000, "exactly 2000 characters still goes");
  p = F.replacePlan(job, { query: "same" }, "same");
  check(eq(p.skipped, [{ page: "002", line: 5, why: "unchanged" }]) && p.hits === 0 && p.total === 2, "a replace that changes nothing: unchanged");
  p = F.replacePlan(project("ja", "en", [["well, go now", "go"]]), { query: "well, " }, "");
  check(eq(trs(p), ["go now"]), "deleting a word at a line's end leaves no space there");
  p = F.replacePlan(job, { query: "cost" }, "price", [{ page: "002", line: 4 }]);
  check(eq(trs(p), ["price price price"]) && p.hits === 3 && p.total === 7, "only: one line's hits");
  p = F.replacePlan(job, { query: "cost" }, "price", [{ page: "002", line: 4, start: 5 }, { page: "001", line: 1, start: 4 }, { page: "001", line: 3 }]);
  check(eq(trs(p), ["The price is high. Cost again.", "cost price cost"]) && p.hits === 2 && eq(p.skipped, [{ page: "001", line: 3, why: "kept" }]),
    "only with start: single hits; a chosen kept line is listed as kept");
  check(F.replacePlan(job, { query: "cost" }, "price", []).lines === 0, "only as an empty list: nothing chosen");
  p = F.replacePlan(job, { query: "cost", whole_word: true, pages: ["002"] }, "fee");
  check(eq(trs(p), ["fee fee fee"]) && p.total === 3, "the plan follows Whole word and pages");
  check(codeOf(() => F.replacePlan(job, { query: "cost", in: "source" }, "x")) === "bad_query" && codeOf(() => F.replacePlan(job, { query: "cost" }, 5)) === "bad_query"
    && codeOf(() => F.replacePlan(job, { query: "cost" }, "y".repeat(501))) === "bad_query" && codeOf(() => F.replacePlan(job, { query: "(", regex: true }, "x")) === "bad_pattern"
    && codeOf(() => F.replacePlan(job, { query: "cost" }, "x", "001")) === "bad_query",
    "refused: the source side, a replacement that is no text or over 500 characters, a bad pattern, `only` not a list");
  const many = project("ja", "en", Array.from({ length: 30 }, () => Array.from({ length: 10 }, (_, k) => `made-up word ${k}`)));
  p = F.replacePlan(many, { query: "word" }, "line");
  check(p.lines === 300 && p.preview.length === 200 && p.pages.length === 30, "the preview holds the first 200 lines; the plan holds all");
  check(JSON.stringify(job).includes("The cost is high. Cost again."), "the project given is not changed");
}

// ---------------------------------------------------------------- the name plan
{
  const job = project("ja", "en", [
    [{ src: "タロウが来た", tr: "Taro came. Taro's bag, Taros everywhere, a Tarot card." }, { src: "だれも いない", tr: "Taro is not printed here." },
      { src: "タ ロ ウ！", tr: "TARO!" }, { src: "タロウの かばん", tr: "The boy's bag." }, { src: "タロウ", tr: "Taro", keep: true },
      { src: "タロウ…", tr: "Taro…", pending: true }, { src: "タロウ？", tr: "" }],
    [{ src: "タロウとレン", tr: "Tarou and Ren." }],
  ]);
  let p = F.namePlan(job, "タロウ", ["Taro"], "Tarou");
  check(eq(p.pages, [{ page: "001", units: [{ id: 1, tr: "Tarou came. Tarou's bag, Tarous everywhere, a Tarot card.", was: "Taro came. Taro's bag, Taros everywhere, a Tarot card." },
    { id: 3, tr: "TAROU!", was: "TARO!" }] }]) && p.hits === 4 && p.lines === 2,
    `namePlan: only lines whose source prints the name; the possessive and a plural s kept, a longer word left; capitals kept (${JSON.stringify(trs(p))})`);
  check(eq(p.skipped, [{ page: "001", line: 5, why: "kept" }, { page: "001", line: 6, why: "waiting" }]) && eq(p.unmatched, [{ page: "001", line: 4 }]),
    `kept and waiting lines are listed; a line that prints the name and writes it another way is unmatched; one that has the new reading is neither (${JSON.stringify(p.unmatched)})`);
  p = F.namePlan(project("ja", "en", [[{ src: "レン", tr: "Ren met Renji. REN!" }]]), "レン", ["Ren"], "Renji");
  check(eq(trs(p), ["Renji met Renji. RENJI!"]) && p.hits === 2, "a new reading that holds the old one: where it already stands it is left alone");
  p = F.namePlan(project("ja", "en", [[{ src: "レン", tr: "REN and ren" }]]), "レン", ["REN", "ren"], "Ren");
  check(eq(trs(p), ["Ren and Ren"]), "the same letters in another case are replaced");
  p = F.namePlan(project("en", "ko", [[{ src: "THE US ARMY", tr: "미군이 왔다" }, { src: "RUSSIA", tr: "미군" }]]), "US", ["미군"], "미국군");
  check(eq(trs(p), ["미국군이 왔다"]) && p.lines === 1, "a name in Latin letters is printed only as a whole word (US is not in RUSSIA)");
  p = F.namePlan(job, "タロウ", [], "Tarou");
  check(p.pages.length === 0 && eq(p.unmatched.map((u) => u.line), [1, 3, 4, 6]), "no old spelling given: nothing replaced; the lines without the new reading are listed");
  p = F.namePlan(project("ko", "ja", [[{ src: "민수가 왔다", tr: "ミンスさんが来た、ミンスだ" }]]), "민수", ["ミンス"], "ミンスー");
  check(eq(trs(p), ["ミンスーさんが来た、ミンスーだ"]), "a target written without spaces: every occurrence counts");

  // Korean particles, both ways
  const vowel = "타로는 왔다. 타로가 말했다, 타로를 봤어. 타로와 함께, 타로로 가자. 타로야! 타로랑 타로나";
  const cons = "민준은 왔다. 민준이 말했다, 민준을 봤어. 민준과 함께, 민준으로 가자. 민준아! 민준이랑 민준이나";
  p = F.namePlan(project("ja", "ko", [[{ src: "太郎", tr: vowel }]]), "太郎", ["타로"], "민준");
  check(eq(trs(p), [cons]) && p.hits === 8, `Korean: a name that now ends on a consonant takes 은 이 을 과 으로 아 이랑 이나 (${trs(p)[0]})`);
  p = F.namePlan(project("ja", "ko", [[{ src: "太郎", tr: cons }]]), "太郎", ["민준"], "타로");
  check(eq(trs(p), [vowel]), `… and back: 는 가 를 와 로 야 랑 나 (${trs(p)[0]})`);
  p = F.namePlan(project("ja", "ko", [[{ src: "京", tr: "서울로 간다. 서울은 크다." }]]), "京", ["서울"], "부산");
  check(eq(trs(p), ["부산으로 간다. 부산은 크다."]), "로 after ㄹ becomes 으로 after another consonant; 은 stays");
  p = F.namePlan(project("ja", "ko", [[{ src: "京", tr: "서울로 간다. 서울은 크다." }]]), "京", ["서울"], "제주");
  check(eq(trs(p), ["제주로 간다. 제주는 크다."]), "로 after ㄹ stays 로 after a vowel");
  p = F.namePlan(project("ja", "ko", [[{ src: "太郎", tr: "타로가방, 타로는데 타로 가자, 우리타로는" }]]), "太郎", ["타로"], "민준");
  check(eq(trs(p), ["민준가방, 민준는데 민준 가자, 우리타로는"]),
    `a particle is switched only when a space, a mark or the end follows it; a name glued behind another word is left (${trs(p)[0]})`);
  p = F.namePlan(project("ja", "ko", [[{ src: "太郎", tr: "Taro는 왔다. Tarot" }]]), "太郎", ["Taro"], "타로");
  check(eq(trs(p), ["타로는 왔다. Tarot"]), "Korean: an old spelling in Latin letters before a particle counts; inside a Latin word it does not");
  p = F.namePlan(project("ja", "en", [[{ src: "太郎", tr: "타로는" }]]), "太郎", ["타로"], "민준");
  check(p.pages.length === 0, "the particle rule and the glued letters are Korean targets only");

  check(codeOf(() => F.namePlan(job, "", ["a"], "b")) === "bad_name" && codeOf(() => F.namePlan(job, "a", ["b"], "x".repeat(41))) === "bad_name"
    && codeOf(() => F.namePlan(job, "a", ["b"], "two\nlines")) === "bad_name" && codeOf(() => F.namePlan(job, "a", "b", "c")) === "bad_query"
    && codeOf(() => F.namePlan(job, "a", ["y".repeat(41)], "c")) === "bad_name" && codeOf(() => F.namePlan(job, "a", ["b"], null)) === "bad_name",
    "refused: an empty name, 41 characters, two lines, `from` not a list, no reading");
  // the server's rule (transapp/names.py _name): no control character, line or paragraph separator, half character or
  // format character inside a name; trimmed first, and Unicode letters, marks and symbols are names. A format character
  // is invisible and some change how the rest is displayed (U+202E, U+200B, U+200D, U+FEFF, U+2067, U+00AD)
  const inner = ["Ka\ti", "Ka\u0085i", "Ka i", "Ka i", "Ka\u001fi", "Ka\u007fi", "Ka\ud800i", "Ka\udc00i",
                 "Ka\u202ei", "Ka\u200bi", "Ka\u200di", "Ka\ufeffi", "Ka\u2067i", "Ka\u00adi"];
  check(inner.every((s) => F.badName(s) && codeOf(() => F.namePlan(job, s, ["b"], "c")) === "bad_name"
      && codeOf(() => F.namePlan(job, "a", ["b"], s)) === "bad_name" && codeOf(() => F.namePlan(job, "a", [s], "c")) === "bad_name")
    && ["  Kai\t", "카이", "カイ・ロウ", "😀 Kai", "x".repeat(40)].every((s) => !F.badName(s)) && F.badName("x".repeat(41))
    && F.badName("") && F.badName(" \t ") && F.badName(null) && F.badName(7),
    "badName: a tab, U+0085, U+2028, U+2029, U+001F, U+007F, half a character or a format character (U+202E, U+200B, "
    + "U+200D, U+FEFF, U+2067, U+00AD) inside a name is refused (by namePlan too); trimmed, letters and emoji pass");
  // a name written decomposed (NFD, as some systems copy text): checked and sent in the one form, nameForm (NFC, trimmed),
  // so what passes badName is what the server counts (15 made-up Hangul syllables with final consonants: 45 code points
  // in NFD, 15 in NFC)
  const nfd = " 각낙닥락막박삭악작착칵탁팍학각 ".normalize("NFD"), sent = F.nameForm(nfd);
  check([...nfd.trim()].length === 45 && !F.badName(nfd) && [...sent].length === 15 && sent === sent.normalize("NFC")
      && sent === nfd.normalize("NFC").trim() && !F.badName(sent) && F.badName(F.nameForm("x".repeat(41)))
      && F.nameForm(null) === "" && F.nameForm(7) === "" && F.nameForm(" \t ") === ""
      && F.namePlan(job, nfd, [], nfd).pages.length === 0,
    "nameForm: the NFC form, trimmed, of what badName passes (a decomposed name of 45 code points is sent as its 15); "
    + "not text: empty");
  check(F.sourcePrints("タ ロ ウ が", "タロウ") && F.sourcePrints("the us army", "US") && !F.sourcePrints("RUSSIA", "US") && !F.sourcePrints("", "US") && !F.sourcePrints("abc", " "),
    "sourcePrints: without spaces for other scripts, a whole word in any case for Latin letters");
}

// ---------------------------------------------------------------- the names list
{
  const job = project("ja", "en", [
    [{ src: "太郎が来た", tr: "Taro came." }, { src: "太郎と花子", tr: "The boy and Hanako." }, { src: "太郎", tr: "Taro", keep: true }],
    [{ src: "だれも いない", tr: "Nobody." }],
    [{ src: "花子だ", tr: "It is Hanako." }, { src: "太郎？", tr: "" }, { src: "ミナトまち", tr: "Minato town" }],
  ], { glossary: { 太郎: "Taro", 花子: "Hanako", ミナト: "Minato", 山田: "Yamada" }, names: { v: 1, set: { 花子: { tr: "Hanako", by: "user", t: 1 }, 山田: { tr: "Yamada", by: "agent", t: 2 } }, off: ["うみ"] } });
  const rows = F.nameRows(job), by = Object.fromEntries(rows.map((r) => [r.source, r]));
  check(eq(rows.map((r) => r.source), ["太郎", "花子", "ミナト", "山田"]) && eq(by["太郎"], { source: "太郎", reading: "Taro", by: "model", lines: 4, pages: 2, differs: 1, first: "001", check: ["differs", "reading"] }),
    `nameRows: one row per entry in the glossary's order; lines, pages, the first page, how many lines write it another way (${JSON.stringify(by["太郎"])})`);
  check(eq(by["花子"], { source: "花子", reading: "Hanako", by: "user", lines: 2, pages: 2, differs: 0, first: "001", check: [] })
    && by["山田"].by === "agent" && by["山田"].lines === 0 && by["山田"].first === null && eq(by["山田"].check, []),
    "a name a person or an agent set: by user / agent, and no check of the reading (they chose it)");
  check(eq(by["ミナト"].check, []) && by["ミナト"].lines === 1, "a kana name from Japanese: nothing to check");
  const pair = (src, dst, source, who) => F.nameRows(project(src, dst, [[]], { glossary: { [source]: "x" }, names: who ? { set: { [source]: { tr: "x", by: who } } } : undefined }))[0].check;
  check(eq(pair("ja", "ko", "太郎"), ["reading"]) && eq(pair("zh", "en", "王明"), ["reading"]) && eq(pair("ja", "ko", "太郎くん"), []) && eq(pair("ja", "ko", "佐々木"), ["reading"]),
    "reading: a name in Han characters only, from Japanese or Chinese");
  check(eq(pair("ko", "en", "민수"), ["spelling"]) && eq(pair("ru", "en", "Иван"), ["spelling"]) && eq(pair("en", "ko", "Anna"), ["spelling"])
    && eq(pair("en", "ja", "Anna"), ["spelling"]) && eq(pair("en", "zh", "Anna"), ["spelling"]) && eq(pair("en", "ru", "Anna"), ["spelling"])
    && eq(pair("en", "es", "Anna"), []) && eq(pair("ja", "en", "タロウ"), []),
    "spelling: Korean or Russian into Latin letters, Latin letters into Korean, Japanese, Chinese or Russian");
  check(eq(pair("ko", "zh", "민수"), ["characters"]) && eq(pair("ko", "ja", "민수"), ["characters"]) && eq(pair("ko-KR", "zh_TW", "민수"), ["characters"]),
    "characters: Korean into Chinese or Japanese (a language code with a region counts as its language)");
  check(eq(pair("ko", "en", "민수", "user"), []) && eq(pair("ja", "ko", "太郎", "agent"), []), "no reading / spelling check on an entry a person or an agent set");
  check(eq(F.nameRows({}), []) && eq(F.nameRows(project("ja", "en", [["x"]])), []), "no glossary: no rows");
  check(F.LIMITS.query === 200 && F.LIMITS.replacement === 500 && F.LIMITS.hits === 2000 && F.LIMITS.line === 2000 && F.LIMITS.names === 200 && F.LIMITS.name === 40
    && F.lineState({ keep: true, pending: true }) === "kept", "LIMITS as the contract gives them; a kept line is kept whatever else it is");
}

// ---------------------------------------------------------------- a 200-page project
{
  const words = ["harbour", "lantern", "ferry", "captain", "tide", "letter", "window", "bridge", "garden", "signal"];
  const pages = Array.from({ length: 200 }, (_, i) => Array.from({ length: 20 }, (_, k) => ({
    src: `みなと${i}の${k}ばん タロウ${(i + k) % 7 ? "" : "と花子"}`,
    tr: `Made-up line ${k} of page ${i}: the ${words[(i + k) % 10]} by the ${words[(i * 3 + k) % 10]}, said Taro${(i + k) % 7 ? "" : " to Hanako"}.` })));
  const gl = Object.fromEntries([["タロウ", "Taro"], ["花子", "Hanako"], ...Array.from({ length: 28 }, (_, n) => [`なまえ${n}`, `Name${n}`])]);
  const job = project("ja", "en", pages, { glossary: gl });
  const ms = (fn) => { fn(); const t = process.hrtime.bigint(); const r = fn(); return [r, Number(process.hrtime.bigint() - t) / 1e6]; };
  const [f1, t1] = ms(() => find(job, "harbour"));
  const [f2, t2] = ms(() => find(job, "\\b(ferry|tide)\\b", { regex: true, whole_word: true }));
  const [p1, t3] = ms(() => F.replacePlan(job, { query: "Taro" }, "Tarou"));
  const [n1, t4] = ms(() => F.namePlan(job, "タロウ", ["Taro"], "Tarou"));
  const [r1, t5] = ms(() => F.nameRows(job));
  console.log(`time 200 pages x 20 lines: plain ${t1.toFixed(1)} ms (${f1.total} hits), pattern ${t2.toFixed(1)} ms (${f2.total}), replacePlan ${t3.toFixed(1)} ms (${p1.lines} lines),`
    + ` namePlan ${t4.toFixed(1)} ms (${n1.lines}), nameRows ${t5.toFixed(1)} ms (${r1.length} rows)`);
  const all = find(job, "line");
  check(f1.total === 800 && f1.hits.length === 800 && !f1.truncated && f1.pages === 200 && all.total === 4000 && all.hits.length === 2000 && all.truncated,
    "200 pages: 800 hits all listed; of 4000 hits the first 2000 are listed, the total counts all");
  check(p1.lines === 4000 && n1.lines === 4000 && r1.length === 30 && r1[0].lines === 4000 && r1[1].lines > 500 && r1[0].differs === 0, "200 pages: every line planned, every name counted");
  check(Math.max(t1, t2, t3, t4, t5) < 200, `200 pages: each call under 200 ms (${[t1, t2, t3, t4, t5].map((t) => t.toFixed(0)).join(", ")})`);
}

console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }

// SPDX-License-Identifier: AGPL-3.0-only
// The browser extension as it lies in its folder (no browser needed): it asks for no more than it needs, every text is there in every
// language and fits the stores, nothing in it comes from elsewhere. How it works in a real browser: tests/ui_extension.js.
// Usage: node tests/test_extension.mjs
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const EXT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "extension"), read = (f) => fs.readFileSync(path.join(EXT, f), "utf8");
let pass = 0; const fails = [];
const check = (ok, what) => { if (ok) pass++; else { fails.push(what); console.log("FAIL:", what); } };
const same = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());

const m = JSON.parse(read("manifest.json")), files = fs.readdirSync(EXT, { recursive: true }).map(String).filter((f) => fs.statSync(path.join(EXT, f)).isFile());
check(m.manifest_version === 3 && same(m.permissions, ["menus", "activeTab", "scripting", "storage"]), "only the four small rights: " + m.permissions);
check(!m.host_permissions && same(m.optional_host_permissions, ["https://*/*", "http://*/*"]), "no website is asked for at installing");
check(m.content_scripts.length === 1 && m.content_scripts[0].matches.every((x) => x === "https://willtoon.com/*/tools/translate-comic-page*") && !m.content_scripts[0].all_frames, "a script of its own only on our free page");
check(!m.externally_connectable && !m.web_accessible_resources, "no website can talk to it or load a piece of it");
check(/default-src 'none'/.test(m.content_security_policy.extension_pages) && !/unsafe|\*/.test(m.content_security_policy.extension_pages), "strict rules for its own pages");
check(same(m.browser_specific_settings.gecko.data_collection_permissions.required, ["websiteContent"]), "what leaves the computer is declared");
for (const f of [...Object.values(m.icons), ...m.background.scripts, ...m.content_scripts[0].js, m.action.default_popup, "note.html"]) check(files.includes(f), "named and there: " + f);
for (const f of files.filter((x) => /\.(js|html|css)$/.test(x))) {
  const t = read(f); check(/SPDX-License-Identifier: AGPL-3\.0-only/.test(t.slice(0, 200)), f + ": licence line");
  check(!/\beval\(|new Function|innerHTML|outerHTML|insertAdjacentHTML|document\.write|importScripts\((?!"picture\.js"\))/.test(t), f + ": no code from a text");
  const far = (t.match(/https?:\/\/[a-z][\w.-]+/g) || []).filter((x) => x !== "https://willtoon.com"); check(!far.length, f + ": no other address " + far);
  if (/\.html$/.test(f)) check(!/<script(?![^>]*src=")|\son\w+=|style="/.test(t), f + ": no script or style inside the page");
}

// ---- the texts
const LANGS = ["de", "en", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh_CN", "zh_TW"], text = (l) => JSON.parse(read(`_locales/${l}/messages.json`)), en = text("en");
check(m.default_locale === "en" && same(fs.readdirSync(path.join(EXT, "_locales")), LANGS), "every language of our app, and no other");
const used = new Set(["name", "description", "sorryTitle", "sorryText", "bigTitle"]), code = files.filter((f) => /\.(js|json)$/.test(f) && !/_locales/.test(f)).map(read).join("\n");
for (const [, k] of code.matchAll(/(?:getMessage|say)\("(\w+)"/g)) used.add(k); for (const [, k] of code.matchAll(/__MSG_(\w+)__/g)) used.add(k);
for (const s of ["first", "ask", "no"]) for (const w of ["Title", "Text", "Button"]) used.add(s + w); for (const k of ["original", "english"]) if (code.includes(`"${k}"`)) used.add(k);
check(same(Object.keys(en), [...used].filter((k) => !k.startsWith("@@"))), "every text is used, and every used text is there: " + [...Object.keys(en).filter((k) => !used.has(k)), "|", ...[...used].filter((k) => !en[k])]);
for (const l of LANGS) {
  const t = text(l), v = Object.fromEntries(Object.entries(t).map(([k, x]) => [k, x.message])); check(same(Object.keys(t), Object.keys(en)), l + ": every text");
  check([...v.name].length <= 45 && /Willtoon/.test(v.name), `${l}: the name fits the stores (${[...v.name].length})`); check([...v.description].length <= 132, `${l}: the line under it fits the stores (${[...v.description].length})`);
  check([...v.menu].length <= 50, `${l}: the entry in the menu is short (${[...v.menu].length})`);
  check(/\$MENU\$/.test(v.how) && t.how.placeholders?.menu?.content === "$1" && /\$SITE\$/.test(v.askText) && t.askText.placeholders?.site?.content === "$1" && /\$SITE\$/.test(v.noText) && t.noText.placeholders?.site?.content === "$1", l + ": the places for the menu's words and the site's address");
  check(!Object.values(v).some((x) => !x.trim() || /[—–<>]|\.\.\.|\bAPI\b|encrypt|permission/i.test(x)), l + ": plain words"); if (l !== "en") check(Object.keys(v).every((k) => v[k] !== en[k].message), l + ": nothing left in English");
}

// ---- the same for Chrome and Edge: the zips their stores get
{ const to = fs.mkdtempSync(path.join(process.env.TMPDIR || os.tmpdir(), "wx-")), pack = (store) => { execFileSync("python3", [path.join(EXT, "..", "tools", "make_extension.py"), "--out", to, "--for", store], { stdio: "ignore" }); const zip = path.join(to, fs.readdirSync(to).find((f) => f.endsWith(`-${store}.zip`))), dir = path.join(to, store); execFileSync("python3", ["-m", "zipfile", "-e", zip, dir]); return dir; };
  const list = (d) => fs.readdirSync(d, { recursive: true }).map(String).filter((f) => fs.statSync(path.join(d, f)).isFile()), at = (d, f) => fs.readFileSync(path.join(d, f));
  const fox = pack("firefox"), c = pack("chrome"), M = JSON.parse(at(c, "manifest.json"));
  check(same(list(fox), files) && files.every((f) => at(fox, f).equals(at(EXT, f))), "for Firefox: the folder as it is");
  check(same(M.permissions, ["contextMenus", "activeTab", "scripting", "storage"]) && M.background.service_worker === "background.js" && !M.background.scripts && !M.browser_specific_settings && Number(M.minimum_chrome_version) >= 116, "for Chrome: its own names of the same rights");
  const rest = ({ permissions, background, browser_specific_settings, minimum_chrome_version, ...x }) => JSON.stringify(x); check(rest(M) === rest(m), "... and nothing else differs in the manifest: no website asked for at installing, the same one page of ours");
  check(files.filter((f) => !/^(manifest\.json|_locales\/)/.test(f)).every((f) => at(c, f).equals(at(EXT, f))), "... the very same scripts and pages");
  check(same(fs.readdirSync(path.join(c, "_locales")), [...LANGS.filter((l) => l !== "pt"), "pt_BR", "pt_PT"]), "... every language, under the names Chrome has for them"); const quote = (x) => /[“„«「]\s?([^“”„«»「」]+?)\s?[”“»」]/.exec(x)[1];
  for (const l of fs.readdirSync(path.join(c, "_locales"))) { const a = JSON.parse(at(c, `_locales/${l}/messages.json`)), b = text(l.replace(/^pt_.*/, "pt")), qa = quote(a.askText.message), qb = quote(b.askText.message);
    check(qa !== qb && a.askText.message.replace(qa, qb) === b.askText.message && Object.keys(b).every((k) => k === "askText" || a[k].message === b[k].message), `${l}: only the words of the browser's own question differ (${qa})`); }
  const e = pack("edge"), words = (d, l) => quote(JSON.parse(at(d, `_locales/${l}/messages.json`)).askText.message), other = fs.readdirSync(path.join(e, "_locales")).filter((l) => words(e, l) !== words(c, l));
  check(same(list(e), list(c)) && list(c).every((f) => String(at(e, f)) === String(at(c, f)) || (/^_locales\//.test(f) && String(at(c, f)).replace(words(c, f.split(path.sep)[1]), () => words(e, f.split(path.sep)[1])) === String(at(e, f)))) && other.length === 11, `for Edge: the one for Chrome, only Edge's own words of the question where they differ (${other})`);
  fs.rmSync(to, { recursive: true, force: true }); }

// ---- what is a picture, and what only says so
const box = vm.createContext({ Uint8Array, atob, Blob, String, URL }); vm.runInContext(read("picture.js"), box); const P = vm.runInContext("wtPicture", box), b = (...x) => new Uint8Array(x.flatMap((y) => (typeof y === "string" ? [...y].map((c) => c.charCodeAt(0)) : y)));
for (const [bytes, type] of [[b(0x89, "PNG\r\n\x1a\n", 0, 0, 0, 0), "image/png"], [b(0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0), "image/jpeg"], [b("GIF89a", 0, 0, 0, 0, 0, 0), "image/gif"], [b("RIFF", 0, 0, 0, 0, "WEBPVP8 "), "image/webp"], [b(0, 0, 0, 28, "ftypavif", 0, 0, 0, 0), "image/avif"],
  [b("<!doctype html><script>"), ""], [b("<svg xmlns='http://www.w3.org/2000/svg'>"), ""], [b("RIFF", 0, 0, 0, 0, "WAVEfmt "), ""], [b(0, 0, 0, 28, "ftypisom", 0, 0, 0, 0), ""], [b("%PDF-1.7 ....."), ""], [b(), ""]]) {
  check(P.kind(bytes) === type, `the first bytes tell: ${type || "no picture"} (${P.kind(bytes)})`);
  const as = (t) => `data:${t};base64,${Buffer.from(bytes).toString("base64")}`; check(!!P.unpack(as(type || "image/png")) === !!type, `... and only a true picture is handed on (${type || "none"})`); if (type) check(!P.unpack(as(type === "image/png" ? "image/gif" : "image/png")) && !P.unpack(as("text/html")), "... under its true name"); }
for (const x of [null, undefined, 5, {}, "", "data:image/png,abc", "data:image/png;base64,%%%", "https://willtoon.com/a.png"]) check(P.unpack(x) === null, "no picture: " + JSON.stringify(x));

// ---- where it comes from: one website by its plain name, or none
for (const [src, at] of [["http://pics.test/a.png", "http://pics.test/*"], ["https://PICS.Test:8443/a/b.png?x=*#*", "https://pics.test/*"], ["https://my_pics-1.pics.test/*/a.png", "https://my_pics-1.pics.test/*"], ["http://127.0.0.1:80/a.png", "http://127.0.0.1/*"],
  ["http://[::1]/a.png", "http://[::1]/*"], ["https://b\u00fccher.test/a.png", "https://xn--bcher-kva.test/*"], ["https://who:why@pics.test/a.png", "https://pics.test/*"]]) check(P.place(src)?.at === at && P.place(src).host === at.split("/")[2], `the browser is asked for ${at} (${P.place(src)?.at})`);
for (const src of ["http://*/x.png", "https://*/x.png", "http://*.pics.test/x.png", "http://pics.*/x.png", "http://p*s.test/x.png", "http://%2A/x.png", "http://%2a.pics.test/x.png", "http://\uff0a/x.png", "http://*:8080/x.png", "http://a@*/x.png", "http://pics.test./x.png", "http://pics..test/x.png", "http://a,b.test/x.png", "http://a;b/x.png",
  "http://(a)/x.png", "http://{a}/x.png", "http://a+b/x.png", "http://a$b/x.png", "http://~/x.png", "http://a&b/x.png", "http://a=b/x.png", "http://a!/x.png", "http://a'b/x.png", "http://", "http:///", "//pics.test/x.png", "ftp://pics.test/x.png", "file:///x.png", "data:image/png;base64,AAAA", "blob:https://pics.test/1", "javascript:1", "*://*/*", "<all_urls>", "", undefined, null])
  check(P.place(src) === null, "no question for: " + src);
{ const a = "data:image/png;base64," + "QUJD".repeat(5000), c = a.slice(0, 9000) + "R" + a.slice(9001); let many = 0; for (let i = 30; i < a.length; i += 7) many += P.print(a.slice(0, i) + "#".repeat(60) + a.slice(i + 60)) !== P.print(a);
  check(P.print(a) === P.print(String(a)) && P.print(a) !== P.print(a + "Q") && P.print(a).length < 1200 && many === Math.ceil((a.length - 30) / 7) && !P.print(undefined) && !P.print("") && c.length === a.length, "a picture is known again by its size and a thousand places in it"); }
for (const [w, h] of [[300, 420], [800, 32000], [6000, 6000], [9000, 9000], [20000, 20000], [1, 1e6], [1e6, 40], [65535, 65535]]) { const k = P.fit(w, h), a = Math.floor(w * k), c = Math.floor(h * k); check(a * c <= 40e6 && a <= 32000 && c <= 32000 && (k === 1) === (w * h <= 40e6 && Math.max(w, h) <= 32000), `drawn anew: ${w} x ${h} as ${a} x ${c}`); }

console.log(`${pass}/${pass + fails.length} passed`); process.exit(fails.length ? 1 : 0);

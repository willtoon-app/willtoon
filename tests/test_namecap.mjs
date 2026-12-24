// SPDX-License-Identifier: AGPL-3.0-only
// web/namecap.js under Node: every case of tests/vectors/name_cap.json (the cases transapp/namecap.py passes too, in
// tests/test_namecap.py): the cleaning, the clusters (Intl.Segmenter), the width units, the cap, the cut at a word boundary,
// and the room left a typed name shows. Every name is made up.
// Usage: node tests/test_namecap.mjs        (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const NC = createRequire(import.meta.url)(path.join(REPO, "web", "namecap.js"));
const V = JSON.parse(fs.readFileSync(path.join(REPO, "tests", "vectors", "name_cap.json"), "utf8"));

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };

check(NC.UNITS === V.units && NC.BYTES === V.bytes, `the page's cap = the cases' cap (${NC.UNITS} units, ${NC.BYTES} bytes)`);
check(typeof Intl.Segmenter === "function", "Intl.Segmenter is there (the clusters come from it)");
for (const c of V.cases) {
  const clean = NC.clean(c.in), units = NC.units(clean), n = NC.clusters(clean).length, fits = NC.fits(clean);
  check(clean === c.clean && units === c.units && n === c.clusters && fits === c.fits,
    `${c.what}: ${units} units in ${n} clusters, ${fits ? "fits" : "over the cap"}`
    + (clean === c.clean ? "" : " (cleaned differently)") + (units === c.units && n === c.clusters ? "" : ` (want ${c.units} in ${c.clusters})`));
}
for (const c of V.cuts) {
  const got = NC.cut(c.in);
  check(got === c.out && NC.fits(got), `cut: ${c.what} (${got.length} code units${got === c.out ? "" : `, want ${c.out.length}`})`);
}
// the room a typed name leaves: counted like the cap
check(NC.room("") === NC.UNITS && NC.room("a".repeat(98)) === 2 && NC.room(String.fromCharCode(0xac00).repeat(51)) === -2,
  "room left: 100 for an empty box, 2 after 98 letters, 2 over after 51 Hangul");
check(NC.room("a" + String.fromCharCode(0x301).repeat(300)) <= NC.room("a") - 50, "room left counts the bytes too (a letter with 300 accents)");

console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }

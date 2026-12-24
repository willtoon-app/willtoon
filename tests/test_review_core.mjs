// SPDX-License-Identifier: AGPL-3.0-only
// mcp/review_core.mjs (the review picture of the agent's lettering): reviewRect (the union of a line's boxes,
// grown, kept on the page, whole pixels, the boxes that are not boxes left out), reviewSheet (parts side by side, the
// grey gap and fill, each part's own pixels, the corner marks mapped by each part's own rectangle and scale, kept inside
// their panel, RGBA kept, the refusals) and scaleOf. Made-up pictures only.
// Usage: node tests/test_review_core.mjs        (prints n/n passed; exit code 1 on a failure)
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const R = await import(pathToFileURL(path.join(REPO, "mcp", "review_core.mjs")).href);

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const MAG = [255, 0, 255, 255], WHITE = [255, 255, 255, 255], GREY = [128, 128, 128, 255];
function part(width, height, rgba, rect) {
  const data = new Uint8Array(width * height * 4);
  for (let i = 0; i < data.length; i += 4) data.set(rgba, i);
  return { width, height, data, rect };
}
const px = (p, x, y) => Array.from(p.data.subarray((y * p.width + x) * 4, (y * p.width + x) * 4 + 4));
const count = (p, rgba, x0 = 0, x1 = p.width) => { let n = 0; for (let y = 0; y < p.height; y++) for (let x = x0; x < x1; x++) if (eq(px(p, x, y), rgba)) n++; return n; };

// ---- reviewRect
check(eq(R.reviewRect([[100, 100, 200, 150]], 800, 1100), [60, 60, 240, 190]), "one box: grown by 40 % of its longer side (40 px)");
check(eq(R.reviewRect([[100, 100, 120, 110]], 800, 1100), [68, 68, 152, 142]), "a small box: grown by at least 32 px");
check(eq(R.reviewRect([[100, 100, 200, 150], null, [150, 120, 260, 180], "x", [1, 2, 3]], 800, 1100), [36, 36, 324, 244]),
  "the union of the boxes; null and non-boxes left out");
check(eq(R.reviewRect([[10, 1000, 790, 1090]], 800, 1100), [0, 688, 800, 1100]), "kept on the page at every side");
check(eq(R.reviewRect([[100.4, 100.6, 199.2, 150.1]], null, null), [60, 61, 239, 190]), "whole pixels outwards; a page size not known: kept at ≥ 0 only");
check(R.reviewRect([], 800, 1100) === null && R.reviewRect([[5, 5, 5, 9]], 800, 1100) === null && R.reviewRect(null, 800, 1100) === null,
  "no box (or an empty one): null");

// ---- reviewSheet: two parts of the same rectangle, scale 2
{
  const a = part(200, 100, [10, 20, 30, 255], [100, 100, 200, 150]), b = part(200, 100, [200, 210, 220, 255], [100, 100, 200, 150]);
  const s = R.reviewSheet([a, b], [[120, 110, 180, 140]]);
  check(s.width === 200 + R.REVIEW.gap + 200 && s.height === 100 && s.data.length === s.width * s.height * 4, `the sheet's size (${s.width} × ${s.height})`);
  check(eq(px(s, 100, 50), [10, 20, 30, 255]) && eq(px(s, 206 + 100, 50), [200, 210, 220, 255]) && eq(px(s, 203, 50), GREY),
    "each part's own pixels; the grey gap");
  // the box (120, 110)-(180, 140) is (40, 20)-(160, 80) in a panel; corner squares 1 px outside: (37..38, 17..18) and
  // (161..162, 81..82)
  check(eq(px(s, 38, 18), MAG) && eq(px(s, 161, 81), MAG) && eq(px(s, 206 + 38, 18), MAG) && eq(px(s, 206 + 161, 81), MAG),
    "the corner marks at the box's corners, in both panels, by each part's own mapping");
  check(eq(px(s, 36, 16), WHITE) && eq(px(s, 39, 19), WHITE) && eq(px(s, 40, 20), [10, 20, 30, 255]) && eq(px(s, 40, 50), [10, 20, 30, 255])
    && eq(px(s, 159, 79), [10, 20, 30, 255]) && eq(px(s, 100, 50), [10, 20, 30, 255]),
    "a white line round the marks, outside the box; the box's own pixels untouched up to its edge");
  check(count(s, MAG, 0, 200) === count(s, MAG, 206, 406) && count(s, MAG, 0, 200) > 0, "the same marks in both panels");
}

// ---- reviewSheet: unequal parts, a mark at the edge, RGBA kept
{
  const a = part(100, 80, [0, 0, 0, 0], [0, 0, 100, 80]), b = part(50, 40, [50, 60, 70, 128], [0, 0, 100, 80]);
  const s = R.reviewSheet([a, b], [[0, 0, 30, 20]]);
  check(s.width === 100 + R.REVIEW.gap + 50 && s.height === 80 && eq(px(s, 106 + 10, 60), GREY) && eq(px(s, 106 + 10, 30), [50, 60, 70, 128])
    && eq(px(s, 50, 50), [0, 0, 0, 0]), "a shorter part: filled grey below it; transparent and half-transparent pixels kept");
  // the box at the page's corner: its marks outside it would fall off the panel; nothing spills into the gap or the next panel
  check(count(s, MAG, 100, 106) === 0 && count(s, WHITE, 100, 106) === 0 && eq(px(s, 0, 0), MAG) === false && count(s, MAG, 0, 100) > 0,
    "a mark at the panel's edge is cut there (nothing in the gap)");
  // the second part is half the scale: its marks are at half the place
  // in the half-size part the box is (0, 0)-(15, 10): its right corners' marks start at x 16
  check(eq(px(s, 106 + 16, 2), MAG) && eq(px(s, 106 + 16, 11), MAG) && eq(px(s, 106 + 14, 5), [50, 60, 70, 128]), "the half-size part's marks at its own scale");
  check(R.scaleOf(a) === 1 && R.scaleOf(b) === 0.5, "scaleOf: the part's px per page px");
}

// ---- refusals
{
  const bad = (f) => { try { f(); return false; } catch (e) { return true; } };
  check(bad(() => R.reviewSheet([], [])) && bad(() => R.reviewSheet([{ width: 2, height: 2, data: new Uint8Array(3), rect: [0, 0, 2, 2] }], []))
    && bad(() => R.reviewSheet([{ width: 2, height: 2, data: new Uint8Array(16) }], [])), "no part, short pixels, no rectangle: refused");
  const s = R.reviewSheet([part(10, 10, [1, 2, 3, 255], [0, 0, 10, 10])], [null, [1, 2], "x"]);
  check(s.width === 10 && count(s, MAG) === 0, "marks that are not boxes are left out");
}

console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) process.exit(1);

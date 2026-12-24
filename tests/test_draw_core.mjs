// SPDX-License-Identifier: AGPL-3.0-only
// mcp/draw_core.mjs under Node: bucket fill (closed box, gap tolerance, colour edges, letters in a balloon, leaks), the
// area list, brush, eraser, frame shapes, the flattened page, PNG read / write, refused inputs, timings on page-sized
// pictures, and a hash of a fixed scene (also re-made in Chromium when Playwright is installed in ~/node_modules).
// Every test picture is drawn here. Optional: PNG files written by Pillow (the Python in TRANSAPP_PYTHON).
// Usage: node tests/test_draw_core.mjs        (prints n/n passed; exit code 1 on a failure)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const CORE = path.join(REPO, "mcp", "draw_core.mjs");
const D = await import(pathToFileURL(CORE).href);
const SCENE_HASH = "34f3b637";   // the fixed scene's hash; the same in every engine

let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } return ok; };
const note = (msg) => console.log("note:", msg);
const codeOf = (fn) => { try { fn(); return null; } catch (e) { return e instanceof D.DrawError ? e.code : "other: " + e.message; } };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---------------------------------------------------------------- drawing test pictures
function picture(w, h, rgb = [255, 255, 255]) {
  const p = D.newLayer(w, h);
  for (let i = 0; i < w * h * 4; i += 4) { p.data[i] = rgb[0]; p.data[i + 1] = rgb[1]; p.data[i + 2] = rgb[2]; p.data[i + 3] = 255; }
  return p;
}
function rect(p, x0, y0, x1, y1, rgb) {   // x1, y1 one past the end
  for (let y = Math.max(0, y0); y < Math.min(p.height, y1); y++) {
    for (let x = Math.max(0, x0); x < Math.min(p.width, x1); x++) {
      const j = (y * p.width + x) * 4; p.data[j] = rgb[0]; p.data[j + 1] = rgb[1]; p.data[j + 2] = rgb[2]; p.data[j + 3] = 255;
    }
  }
}
function box(p, x0, y0, x1, y1, t, rgb = [0, 0, 0]) {   // outline t px thick, inside the rectangle
  rect(p, x0, y0, x1, y0 + t, rgb); rect(p, x0, y1 - t, x1, y1, rgb); rect(p, x0, y0, x0 + t, y1, rgb); rect(p, x1 - t, y0, x1, y1, rgb);
}
function letters(p, list) {   // letter strokes, smoothed edges: a light 225 ring, a grey 128 ring, the black core
  for (const [x0, y0, x1, y1] of list) rect(p, x0 - 2, y0 - 2, x1 + 2, y1 + 2, [225, 225, 225]);
  for (const [x0, y0, x1, y1] of list) rect(p, x0 - 1, y0 - 1, x1 + 1, y1 + 1, [128, 128, 128]);
  for (const [x0, y0, x1, y1] of list) rect(p, x0, y0, x1, y1, [0, 0, 0]);
}
const px = (p, x, y) => Array.from(p.data.subarray((y * p.width + x) * 4, (y * p.width + x) * 4 + 4));
const at = (r, w, x, y) => r.mask[y * w + x];

// ---------------------------------------------------------------- bucket fill
{
  const w = 200, h = 200, p = picture(w, h); box(p, 50, 50, 150, 150, 3);
  const r = D.fillAt(p.data, w, h, 100, 100, { gap: 2 });
  let inner = true; for (let y = 53; y < 147; y++) for (let x = 53; x < 147; x++) if (at(r, w, x, y) !== 255) inner = false;
  check(inner && at(r, w, 52, 100) === 255 && at(r, w, 51, 100) === 0 && at(r, w, 50, 100) === 0 && at(r, w, 20, 20) === 0
    && r.area === 96 * 96 && eq(r.bbox, [52, 52, 148, 148]) && r.leaked === false && r.gap === 2,
    `closed box: the inside and the line's inner pixel are filled, nothing outside (area ${r.area}, bbox ${r.bbox})`);
}
{
  const w = 200, h = 200, p = picture(w, h); box(p, 50, 50, 150, 150, 3); rect(p, 147, 99, 150, 102, [255, 255, 255]);   // 3 px gap
  const r0 = D.fillAt(p.data, w, h, 100, 100, { gap: 0 }), r1 = D.fillAt(p.data, w, h, 100, 100, { gap: 1 });
  const r2 = D.fillAt(p.data, w, h, 100, 100, { gap: 2 });
  check(r0.leaked && at(r0, w, 20, 20) === 255 && r1.leaked, "box with a 3 px gap: leaks at gap 0 and gap 1");
  check(!r2.leaked && at(r2, w, 20, 20) === 0 && at(r2, w, 148, 100) === 0 && at(r2, w, 146, 100) === 255 && r2.area === 96 * 96 - 3,
    `box with a 3 px gap: held at gap 2 (area ${r2.area})`);
}
{
  const w = 200, h = 200, p = picture(w, h, [150, 140, 170]); rect(p, 60, 60, 140, 140, [200, 110, 110]);
  const r = D.fillAt(p.data, w, h, 100, 100, { tol: 32 }), r64 = D.fillAt(p.data, w, h, 100, 100, { tol: 64 });
  check(r.area === 82 * 82 && eq(r.bbox, [59, 59, 141, 141]) && !r.leaked && at(r, w, 58, 100) === 0,
    `colour area bounded by a colour edge (no dark line) at tol 32 (area ${r.area})`);
  check(r64.leaked && r64.area === w * h, "the same edge is crossed at tol 64 (difference 60)");
}
{
  const w = 400, h = 300, p = picture(w, h); box(p, 20, 20, 280, 180, 3);   // the balloon under 60 % of the page
  letters(p, [[60, 60, 90, 63], [73, 63, 76, 110], [110, 60, 113, 110], [113, 107, 140, 110], [160, 60, 163, 110], [200, 80, 240, 83]]);
  const r = D.fillAt(p.data, w, h, 40, 150, { gap: 2 });
  let coreOut = true, lightIn = true;
  for (let y = 23; y < 177; y++) {
    for (let x = 23; x < 277; x++) {
      const v = p.data[(y * w + x) * 4], m = at(r, w, x, y);
      if (v === 0 && m !== 0) coreOut = false;
      if (v !== 0 && m !== 255) lightIn = false;
    }
  }
  check(coreOut && lightIn && !r.leaked, "letters in a balloon: their black cores stay unfilled, no light or grey rim stays around them");
}
{
  const w = 200, h = 200, p = picture(w, h); rect(p, 40, 100, 160, 103, [0, 0, 0]);
  const r = D.fillAt(p.data, w, h, 10, 10);
  check(r.leaked && r.area > 0.6 * w * h, "open page: leaked is true");
  const s = picture(60, 60); box(s, 0, 0, 60, 30, 2);   // a box on the page's edge: two sides of the page, not leaked by share
  const rs = D.fillAt(s.data, 60, 60, 30, 15);
  check(!rs.leaked, "an enclosed box touching the page edge with its line only is not leaked");
}
{   // seed in a strip narrower than the gap allows: the gap is lowered
  const w = 100, h = 100, p = picture(w, h); box(p, 10, 10, 90, 90, 2); rect(p, 12, 40, 88, 42, [0, 0, 0]); rect(p, 12, 45, 88, 47, [0, 0, 0]);
  const r = D.fillAt(p.data, w, h, 50, 43, { gap: 2 });
  check(r.gap === 1 && eq(r.bbox, [11, 41, 89, 46]), `seed in a 3 px strip at gap 2: filled with gap ${r.gap}, the strip only (bbox ${r.bbox})`);
}

// ---------------------------------------------------------------- area list
{
  const w = 400, h = 300, p = picture(w, h);
  box(p, 220, 20, 380, 120, 3);                          // A (top right)
  box(p, 20, 20, 150, 120, 3); rect(p, 23, 23, 147, 117, [200, 110, 110]);   // D (top left, red inside)
  box(p, 20, 150, 200, 280, 3);                          // B (bottom left)
  box(p, 300, 200, 320, 220, 3);                         // C (small)
  const a = D.listAreas(p.data, w, h);
  check(a.length === 3 && a.map((o) => o.bbox[0]).join() === "22,222,22" && a.map((o) => o.n).join() === "1,2,3"
    && a[0].color === "#c86e6e" && a[1].color === "#ffffff",
    `listAreas: 3 enclosed areas in reading order (top to bottom, left to right), colours ${a.map((o) => o.color)}`);
  let inside = true;
  for (const o of a) {
    const [x, y] = o.inside, b = o.bbox;
    const f = D.fillAt(p.data, w, h, x, y);
    if (!(x >= b[0] && x < b[2] && y >= b[1] && y < b[3]) || f.area !== o.area || !eq(f.bbox, b) || f.mask[y * w + x] !== 255) inside = false;
  }
  check(inside, "listAreas: each inside point lies in its area and fillAt there gives that very area");
  const small = D.listAreas(p.data, w, h, { min_area: 100 });
  check(small.length === 4 && small[3].bbox[0] === 302 && D.listAreas(p.data, w, h, { min_area: 100, max: 2 }).length === 2,
    "listAreas: min_area lets the small box in (last in order); max keeps that many");
  const open = D.listAreas(p.data, w, h, { include_open: true });
  check(open.length === 4 && open.filter((o) => o.leaked).length === 1, "listAreas: the open background only with include_open, marked leaked");
}

// ---------------------------------------------------------------- brush, eraser, frames
{
  const L = D.newLayer(200, 100);
  const box1 = D.stroke(L, [[50, 50], [150, 50]], { size: 20, color: "#ff0000" });
  check(eq(px(L, 100, 50), [255, 0, 0, 255]) && px(L, 100, 45)[3] === 255 && px(L, 100, 40)[3] === 128 && px(L, 100, 60)[3] === 128
    && px(L, 100, 35)[3] === 0 && px(L, 158, 50)[3] === 255 && px(L, 165, 50)[3] === 0 && px(L, 158, 58)[3] === 0,
    "stroke: full inside, half-covered edge pixels at 128, round ends, nothing outside");
  check(Array.isArray(box1) && box1[0] <= 40 && box1[2] >= 161 && box1[1] <= 40 && box1[3] >= 61, `stroke: touched box ${box1}`);
  const L2 = D.newLayer(200, 100);
  D.stroke(L2, [[50, 50], [150, 50], [50, 50]], { size: 20, color: "#ff0000" });
  check(eq(L2.data, L.data), "stroke: going over the same place again does not darken twice");
  const L3 = D.newLayer(200, 200);
  D.stroke(L3, [[20, 20], [180, 150]], { size: 9, color: "#00ff00" });
  let partial = 0, full = 0; for (let i = 3; i < L3.data.length; i += 4) { if (L3.data[i] === 255) full++; else if (L3.data[i] > 0) partial++; }
  check(partial > 150 && full > 1000, `stroke: a slanted stroke has smooth edges (${partial} partly covered px, ${full} full)`);
  const dot = D.newLayer(10, 10); D.stroke(dot, [[5, 5]], { size: 1, color: "#000000" });
  check(px(dot, 5, 5)[3] === 191 && px(dot, 4, 5)[3] === 0, `stroke: one point of size 1 is a dot (alpha ${px(dot, 5, 5)[3]})`);
}
{
  const mul = D.newLayer(200, 100), top = D.newLayer(200, 100);
  const all = new Uint8Array(200 * 100).fill(255);
  D.paintMask(mul, all, "#336699"); D.paintMask(top, all, "#ffffff");
  const b = D.eraseStroke([mul, null, top], [[100, 50]], { size: 30 });
  check(px(mul, 100, 50)[3] === 0 && px(top, 100, 50)[3] === 0 && eq(px(mul, 100, 50), [0, 0, 0, 0])
    && eq(px(mul, 100, 75), [0x33, 0x66, 0x99, 255]) && px(top, 100, 35)[3] === 127 && px(mul, 100, 35)[3] === 127 && eq(b, [85, 35, 116, 66]),
    `eraseStroke: both layers transparent along it, half at the edge, untouched elsewhere (box ${b})`);
  const half = new Uint8Array(200 * 100).fill(128), L = D.newLayer(200, 100);
  const n = D.paintMask(L, half, "#ff0000");
  check(n === 20000 && eq(px(L, 0, 0), [255, 0, 0, 128]), "paintMask: coverage 128 gives alpha 128");
}
{
  const f = { id: 1, panel: null, pts: [[20, 20], [80, 20], [80, 80], [20, 80]], width: 4, color: "#000000",
    cover: [[30, 30], [90, 30], [90, 90], [30, 90]], cover_width: 6 };
  const L = D.renderFrames(120, 120, [f]);
  check(eq(px(L, 90, 60), [255, 255, 255, 255]) && eq(px(L, 60, 90), [255, 255, 255, 255]), "renderFrames: the old border is covered with paper white");
  check(eq(px(L, 20, 50), [0, 0, 0, 255]) && eq(px(L, 80, 30), [0, 0, 0, 255]) && eq(px(L, 50, 80), [0, 0, 0, 255]),
    "renderFrames: the new line is drawn over the cover band");
  check(eq(px(L, 19, 19), [0, 0, 0, 255]) && eq(px(L, 18, 18), [0, 0, 0, 64]) && px(L, 17, 17)[3] === 0 && px(L, 22, 50)[3] === 128
    && px(L, 50, 50)[3] === 0, "renderFrames: square (mitred) corners (outer corner pixel a quarter covered), smooth edges, transparent elsewhere");
  const slant = D.renderFrames(200, 200, [{ id: 2, pts: [[30, 20], [180, 40], [150, 180], [10, 170]], width: 9, color: "#123456" }]);
  check(eq(px(slant, 100, 100), [0, 0, 0, 0]) && px(slant, 30, 20)[3] === 255 && px(slant, 30, 20)[2] === 0x56,
    "renderFrames: a slanted four-corner shape, no cover");
  const nf = D.normFrame({ id: 3, pts: [[0, 0], [10, 0], [10, 0], [10, 10], [0, 0]], width: 2.03 });
  check(eq(nf, { id: 3, panel: null, pts: [[0, 0], [10, 0], [10, 10]], width: 2, color: "#000000", cover: null, cover_width: 4 }),
    "normFrame: repeated corners dropped, defaults filled, width to 1/16 px");
}

// ---------------------------------------------------------------- the flattened page
{
  const page = picture(5, 1, [200, 100, 50]), mul = D.newLayer(5, 1), top = D.newLayer(5, 1), frames = D.newLayer(5, 1);
  const put = (L, x, v) => L.data.set(v, x * 4);
  put(mul, 0, [128, 255, 0, 255]); put(top, 1, [0, 0, 255, 255]); put(top, 2, [0, 0, 255, 51]);
  put(mul, 3, [128, 128, 128, 255]); put(top, 3, [255, 255, 255, 51]); put(frames, 3, [0, 0, 0, 255]);
  put(mul, 4, [0, 0, 0, 128]); put(frames, 4, [0, 255, 0, 128]);
  const c = D.composite(page, { mul, top, frames }), got = [0, 1, 2, 3, 4].map((x) => px(c, x, 0));
  check(eq(got, [[100, 100, 0, 255], [0, 0, 255, 255], [160, 80, 91, 255], [0, 0, 0, 255], [50, 153, 12, 255]]),
    `composite: page x mul, then top, then frames (${JSON.stringify(got)})`);
  check(eq(Array.from(D.composite(page).data), Array.from(page.data)) && eq(Array.from(D.composite(page, { mul: null }).data), Array.from(page.data)),
    "composite: no layers = the page");
}

// ---------------------------------------------------------------- PNG
{
  const L = D.newLayer(37, 23);
  let s = 12345; for (let i = 0; i < L.data.length; i++) { s = (Math.imul(s, 1103515245) + 12345) >>> 0; L.data[i] = s >>> 24; }
  for (let i = 3; i < 400; i += 4) L.data[i] = 0;
  const png = D.encodePNG(L), back = D.decodePNG(png);
  check(back.width === 37 && back.height === 23 && eq(Array.from(back.data), Array.from(L.data)), `PNG: RGBA round trip (${png.length} bytes)`);
  const big = D.newLayer(800, 1200); D.stroke(big, [[10, 10], [790, 1190]], { size: 40, color: "#ff8800" });
  const bp = D.encodePNG(big);
  check(eq(Array.from(D.decodePNG(bp.buffer.slice(bp.byteOffset, bp.byteOffset + bp.byteLength)).data), Array.from(big.data)) && bp.length < 60000,
    `PNG: a mostly empty 800 x 1200 layer round trip from an ArrayBuffer (${bp.length} bytes)`);
  const broken = png.slice(); broken[40] ^= 1;
  check(codeOf(() => D.decodePNG(broken)) === "bad_png" && codeOf(() => D.decodePNG(new Uint8Array([1, 2, 3]))) === "bad_png"
    && codeOf(() => D.decodePNG(png.slice(0, png.length - 20))) === "bad_png", "PNG: a damaged, cut or non-PNG file is refused");

  const py = process.env.TRANSAPP_PYTHON;
  const tmpBase = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
  if (!py || !fs.existsSync(py)) note("PNG files from Pillow skipped (TRANSAPP_PYTHON not set; source the test environment)");
  else {
    fs.mkdirSync(tmpBase, { recursive: true });
    const dir = fs.mkdtempSync(path.join(tmpBase, "draw_core_"));
    const ours = path.join(dir, "ours.png"); fs.writeFileSync(ours, png);
    const PY = [
      "import sys, os, json",
      "from PIL import Image",
      "d = sys.argv[1]; out = {}",
      "def save(name, im, **kw):",
      "    p = os.path.join(d, name); im.save(p, **kw)",
      "    out[name] = Image.open(p).convert('RGBA').tobytes().hex()",
      "rgb = Image.new('RGB', (5, 3)); rgb.putdata([(i * 50 % 256, i * 30 % 256, 255 - i * 17) for i in range(15)]); save('rgb.png', rgb)",
      "g = Image.new('L', (6, 2)); g.putdata([i * 40 % 256 for i in range(12)]); save('grey.png', g)",
      "b1 = Image.new('1', (9, 2)); b1.putdata([255 if i % 3 else 0 for i in range(18)]); save('grey1.png', b1)",
      "p = Image.new('P', (7, 3)); p.putpalette([255, 0, 0, 0, 255, 0, 0, 0, 255]); p.putdata([i % 3 for i in range(21)]); save('pal.png', p)",
      "p2 = Image.new('P', (8, 4)); p2.putpalette([v for k in range(40) for v in (k * 6, 255 - k * 6, k * 37 % 256)])",
      "p2.putdata([i % 40 for i in range(32)]); save('pal_trns.png', p2, transparency=bytes([0, 128] + [255] * 38))",
      "la = Image.new('LA', (4, 2)); la.putdata([(i * 30, 255 - i * 20) for i in range(8)]); save('grey_alpha.png', la)",
      "out['ours'] = Image.open(sys.argv[2]).convert('RGBA').tobytes().hex()",
      "print(json.dumps(out))",
    ].join("\n");
    const r = spawnSync(py, ["-c", PY, dir, ours], { encoding: "utf8" });
    if (r.status !== 0 && /No module named/.test(r.stderr || "")) note("PNG files from Pillow skipped (Pillow is not installed)");
    else if (r.status !== 0) check(false, "Pillow set-up ran: " + (r.stderr || "").trim().split("\n").pop());
    else {
      const want = JSON.parse(r.stdout.trim().split("\n").pop());
      for (const name of ["rgb.png", "grey.png", "grey1.png", "pal.png", "pal_trns.png", "grey_alpha.png"]) {
        const got = D.decodePNG(fs.readFileSync(path.join(dir, name)));
        const f = fs.readFileSync(path.join(dir, name));
        check(Buffer.from(got.data).toString("hex") === want[name], `PNG: ${name} written by Pillow (colour type ${f[25]}, bit depth ${f[24]}) reads as Pillow reads it`);
      }
      check(Buffer.from(L.data).toString("hex") === want.ours, "PNG: Pillow reads our PNG as the same RGBA");
    }
    for (const f of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, f));
    fs.rmdirSync(dir);
  }
}

// ---------------------------------------------------------------- a panel's border measured (measureBorder)
{
  const p = picture(240, 200);
  box(p, 20, 20, 180, 140, 6);   // panel box [20, 20, 180, 140], a 6 px black border inside it
  const m = D.measureBorder(p, [20, 20, 180, 140]);
  check(m.found && m.width === 6 && m.color === "#000000" && eq(m.pts, [[22.5, 22.5], [176.5, 22.5], [176.5, 136.5], [22.5, 136.5]]),
    `measureBorder: a 6 px black border -> width 6, #000000, corners on the line's middle (${JSON.stringify(m.pts)})`);
  // a box a little off the drawn border, a grey 3 px border, a dark dot inside the panel that is not border
  const g = picture(240, 200);
  box(g, 30, 26, 190, 150, 3, [60, 70, 80]);
  rect(g, 100, 80, 104, 84, [0, 0, 0]);
  const n = D.measureBorder(g, [26, 22, 194, 154]);
  check(n.found && n.width === 3 && n.color === "#3c4650" && eq(n.pts, [[31, 27], [188, 27], [188, 148], [31, 148]]),
    `measureBorder: a grey 3 px border 4 px inside the box -> its own place, width and colour (${n.color}, ${JSON.stringify(n.pts)})`);
  const none = D.measureBorder(picture(120, 120), [10, 10, 110, 110]);
  check(!none.found && none.width === 3 && none.color === "#000000" && eq(none.pts, [[11, 11], [108, 11], [108, 108], [11, 108]]),
    "measureBorder: no border -> the box edge, width 3, black");
  check(codeOf(() => D.measureBorder(p, [1, 2, 3])) === "bad_option" && codeOf(() => D.measureBorder(p, [0, 0, NaN, 9])) === "bad_option"
    && codeOf(() => D.measureBorder({ width: 2, height: 2, data: new Uint8ClampedArray(3) }, [0, 0, 1, 1])) === "bad_image",
    "measureBorder: refused: a box that is not four numbers, a picture with the wrong data length");
  // the page's editor and the agent tools use this one rule (no copy of it of their own)
  const src = (...p) => fs.readFileSync(path.join(REPO, ...p), "utf8");
  const users = [["web", "draw_worker.mjs"], ["mcp", "tools.mjs"]].map((p) => src(...p));
  check(users[0].includes("C.measureBorder(") && users[1].includes("D.measureBorder(") && users.every((s) => !s.includes("110000")),
    "measureBorder: web/draw_worker.mjs and mcp/tools.mjs call the core's, neither keeps a copy of the rule");
}

// ---------------------------------------------------------------- the colour and the line's width at a point (lineWidthAt)
{
  // lines with hard edges: level, upright, 1 / 4 / 12 px; a filled area; a grey line on a tinted ground
  const p = picture(400, 300);
  rect(p, 20, 30, 380, 31, [0, 0, 0]); rect(p, 20, 60, 380, 64, [0, 0, 0]); rect(p, 20, 100, 380, 112, [0, 0, 0]);
  rect(p, 30, 130, 31, 290, [0, 0, 0]); rect(p, 60, 130, 64, 290, [0, 0, 0]); rect(p, 100, 130, 112, 290, [0, 0, 0]);
  rect(p, 200, 140, 380, 290, [40, 90, 200]);
  rect(p, 240, 200, 340, 205, [90, 90, 90]);
  const lw = (x, y, tol) => D.lineWidthAt(p, x, y, tol);
  check(lw(200, 30) === 1 && lw(200, 61) === 4 && lw(200, 105) === 12 && lw(30, 200) === 1 && lw(62, 200) === 4 && lw(105, 200) === 12,
    `lineWidthAt: level and upright lines of 1, 4 and 12 px (${[lw(200, 30), lw(200, 61), lw(200, 105), lw(30, 200), lw(62, 200), lw(105, 200)]})`);
  check(lw(200, 60) === 4 && lw(200, 63) === 4 && lw(200, 100) === 12 && lw(200, 111) === 12, "the same width at the line's two edges as in its middle");
  check(lw(300, 250) === null && lw(150, 20) === null && lw(5, 5) === null, "an area (a fill, the paper) is no line: null");
  check(lw(290, 202) === 5 && D.colorAt(p, 290, 202) === "#5a5a5a" && D.colorAt(p, 300, 250) === "#285ac8" && D.colorAt(p, 0.4, 299.4) === "#ffffff",
    "a grey line on a tinted ground: 5 px; colorAt gives the pixel's colour");
  check(lw(290, 202, 0) === 5 && lw(290, 202, 255) === null, "tol 0 takes only the very colour; tol 255 takes everything (an area)");
  // lines with smoothed edges, drawn by the brush itself: level, upright, slanted; a dot
  const ink = D.newLayer(400, 300);
  D.stroke(ink, [[20, 39.5], [380, 39.5]], { size: 4, color: "#000000" });     // edges on pixel borders
  D.stroke(ink, [[20, 80], [380, 80]], { size: 4, color: "#000000" });         // edges half way through a pixel row
  D.stroke(ink, [[20, 120], [380, 120]], { size: 12, color: "#000000" });
  D.stroke(ink, [[40, 150], [160, 270]], { size: 4, color: "#000000" });       // 45 degrees
  D.stroke(ink, [[180, 270], [300, 150]], { size: 12, color: "#000000" });     // 45 degrees, the other way
  D.stroke(ink, [[320, 150], [370, 280]], { size: 6, color: "#1a1a1a" });      // steep
  D.stroke(ink, [[30, 280], [30, 280]], { size: 9, color: "#000000" });        // a dot
  const s = D.composite(picture(400, 300), { top: ink }), sw = (x, y) => D.lineWidthAt(s, x, y);
  check(sw(200, 39) === 4 && sw(200, 80) === 4 && sw(200, 120) === 12 && sw(200, 117) === 12,
    `brush lines with smooth edges: 4 px (edges on and between pixel rows) and 12 px (${[sw(200, 39), sw(200, 80), sw(200, 120), sw(200, 117)]})`);
  check(sw(100, 210) === 4 && sw(240, 210) === 12 && Math.abs(sw(345, 215) - 6) <= 1 && D.colorAt(s, 345, 215) === "#1a1a1a",
    `slanted lines: 4 and 12 px across at 45 degrees, about 6 px on a steep one (${[sw(100, 210), sw(240, 210), sw(345, 215)]})`);
  check(sw(30, 280) === 9, `a dot: its diameter (${sw(30, 280)})`);
  check(codeOf(() => D.lineWidthAt(p, 400, 10)) === "out_of_page" && codeOf(() => D.lineWidthAt(p, 10, -1)) === "out_of_page" && codeOf(() => D.colorAt(p, NaN, 1)) === "out_of_page"
    && codeOf(() => D.lineWidthAt(p, 10, 10, 300)) === "bad_option" && codeOf(() => D.lineWidthAt({ width: 2, height: 2, data: new Uint8ClampedArray(3) }, 0, 0)) === "bad_image"
    && D.lineWidthAt(p, 399.4, 30) === null && D.DEFAULT_LINE_TOL === 48 && D.MAX_LINE_WIDTH === 60,
    "lineWidthAt / colorAt: refused off the picture, a tol out of range, a picture with the wrong data length");
}

// ---------------------------------------------------------------- refused inputs
{
  const L = D.newLayer(20, 20), p = picture(20, 20), many = Array.from({ length: 2001 }, (_, i) => [i % 20, 5]);
  const fr = (o) => codeOf(() => D.normFrame({ id: 1, pts: [[0, 0], [9, 0], [9, 9]], width: 3, ...o }));
  check(codeOf(() => D.normColor("red")) === "bad_color" && codeOf(() => D.normColor("#12345g")) === "bad_color"
    && codeOf(() => D.normColor(null)) === "bad_color" && D.normColor(" #ABC ") === "#aabbcc"
    && codeOf(() => D.stroke(L, [[1, 1]], { size: 3, color: "blue" })) === "bad_color"
    && codeOf(() => D.paintMask(L, new Uint8Array(400), "#12")) === "bad_color", "refused: bad colours");
  check(codeOf(() => D.stroke(L, many, { size: 3, color: "#000000" })) === "bad_points" && codeOf(() => D.stroke(L, [], { size: 3, color: "#000000" })) === "bad_points"
    && codeOf(() => D.stroke(L, [[1, NaN]], { size: 3, color: "#000000" })) === "bad_points"
    && codeOf(() => D.normPoints([[1e9, 0]])) === "bad_points" && D.normPoints(many.slice(0, 2000)).length === 2000, "refused: too many, no or bad points");
  check(codeOf(() => D.stroke(L, [[1, 1]], { size: 0, color: "#000000" })) === "bad_size" && codeOf(() => D.stroke(L, [[1, 1]], { size: 201, color: "#000000" })) === "bad_size"
    && codeOf(() => D.eraseStroke([L], [[1, 1]], { size: 0 })) === "bad_size" && codeOf(() => D.newLayer(0, 10)) === "bad_image"
    && codeOf(() => D.fillAt(new Uint8ClampedArray(0), 0, 0, 0, 0)) === "bad_image" && codeOf(() => D.renderFrames(10, 0, [])) === "bad_image",
    "refused: size 0 (brush, picture)");
  check(codeOf(() => D.fillAt(p.data, 20, 20, 5, 5, { tol: 101 })) === "bad_option" && codeOf(() => D.fillAt(p.data, 20, 20, 5, 5, { gap: 13 })) === "bad_option"
    && codeOf(() => D.fillAt(p.data, 20, 20, 20, 5)) === "out_of_page" && codeOf(() => D.fillAt(p.data, 19, 20, 5, 5)) === "bad_image"
    && codeOf(() => D.listAreas(p.data, 20, 20, { max: 201 })) === "bad_option", "refused: tol, gap, max out of range, seed off the page, wrong data length");
  check(fr({ pts: [[0, 0], [5, 5]] }) === "bad_frame" && fr({ pts: Array.from({ length: 25 }, (_, i) => [i, i * i]) }) === "bad_frame"
    && fr({ width: 61 }) === "bad_frame" && fr({ width: 0.5 }) === "bad_frame" && fr({ id: -1 }) === "bad_frame" && fr({ color: "x" }) === "bad_frame"
    && fr({ cover: [[0, 0]] }) === "bad_frame" && fr({ cover_width: 500 }) === "bad_frame" && fr({}) === null,
    "refused: frame shapes with too few / many corners, bad width, id, colour, cover");
  check(codeOf(() => D.composite(p, { top: D.newLayer(10, 10) })) === "bad_image" && codeOf(() => D.eraseStroke([L, D.newLayer(5, 5)], [[1, 1]], { size: 2 })) === "bad_image",
    "refused: layers of another size");
}

// ---------------------------------------------------------------- timings on page-sized pictures
function comicPage(w, h, rows) {   // panels, balloons with letter strokes, some ink: a made-up page
  const p = picture(w, h), ph = Math.floor((h - 40) / rows), pw = Math.floor((w - 60) / 2);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < 2; c++) {
      const x0 = 20 + c * (pw + 20), y0 = 20 + r * ph;
      box(p, x0, y0, x0 + pw, y0 + ph - 20, 6);
      box(p, x0 + 40, y0 + 40, x0 + 40 + Math.floor(pw / 3), y0 + 40 + Math.floor(ph / 4), 3);
      letters(p, Array.from({ length: 6 }, (_, k) => [x0 + 60 + k * 18, y0 + 60, x0 + 64 + k * 18, y0 + 90]));
      rect(p, x0 + pw - 200, y0 + ph - 200, x0 + pw - 60, y0 + ph - 60, [90, 160, 210]);
    }
  }
  const ink = D.newLayer(w, h);
  for (let k = 0; k < 40; k++) D.stroke(ink, [[(k * 97) % w, (k * 131) % h], [(k * 53 + 300) % w, (k * 71 + 200) % h]], { size: 2 + (k % 4), color: "#000000" });
  return D.composite(p, { top: ink });
}
{
  const ms = (fn) => { const t = process.hrtime.bigint(); const r = fn(); return [r, Number(process.hrtime.bigint() - t) / 1e6]; };
  for (const [w, h, rows] of [[2000, 3000, 4], [800, 12000, 16]]) {
    const pg = comicPage(w, h, rows);
    const [f1, t1] = ms(() => D.fillAt(pg.data, w, h, 60, 140));
    const [f2, t2] = ms(() => D.fillAt(pg.data, w, h, 5, 5));
    const white = picture(w, h);
    const [f3, t3] = ms(() => D.fillAt(white.data, w, h, w >> 1, h >> 1, { gap: 12 }));
    const [a1, t4] = ms(() => D.listAreas(pg.data, w, h));
    const [a2, t5] = ms(() => D.listAreas(pg.data, w, h, { gap: 12 }));
    console.log(`time ${w}x${h}: fillAt panel ${t1.toFixed(0)} ms (${f1.area} px), gutters ${t2.toFixed(0)} ms (${f2.area} px, leaked ${f2.leaked}),`
      + ` blank page gap 12 ${t3.toFixed(0)} ms; listAreas ${t4.toFixed(0)} ms (${a1.length} areas), gap 12 ${t5.toFixed(0)} ms (${a2.length} areas)`);
    check(f3.area === w * h && f3.leaked && a1.length >= rows * 2 && Math.max(t1, t2, t3, t4, t5) < 5000, `timings ${w} x ${h}: results sane, each under 5 s`);
  }
}

// ---------------------------------------------------------------- determinism: a fixed scene, its hash in Node and Chromium
function scene(D) {
  const w = 240, h = 320, page = D.newLayer(w, h); page.data.fill(255);
  const ink = D.newLayer(w, h);
  D.stroke(ink, [[20, 20], [220, 20], [220, 300], [20, 300], [20, 20]], { size: 3, color: "#000000" });
  D.stroke(ink, [[20, 160], [220, 150]], { size: 2.5, color: "#000000" });
  D.stroke(ink, [[60, 60], [120, 90], [180, 70]], { size: 7, color: "#202020" });
  const flat = D.composite(page, { top: ink });
  const mul = D.newLayer(w, h), top = D.newLayer(w, h);
  const f1 = D.fillAt(flat.data, w, h, 100, 230, { tol: 32, gap: 2 });
  D.paintMask(mul, f1.mask, "#88ccff");
  const areas = D.listAreas(flat.data, w, h, { gap: 2, min_area: 200 });
  D.stroke(top, [[40, 200], [90, 260], [150, 210.5]], { size: 13.3, color: "#ff3366" });
  D.eraseStroke([mul, top], [[60, 230], [140, 240]], { size: 9 });
  const frames = D.renderFrames(w, h, [{ id: 1, panel: 1, pts: [[30, 170], [210, 165], [205, 290], [35, 292]], width: 5, color: "#112233",
    cover: [[20, 160], [220, 150], [220, 300], [20, 300]], cover_width: 6 }]);
  const out = D.composite(flat, { mul, top, frames });
  let hs = 0x811c9dc5;
  for (const arr of [out.data, f1.mask]) for (let i = 0; i < arr.length; i++) { hs ^= arr[i]; hs = Math.imul(hs, 0x01000193); }
  return { hash: (hs >>> 0).toString(16).padStart(8, "0"), fill: f1.area, areas: JSON.stringify(areas) };
}
const nodeScene = scene(D);
console.log("scene hash (Node):", nodeScene.hash, "fill", nodeScene.fill, "areas", nodeScene.areas.length, "chars");
check(nodeScene.hash === SCENE_HASH, `fixed scene: hash ${nodeScene.hash} is the recorded ${SCENE_HASH}`);

async function browserScene() {
  let chromium;
  try { ({ chromium } = createRequire(import.meta.url)(path.join(os.homedir(), "node_modules", "playwright"))); }
  catch (e) { note("browser check skipped (Playwright not found in ~/node_modules)"); return; }
  let browser;
  try { browser = await chromium.launch(); }
  catch (e) { note("browser check skipped (Chromium does not start: " + String(e.message).split("\n")[0] + ")"); return; }
  try {
    const page = await browser.newPage(), errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const ORIGIN = "https://draw.test";   // answered by the route, never fetched
    await page.route(ORIGIN + "/**", (r) => new URL(r.request().url()).pathname === "/draw_core.mjs"
      ? r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(CORE, "utf8") })
      : r.fulfill({ contentType: "text/html", body: '<!doctype html><meta charset="utf-8"><title>draw</title>' }));
    await page.goto(ORIGIN + "/");
    const got = await page.evaluate(async (src) => {
      const M = await import("/draw_core.mjs");
      let codec = "none"; try { M.encodePNG(M.newLayer(1, 1)); codec = "yes"; } catch (e) { codec = e.code; }
      return { ...new Function("return (" + src + ")")()(M), codec };
    }, scene.toString());
    check(got.hash === nodeScene.hash && got.fill === nodeScene.fill && got.areas === nodeScene.areas && !errors.length,
      `fixed scene in Chromium: hash ${got.hash}, same fill and area list as Node`);
    check(got.codec === "no_codec", "in a browser the module loads without node:zlib; PNG calls answer no_codec");
  } finally { await browser.close(); }
}
await browserScene().catch((e) => check(false, "browser check crashed: " + (e && e.message)));

console.log(`${pass}/${pass + fails.length} passed`);
if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }

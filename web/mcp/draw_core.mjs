// SPDX-License-Identifier: AGPL-3.0-only
// Drawing on a page's edit layers: bucket fill with colour and gap tolerance, a list of the enclosed areas, brush and
// eraser strokes, panel frame shapes, the flattened page, and a small PNG reader / writer for Node.
//
// Plain JavaScript without a DOM and without dependencies: the same file runs in the page (web/mcp/ holds a copy),
// behind the tools of the open browser tab and in Node.
//
// Pictures are {width, height, data}; data = RGBA bytes, row by row (Uint8ClampedArray; a canvas ImageData works as is).
// Coordinates are page pixels; the point (x, y) is the centre of pixel (x, y). Boxes are [x0, y0, x1, y1] with x1, y1
// one past the last pixel (width = x1 - x0).
//
// Deterministic: integer arithmetic and IEEE + - * /, Math.sqrt (correctly rounded by IEEE 754), floor, round, min,
// max only, so the same inputs give the same bytes in every engine.

// ---------------------------------------------------------------- limits
export const DRAW_PARTS = Object.freeze(["mul", "top", "frames"]);
export const MAX_SIDE = 32768;               // a picture side, px
export const MAX_PIXELS = 50000000;          // width x height
export const MAX_COORD = 65536;              // |x|, |y| of any point (points may lie a little outside the page)
export const MAX_TOL = 100;                  // colour tolerance (largest per-channel difference to the seed)
export const DEFAULT_TOL = 32;
export const MAX_GAP = 12;                   // gap tolerance: openings up to about 2 x gap px count as closed
export const DEFAULT_GAP = 2;
export const MIN_BRUSH = 1;                  // brush / eraser diameter, px
export const MAX_BRUSH = 200;
export const MAX_STROKE_POINTS = 2000;
export const MIN_FRAME_POINTS = 3;           // corners of a frame shape (closed)
export const MAX_FRAME_POINTS = 24;
export const MIN_FRAME_WIDTH = 1;            // line width of a frame shape, px
export const MAX_FRAME_WIDTH = 60;
export const MAX_COVER_WIDTH = 120;          // width of the paper band over the old border, px
export const DEFAULT_MIN_AREA = 400;         // listAreas: smaller areas are left out
export const MAX_AREAS = 200;                // listAreas: at most this many (the largest)
export const LEAK_SHARE = 0.6;               // a fill over this share of the page counts as leaked
export const PAPER = "#ffffff";              // colour of the band painted over an old border

export const LIMITS = Object.freeze({
  MAX_SIDE, MAX_PIXELS, MAX_COORD, MAX_TOL, DEFAULT_TOL, MAX_GAP, DEFAULT_GAP, MIN_BRUSH, MAX_BRUSH, MAX_STROKE_POINTS,
  MIN_FRAME_POINTS, MAX_FRAME_POINTS, MIN_FRAME_WIDTH, MAX_FRAME_WIDTH, MAX_COVER_WIDTH, DEFAULT_MIN_AREA, MAX_AREAS,
  LEAK_SHARE,
});

/** A refused input: code = bad_color | bad_points | bad_size | bad_frame | bad_image | bad_option | out_of_page |
 *  bad_png | no_codec; message = a plain sentence. */
export class DrawError extends Error {
  constructor(code, message) { super(message); this.name = "DrawError"; this.code = code; }
}
const fail = (code, message) => { throw new DrawError(code, message); };
const shown = (v) => { let s; try { s = JSON.stringify(v); } catch (e) { s = String(v); } return String(s).slice(0, 40); };

// ---------------------------------------------------------------- normalising inputs
/** "#rrggbb" (lower case) from "#rrggbb" or "#rgb"; anything else is refused (bad_color). */
export function normColor(c) {
  if (typeof c === "string") {
    const s = c.trim().toLowerCase();
    if (/^#[0-9a-f]{6}$/.test(s)) return s;
    if (/^#[0-9a-f]{3}$/.test(s)) return "#" + s[1] + s[1] + s[2] + s[2] + s[3] + s[3];
  }
  return fail("bad_color", `colour must be "#rrggbb", got ${shown(c)}`);
}
const rgbOf = (hex) => [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
const hexOf = (r, g, b) => "#" + [r, g, b].map((v) => (v < 16 ? "0" : "") + v.toString(16)).join("");
const q16 = (v) => Math.round(v * 16) / 16;   // positions and sizes are kept to 1/16 px

/** [[x, y], …] with min – max points, each a finite number within ±MAX_COORD, rounded to 1/16 px (bad_points). */
export function normPoints(pts, { min = 1, max = MAX_STROKE_POINTS } = {}) {
  if (!Array.isArray(pts)) fail("bad_points", "points must be a list of [x, y]");
  if (pts.length < min) fail("bad_points", `at least ${min} point(s) needed, got ${pts.length}`);
  if (pts.length > max) fail("bad_points", `at most ${max} points, got ${pts.length}`);
  return pts.map((p, i) => {
    if (!Array.isArray(p) || p.length !== 2) fail("bad_points", `point ${i}: must be [x, y]`);
    const [x, y] = p;
    if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y)
      || Math.abs(x) > MAX_COORD || Math.abs(y) > MAX_COORD) fail("bad_points", `point ${i}: x and y must be numbers within ±${MAX_COORD}`);
    return [q16(x), q16(y)];
  });
}

function numIn(v, lo, hi, code, what) {
  if (typeof v !== "number" || !Number.isFinite(v) || v < lo || v > hi) fail(code, `${what} must be a number from ${lo} to ${hi}, got ${shown(v)}`);
  return v;
}
function optInt(v, dflt, lo, hi, what) {
  if (v === undefined || v === null) return dflt;
  return Math.round(numIn(v, lo, hi, "bad_option", what));
}

// corners of a closed outline: 3 – 24 points, repeated neighbours dropped (also the last against the first)
function outlinePoints(pts, what) {
  let p;
  try { p = normPoints(pts, { min: MIN_FRAME_POINTS, max: MAX_FRAME_POINTS }); }
  catch (e) { fail("bad_frame", `${what}: ${e.message}`); }
  const out = [];
  for (const q of p) { const l = out[out.length - 1]; if (!l || l[0] !== q[0] || l[1] !== q[1]) out.push(q); }
  while (out.length > 1 && out[0][0] === out[out.length - 1][0] && out[0][1] === out[out.length - 1][1]) out.pop();
  if (out.length < MIN_FRAME_POINTS) fail("bad_frame", `${what}: at least ${MIN_FRAME_POINTS} different corners needed`);
  return out;
}

/** A frame shape checked and completed: {id, panel, pts, width, color, cover, cover_width} (bad_frame).
 *  id: integer >= 0 (required); panel: integer >= 0 or null; pts: 3 – 24 corners (closed); width: 1 – 60 px;
 *  color: default "#000000"; cover: the old border's corners or null; cover_width: 1 – 120 px, default width + 2. */
export function normFrame(f) {
  if (!f || typeof f !== "object" || Array.isArray(f)) fail("bad_frame", "a frame shape must be an object");
  if (!Number.isInteger(f.id) || f.id < 0) fail("bad_frame", `frame id must be an integer >= 0, got ${shown(f.id)}`);
  const panel = f.panel === undefined || f.panel === null ? null : f.panel;
  if (panel !== null && (!Number.isInteger(panel) || panel < 0)) fail("bad_frame", `frame panel must be an integer >= 0 or null, got ${shown(panel)}`);
  const pts = outlinePoints(f.pts, "frame corners");
  const width = q16(numIn(f.width, MIN_FRAME_WIDTH, MAX_FRAME_WIDTH, "bad_frame", "frame width"));
  let color;
  try { color = f.color === undefined || f.color === null ? "#000000" : normColor(f.color); }
  catch (e) { fail("bad_frame", `frame colour: ${e.message}`); }
  const cover = f.cover === undefined || f.cover === null ? null : outlinePoints(f.cover, "frame cover");
  const cw = f.cover_width === undefined || f.cover_width === null ? Math.min(MAX_COVER_WIDTH, width + 2)
    : q16(numIn(f.cover_width, 1, MAX_COVER_WIDTH, "bad_frame", "frame cover_width"));
  return { id: f.id, panel, pts, width, color, cover, cover_width: cw };
}

function checkSize(w, h) {
  if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1 || w > MAX_SIDE || h > MAX_SIDE || w * h > MAX_PIXELS) {
    fail("bad_image", `picture size must be 1 – ${MAX_SIDE} px a side and at most ${MAX_PIXELS} px, got ${shown(w)} x ${shown(h)}`);
  }
}
function checkRGBA(data, w, h, what) {
  checkSize(w, h);
  if (!data || typeof data.length !== "number" || data.length !== w * h * 4) fail("bad_image", `${what}: needs ${w * h * 4} RGBA bytes`);
}
function checkPic(p, what) {
  if (!p || typeof p !== "object") fail("bad_image", `${what}: a picture {width, height, data} is needed`);
  checkRGBA(p.data, p.width, p.height, what);
}

/** An empty (fully transparent) layer of w x h. */
export function newLayer(w, h) {
  checkSize(w, h);
  return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) };
}

// ---------------------------------------------------------------- the flattened page
/** The page as the reader sees it: page x mul (multiply, weighted by mul's alpha), then top over it, then frames over
 *  it (normal alpha blend). layers = {mul?, top?, frames?} (missing or null = none), each the page's size. The page's
 *  own alpha is ignored; the result is opaque. Per channel, rounded to nearest:
 *    multiply: c = p * (255*(255 - a) + m*a) / 65025;  over: c = (s*a + c*(255 - a)) / 255. */
export function composite(page, layers = {}) {
  checkPic(page, "page");
  const w = page.width, h = page.height, n4 = w * h * 4;
  const L = (layers && typeof layers === "object") ? layers : {};
  const pick = (k) => {
    const p = L[k];
    if (p === undefined || p === null) return null;
    checkPic(p, k);
    if (p.width !== w || p.height !== h) fail("bad_image", `${k}: must be ${w} x ${h} like the page`);
    return p.data;
  };
  const M = pick("mul"), T = pick("top"), F = pick("frames"), P = page.data;
  const out = new Uint8ClampedArray(n4);
  for (let i = 0; i < n4; i += 4) {
    let r = P[i], g = P[i + 1], b = P[i + 2];
    if (M !== null) {
      const a = M[i + 3];
      if (a !== 0) {
        const k = 65025 - 255 * a;
        r = ((r * (k + M[i] * a) + 32512) / 65025) | 0;
        g = ((g * (k + M[i + 1] * a) + 32512) / 65025) | 0;
        b = ((b * (k + M[i + 2] * a) + 32512) / 65025) | 0;
      }
    }
    if (T !== null) {
      const a = T[i + 3];
      if (a === 255) { r = T[i]; g = T[i + 1]; b = T[i + 2]; }
      else if (a !== 0) {
        const ia = 255 - a;
        r = ((T[i] * a + r * ia + 127) / 255) | 0;
        g = ((T[i + 1] * a + g * ia + 127) / 255) | 0;
        b = ((T[i + 2] * a + b * ia + 127) / 255) | 0;
      }
    }
    if (F !== null) {
      const a = F[i + 3];
      if (a === 255) { r = F[i]; g = F[i + 1]; b = F[i + 2]; }
      else if (a !== 0) {
        const ia = 255 - a;
        r = ((F[i] * a + r * ia + 127) / 255) | 0;
        g = ((F[i + 1] * a + g * ia + 127) / 255) | 0;
        b = ((F[i + 2] * a + b * ia + 127) / 255) | 0;
      }
    }
    out[i] = r; out[i + 1] = g; out[i + 2] = b; out[i + 3] = 255;
  }
  return { width: w, height: h, data: out };
}

// ---------------------------------------------------------------- bucket fill and area list
// A region grows from a seed pixel S (seed colour s, tolerance tol, gap g):
//   far p        = some channel of p differs from s by more than tol (dark lines, but also colour edges);
//   blocked p    = some far pixel lies in the (2g+1) x (2g+1) square around p (outside the page counts as not far);
//   1. flood (4 neighbours, scanline) over the pixels that are not blocked;
//   2. grow back g steps over pixels that are not far (8 neighbours, no diagonal step between two far pixels), and
//      take in small pockets left between the result and the lines (see 2b below);
//   3. add every far pixel touching the result (one pixel under the lines, so no light rim stays).
// "blocked" is worked out per 32 x 32 tile on first use (sliding window sums), so a small fill costs little.
const TILE = 32, TSH = 5;
let scratch = null;   // buffers for one picture size, reused by later calls; regions are told apart by a stamp

function scratchFor(w, h) {
  if (!scratch || scratch.w !== w || scratch.h !== h || scratch.stamp > 0x3fff0000 || scratch.gen > 0x3fff0000) {
    const tilesX = (w + TILE - 1) >> TSH, tilesY = (h + TILE - 1) >> TSH;
    scratch = {
      // gen: one per call (the picture may differ between calls); a tile's blocked map is valid for (gen, key) with
      // key = gap and seed colour, so areas of the same colour in one call share it
      w, h, stamp: 0, gen: 0, tilesX,
      label: new Int32Array(w * h), bmap: new Uint8Array(w * h), tgen: new Int32Array(tilesX * tilesY), tkey: new Int32Array(tilesX * tilesY),
      hbuf: new Uint8Array(TILE * (TILE + 2 * MAX_GAP)), pre: new Int32Array(TILE + 2 * MAX_GAP + 2),
      list: new Int32Array(w * h), stack: new Int32Array(4096),
    };
  }
  return scratch;
}

// no far pixel within the (2g+1)-square around (x, y): the seed test, the same rule as "blocked" above
function windowClear(d, w, h, x, y, sr, sg, sb, tol, g) {
  const ya = y - g < 0 ? 0 : y - g, yb = y + g >= h ? h - 1 : y + g, xa = x - g < 0 ? 0 : x - g, xb = x + g >= w ? w - 1 : x + g;
  for (let yy = ya; yy <= yb; yy++) {
    for (let j = (yy * w + xa) << 2, e = (yy * w + xb) << 2; j <= e; j += 4) {
      let v = d[j] - sr; if (v > tol || v < -tol) return false;
      v = d[j + 1] - sg; if (v > tol || v < -tol) return false;
      v = d[j + 2] - sb; if (v > tol || v < -tol) return false;
    }
  }
  return true;
}

// pixel i differs from the seed colour (sr, sg, sb) by more than tol in some channel
function isFar(d, sr, sg, sb, tol, i) {
  const j = i << 2;
  let v = d[j] - sr; if (v > tol || v < -tol) return true;
  v = d[j + 1] - sg; if (v > tol || v < -tol) return true;
  v = d[j + 2] - sb; return v > tol || v < -tol;
}

// the blocked map of tile t for this seed colour and gap: sliding window sums along rows, then along columns
function computeTile(S, d, w, h, sr, sg, sb, tol, g, key, t) {
  const tilesX = S.tilesX, hbuf = S.hbuf, pre = S.pre, bmap = S.bmap;
  const ty = (t / tilesX) | 0, tx = t - ty * tilesX;
  const x0 = tx << TSH, y0 = ty << TSH, x1 = Math.min(x0 + TILE, w), y1 = Math.min(y0 + TILE, h);
  const xa = Math.max(0, x0 - g), xb = Math.min(w, x1 + g), ya = Math.max(0, y0 - g), yb = Math.min(h, y1 + g);
  for (let y = ya; y < yb; y++) {   // rows: is there a far pixel within g to the left or right?
    let acc = 0; pre[0] = 0; const row = y * w;
    for (let x = xa; x < xb; x++) { if (isFar(d, sr, sg, sb, tol, row + x)) acc++; pre[x - xa + 1] = acc; }
    const hb = (y - ya) * TILE;
    for (let x = x0; x < x1; x++) {
      const lo = (x - g > xa ? x - g : xa) - xa, hi = (x + g + 1 < xb ? x + g + 1 : xb) - xa;
      hbuf[hb + x - x0] = pre[hi] - pre[lo] > 0 ? 1 : 0;
    }
  }
  for (let x = x0; x < x1; x++) {   // columns of that: within g above or below?
    let acc = 0; pre[0] = 0; const c = x - x0;
    for (let y = ya; y < yb; y++) { acc += hbuf[(y - ya) * TILE + c]; pre[y - ya + 1] = acc; }
    for (let y = y0; y < y1; y++) {
      const lo = (y - g > ya ? y - g : ya) - ya, hi = (y + g + 1 < yb ? y + g + 1 : yb) - ya;
      bmap[y * w + x] = pre[hi] - pre[lo] > 0 ? 1 : 0;
    }
  }
  S.tgen[t] = S.gen; S.tkey[t] = key;
}

// pixel i = (x, y) is not blocked
function isOpen(S, d, w, h, sr, sg, sb, tol, g, key, x, y, i) {
  if (g === 0) return !isFar(d, sr, sg, sb, tol, i);
  const t = (y >> TSH) * S.tilesX + (x >> TSH);
  if (S.tgen[t] !== S.gen || S.tkey[t] !== key) computeTile(S, d, w, h, sr, sg, sb, tol, g, key, t);
  return S.bmap[i] === 0;
}

// grows the region of seed (sx, sy); its pixels are S.list[0 .. count) (the first `core` are not far).
// The helpers are plain module functions and the changing state lives in local variables, so the loops stay fast;
// list has room for every pixel (a pixel joins an area once), so it never needs to grow.
function growRegion(S, d, w, h, sx, sy, tol, g, wantColor) {
  const stamp = ++S.stamp, label = S.label;
  const si = (sy * w + sx) << 2, sr = d[si], sg = d[si + 1], sb = d[si + 2], key = (g << 24) | (sr << 16) | (sg << 8) | sb;
  const list = S.list;
  let count = 0, stack = S.stack, sp = 0;

  // 1. flood
  stack[sp++] = sy * w + sx;
  while (sp > 0) {
    const i = stack[--sp];
    if (label[i] === stamp) continue;
    const y = (i / w) | 0, x = i - y * w, row = y * w;
    let lx = x, rx = x;
    while (lx > 0 && label[row + lx - 1] !== stamp && isOpen(S, d, w, h, sr, sg, sb, tol, g, key, lx - 1, y, row + lx - 1)) lx--;
    while (rx < w - 1 && label[row + rx + 1] !== stamp && isOpen(S, d, w, h, sr, sg, sb, tol, g, key, rx + 1, y, row + rx + 1)) rx++;
    for (let j = row + lx, e = row + rx; j <= e; j++) { label[j] = stamp; list[count++] = j; }
    for (let ny = y - 1; ny <= y + 1; ny += 2) {   // the rows above and below: one seed per run of open pixels
      if (ny < 0 || ny >= h) continue;
      let run = false;
      for (let xx = lx, j = ny * w + lx; xx <= rx; xx++, j++) {
        const ok = label[j] !== stamp && isOpen(S, d, w, h, sr, sg, sb, tol, g, key, xx, ny, j);
        if (ok && !run) {
          if (sp === stack.length) { const ns = new Int32Array(stack.length * 2); ns.set(stack); stack = ns; }
          stack[sp++] = j;
        }
        run = ok;
      }
    }
  }
  // 2. grow back by g over pixels that are not far; colours are looked at only next to pixels outside the area (a pixel
  // of the area is never far)
  let qs = 0;
  for (let step = 0; step < g && qs < count; step++) {
    const qe = count;
    for (let k = qs; k < qe; k++) {
      const i = list[k], y = (i / w) | 0, x = i - y * w;
      const L = x > 0, R = x < w - 1, U = y > 0, D = y < h - 1;
      let fL = false, fR = false, fU = false, fD = false;
      if (L && label[i - 1] !== stamp) { if (isFar(d, sr, sg, sb, tol, i - 1)) fL = true; else { label[i - 1] = stamp; list[count++] = i - 1; } }
      if (R && label[i + 1] !== stamp) { if (isFar(d, sr, sg, sb, tol, i + 1)) fR = true; else { label[i + 1] = stamp; list[count++] = i + 1; } }
      if (U && label[i - w] !== stamp) { if (isFar(d, sr, sg, sb, tol, i - w)) fU = true; else { label[i - w] = stamp; list[count++] = i - w; } }
      if (D && label[i + w] !== stamp) { if (isFar(d, sr, sg, sb, tol, i + w)) fD = true; else { label[i + w] = stamp; list[count++] = i + w; } }
      if (U && L && !(fU && fL)) { const j = i - w - 1; if (label[j] !== stamp && !isFar(d, sr, sg, sb, tol, j)) { label[j] = stamp; list[count++] = j; } }
      if (U && R && !(fU && fR)) { const j = i - w + 1; if (label[j] !== stamp && !isFar(d, sr, sg, sb, tol, j)) { label[j] = stamp; list[count++] = j; } }
      if (D && L && !(fD && fL)) { const j = i + w - 1; if (label[j] !== stamp && !isFar(d, sr, sg, sb, tol, j)) { label[j] = stamp; list[count++] = j; } }
      if (D && R && !(fD && fR)) { const j = i + w + 1; if (label[j] !== stamp && !isFar(d, sr, sg, sb, tol, j)) { label[j] = stamp; list[count++] = j; } }
    }
    qs = qe;
  }
  // 2b. small pockets: a group of pixels that are not far, touch the area and all lie within g of a line (a corner
  // where two strokes meet, a narrow dead end) would stay as a light speck; it joins the area when it holds at most
  // pocketMax pixels. A group that reaches a pixel farther than g from every line is open space (e.g. the far side of
  // a gap) and is left alone. Only the pixels of the last grow-back step can touch such a group: every earlier pixel had
  // its side neighbours taken in or found far.
  if (g > 0) {
    const pocketMax = 8 * (2 * g + 1) * (2 * g + 1), cur = -2 * stamp, dead = -2 * stamp - 1, grown = count;
    for (let k = qs; k < grown; k++) {
      const i = list[k], y = (i / w) | 0, x = i - y * w;
      for (let nb = 0; nb < 4; nb++) {
        if ((nb === 0 && x === 0) || (nb === 1 && x === w - 1) || (nb === 2 && y === 0) || (nb === 3 && y === h - 1)) continue;
        const j = nb === 0 ? i - 1 : nb === 1 ? i + 1 : nb === 2 ? i - w : i + w;
        if (label[j] === stamp || label[j] === dead || isFar(d, sr, sg, sb, tol, j)) continue;
        let qt = 0, qh = 0, ok = true;
        stack[qt++] = j; label[j] = cur;
        while (qh < qt && ok) {
          const p = stack[qh++], py = (p / w) | 0, pxx = p - py * w;
          if (isOpen(S, d, w, h, sr, sg, sb, tol, g, key, pxx, py, p) || qt > pocketMax) { ok = false; break; }
          for (let m = 0; m < 4; m++) {
            if ((m === 0 && pxx === 0) || (m === 1 && pxx === w - 1) || (m === 2 && py === 0) || (m === 3 && py === h - 1)) continue;
            const q = m === 0 ? p - 1 : m === 1 ? p + 1 : m === 2 ? p - w : p + w, lq = label[q];
            if (lq === dead) { ok = false; break; }
            if (lq === stamp || lq === cur || isFar(d, sr, sg, sb, tol, q)) continue;
            if (qt === stack.length) { const ns = new Int32Array(stack.length * 2); ns.set(stack); stack = ns; }
            label[q] = cur; stack[qt++] = q;
          }
        }
        if (ok) for (let t = 0; t < qt; t++) { label[stack[t]] = stamp; list[count++] = stack[t]; }
        else for (let t = 0; t < qt; t++) label[stack[t]] = dead;
      }
    }
  }
  // 3. one pixel under the lines: the far pixels among the 8 neighbours of the area's pixels, marked `rim` until the end
  // so they never count as area. A pixel whose 4 side neighbours are all area is skipped: a far pixel at its corner is
  // also the side neighbour of one of those, which is not skipped. Also the bounding box and the colour sums.
  const core = count, rim = -2 * stamp;
  let x0 = w, y0 = h, x1 = -1, y1 = -1, rs = 0, gs = 0, bs = 0;
  for (let k = 0; k < core; k++) {
    const i = list[k], y = (i / w) | 0, x = i - y * w;
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    if (wantColor) { const j = i << 2; rs += d[j]; gs += d[j + 1]; bs += d[j + 2]; }
    if (x > 0 && x < w - 1 && y > 0 && y < h - 1 && label[i - 1] === stamp && label[i + 1] === stamp
      && label[i - w] === stamp && label[i + w] === stamp) continue;
    const ya = y > 0 ? y - 1 : 0, yb = y < h - 1 ? y + 1 : y, xa = x > 0 ? x - 1 : 0, xb = x < w - 1 ? x + 1 : x;
    for (let yy = ya; yy <= yb; yy++) {
      for (let j = yy * w + xa, e = yy * w + xb; j <= e; j++) {
        const l = label[j];
        if (l !== stamp && l !== rim && isFar(d, sr, sg, sb, tol, j)) { label[j] = rim; list[count++] = j; }
      }
    }
  }
  for (let k = core; k < count; k++) {
    const i = list[k], y = (i / w) | 0, x = i - y * w;
    label[i] = stamp;
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  S.stack = stack;
  const mean = (s) => Math.floor((2 * s + core) / (2 * core));
  return {
    count, core, bbox: [x0, y0, x1 + 1, y1 + 1],
    color: wantColor ? hexOf(mean(rs), mean(gs), mean(bs)) : null,
    leaked: (x0 === 0) + (y0 === 0) + (x1 === w - 1) + (y1 === h - 1) >= 2 || count * 5 > w * h * 3,
  };
}

/** Bucket fill: the area around (x, y) whose colour stays within tol (0 – 100, the largest per-channel difference) of
 *  the seed pixel's colour; openings in its boundary up to about 2 x gap px (gap 0 – 12) count as closed. When the
 *  seed sits in a space narrower than the gap allows, the gap is lowered until it fits (the answer says which gap).
 *  → {mask: Uint8Array w*h (255 = filled, 0 = not), area: px, bbox: [x0, y0, x1, y1], leaked, gap}
 *  leaked = the area touches two or more page sides or covers over 60 % of the page (warn; the fill is still given).
 *  rgba: the flattened page (composite()); its alpha is ignored. */
export function fillAt(rgba, w, h, x, y, opts = {}) {
  let { tol = DEFAULT_TOL, gap = DEFAULT_GAP } = opts || {};
  checkRGBA(rgba, w, h, "page");
  tol = optInt(tol, DEFAULT_TOL, 0, MAX_TOL, "tol");
  gap = optInt(gap, DEFAULT_GAP, 0, MAX_GAP, "gap");
  if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y)) fail("out_of_page", "x and y must be numbers");
  const sx = Math.round(x), sy = Math.round(y);
  if (sx < 0 || sy < 0 || sx >= w || sy >= h) fail("out_of_page", `(${x}, ${y}) is outside the ${w} x ${h} page`);
  const S = scratchFor(w, h); S.gen++;
  const si = (sy * w + sx) << 2;
  let g = gap;
  while (g > 0 && !windowClear(rgba, w, h, sx, sy, rgba[si], rgba[si + 1], rgba[si + 2], tol, g)) g--;
  const r = growRegion(S, rgba, w, h, sx, sy, tol, g, false);
  const mask = new Uint8Array(w * h), list = S.list;
  for (let k = 0; k < r.count; k++) mask[list[k]] = 255;
  return { mask, area: r.count, bbox: r.bbox, leaked: r.leaked, gap: g };
}

/** The enclosed areas of the page, so a fill can be aimed "by area number" without seeing the picture.
 *  Seeds are tried on a grid (every min(4, gap + 1) px; 2 px at gap 0) in reading order; each seed whose
 *  (2 gap + 1)-square holds no far pixel grows its area exactly as fillAt does (same tol and gap), and pixels already
 *  in an area seed nothing more. Areas under min_area px and areas that leak (fillAt's rule) are left out unless
 *  include_open; above `max`, the largest are kept.
 *  → [{n, bbox: [x0, y0, x1, y1], area, inside: [x, y], color: "#rrggbb"}] ordered top to bottom, then left to right
 *  by bbox (n = 1, 2, …). fillAt(rgba, w, h, ...inside, {tol, gap}) gives that very area; color = its mean colour
 *  (lines under its edge left out). With include_open, open areas also carry leaked: true. */
export function listAreas(rgba, w, h, opts = {}) {
  let { gap = DEFAULT_GAP, min_area = DEFAULT_MIN_AREA, max = MAX_AREAS, tol = DEFAULT_TOL, include_open = false } = opts || {};
  checkRGBA(rgba, w, h, "page");
  gap = optInt(gap, DEFAULT_GAP, 0, MAX_GAP, "gap");
  tol = optInt(tol, DEFAULT_TOL, 0, MAX_TOL, "tol");
  min_area = optInt(min_area, DEFAULT_MIN_AREA, 1, MAX_PIXELS, "min_area");
  max = optInt(max, MAX_AREAS, 1, MAX_AREAS, "max");
  const S = scratchFor(w, h); S.gen++;
  const base = S.stamp, label = S.label, d = rgba, g = gap;
  const step = g === 0 ? 2 : Math.min(4, g + 1), half = step >> 1;
  const found = [];
  for (let y = half; y < h; y += step) {
    for (let x = half; x < w; x += step) {
      const i = y * w + x;
      if (label[i] > base) continue;
      const si = i << 2, sr = d[si], sg = d[si + 1], sb = d[si + 2];
      if (g > 0) {   // cheap look at the window's corners and side middles first, then the whole window
        let ok = true;
        for (let dy = -g; dy <= g && ok; dy += g) {
          const yy = y + dy; if (yy < 0 || yy >= h) continue;
          for (let dx = -g; dx <= g; dx += g) {
            const xx = x + dx; if (xx < 0 || xx >= w) continue;
            const j = (yy * w + xx) << 2;
            const a = d[j] - sr, b = d[j + 1] - sg, c = d[j + 2] - sb;
            if (a > tol || a < -tol || b > tol || b < -tol || c > tol || c < -tol) { ok = false; break; }
          }
        }
        if (!ok || !windowClear(d, w, h, x, y, sr, sg, sb, tol, g)) continue;
      }
      const r = growRegion(S, d, w, h, x, y, tol, g, true);
      if (r.count < min_area || (r.leaked && !include_open)) continue;
      found.push({ seed: i, x, y, r });
    }
  }
  let keep = found;
  if (keep.length > max) keep = keep.slice().sort((a, b) => b.r.count - a.r.count || a.seed - b.seed).slice(0, max);
  keep = keep.slice().sort((a, b) => a.r.bbox[1] - b.r.bbox[1] || a.r.bbox[0] - b.r.bbox[0] || a.seed - b.seed);
  return keep.map((f, k) => {
    const o = { n: k + 1, bbox: f.r.bbox, area: f.r.count, inside: [f.x, f.y], color: f.r.color };
    if (f.r.leaked) o.leaked = true;
    return o;
  });
}

// ---------------------------------------------------------------- painting into a layer
// source-over of colour (r, g, b) with coverage a (0 – 255) onto pixel j of RGBA data (straight alpha), rounded
function blendOver(D, j, r, g, b, a) {
  if (a === 255) { D[j] = r; D[j + 1] = g; D[j + 2] = b; D[j + 3] = 255; return; }
  const dA = D[j + 3], wS = a * 255, wD = dA * (255 - a), A = wS + wD;
  if (A === 0) return;
  const A2 = 2 * A;
  D[j] = ((2 * (r * wS + D[j] * wD) + A) / A2) | 0;
  D[j + 1] = ((2 * (g * wS + D[j + 1] * wD) + A) / A2) | 0;
  D[j + 2] = ((2 * (b * wS + D[j + 2] * wD) + A) / A2) | 0;
  D[j + 3] = ((A + 127) / 255) | 0;
}

/** Paints colour into layer (mul or top) where mask is set; mask = Uint8Array of w*h, value = coverage 0 – 255 (fillAt's
 *  mask is 0 / 255). → the number of pixels painted. */
export function paintMask(layer, mask, color) {
  checkPic(layer, "layer");
  const n = layer.width * layer.height;
  if (!mask || mask.length !== n) fail("bad_image", `mask: needs ${n} values (one per pixel)`);
  const [r, g, b] = rgbOf(normColor(color)), D = layer.data;
  let painted = 0;
  for (let i = 0; i < n; i++) { const a = mask[i]; if (a !== 0) { blendOver(D, i << 2, r, g, b, a > 255 ? 255 : a); painted++; } }
  return painted;
}

// ---- coverage: each pixel is 4 x 4 sample points; a shape sets the bits of the samples it holds; shapes in one pass
// add up as a union (bits OR-ed), so overlaps never darken twice; coverage = samples set / 16.
const SUB = [-0.375, -0.125, 0.125, 0.375];
const COVER = Uint8Array.from({ length: 17 }, (_, c) => Math.floor((c * 255 + 8) / 16));
const popcount16 = (v) => {
  v = v - ((v >> 1) & 0x5555); v = (v & 0x3333) + ((v >> 2) & 0x3333); v = (v + (v >> 4)) & 0x0f0f;
  return (v + (v >> 8)) & 0x1f;
};

function newGrid(x0, y0, bw, bh, bits) {
  return { x0, y0, bw, bh, bits: bits || new Uint16Array(bw * bh), dx0: Infinity, dy0: Infinity, dx1: -1, dy1: -1 };
}
const touch = (G, x, y) => { if (x < G.dx0) G.dx0 = x; if (x > G.dx1) G.dx1 = x; if (y < G.dy0) G.dy0 = y; if (y > G.dy1) G.dy1 = y; };

// round-ended segment A–B of radius r (a single point when A = B)
function addCapsule(G, ax, ay, bx, by, r) {
  const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy, bits = G.bits;
  const r2 = r * r, rin = r - 0.6, rin2 = rin > 0 ? rin * rin : -1, rout2 = (r + 0.6) * (r + 0.6);
  const dist2 = (px, py) => {
    const ex = px - ax, ey = py - ay;
    let t = L2 > 0 ? (ex * dx + ey * dy) / L2 : 0;
    if (t < 0) t = 0; else if (t > 1) t = 1;
    const fx = ex - t * dx, fy = ey - t * dy;
    return fx * fx + fy * fy;
  };
  const gx1 = G.x0 + G.bw - 1, gy1 = G.y0 + G.bh - 1;
  const ys = Math.max(G.y0, Math.floor(Math.min(ay, by) - r - 1)), ye = Math.min(gy1, Math.ceil(Math.max(ay, by) + r + 1));
  for (let py = ys; py <= ye; py++) {
    // x range: points of the segment whose y lies within r + 0.5 of this row, widened by r
    const lo = py - r - 0.5, hi = py + r + 0.5;
    let xl, xh;
    if (dy === 0) { if (ay < lo || ay > hi) continue; xl = Math.min(ax, bx); xh = Math.max(ax, bx); }
    else {
      let t0 = (lo - ay) / dy, t1 = (hi - ay) / dy;
      if (t0 > t1) { const t = t0; t0 = t1; t1 = t; }
      if (t1 < 0 || t0 > 1) continue;
      if (t0 < 0) t0 = 0; if (t1 > 1) t1 = 1;
      const xa = ax + t0 * dx, xb = ax + t1 * dx;
      xl = Math.min(xa, xb); xh = Math.max(xa, xb);
    }
    const xs = Math.max(G.x0, Math.floor(xl - r - 1)), xe = Math.min(gx1, Math.ceil(xh + r + 1));
    const rowk = (py - G.y0) * G.bw - G.x0;
    for (let px = xs; px <= xe; px++) {
      const k = rowk + px;
      if (bits[k] === 0xffff) continue;
      const dc = dist2(px, py);
      if (dc >= rout2) continue;
      let m = 0xffff;
      if (dc > rin2) {
        m = 0;
        for (let sy = 0; sy < 4; sy++) for (let sx = 0; sx < 4; sx++) if (dist2(px + SUB[sx], py + SUB[sy]) <= r2) m |= 1 << (sy * 4 + sx);
        if (m === 0) continue;
      }
      bits[k] |= m; touch(G, px, py);
    }
  }
}

// convex polygon, flat corner list [x0, y0, x1, y1, …] in either turning direction
function addConvex(G, P) {
  const k = P.length >> 1, bits = G.bits;
  let area2 = 0;
  for (let i = 0; i < k; i++) { const j = (i + 1) % k; area2 += P[2 * i] * P[2 * j + 1] - P[2 * j] * P[2 * i + 1]; }
  if (area2 === 0) return;
  const sgn = area2 > 0 ? 1 : -1;
  const inside = (x, y) => {
    for (let i = 0; i < k; i++) {
      const j = (i + 1) % k, xi = P[2 * i], yi = P[2 * i + 1];
      if (sgn * ((P[2 * j] - xi) * (y - yi) - (P[2 * j + 1] - yi) * (x - xi)) < 0) return false;
    }
    return true;
  };
  let ymin = Infinity, ymax = -Infinity;
  for (let i = 0; i < k; i++) { const y = P[2 * i + 1]; if (y < ymin) ymin = y; if (y > ymax) ymax = y; }
  const gx1 = G.x0 + G.bw - 1, gy1 = G.y0 + G.bh - 1;
  const ys = Math.max(G.y0, Math.floor(ymin) - 1), ye = Math.min(gy1, Math.ceil(ymax) + 1);
  for (let py = ys; py <= ye; py++) {
    // x extent of the polygon within this row's band [py - 0.5, py + 0.5]
    const lo = py - 0.5, hi = py + 0.5;
    let xl = Infinity, xh = -Infinity;
    for (let i = 0; i < k; i++) {
      const j = (i + 1) % k, x1 = P[2 * i], y1 = P[2 * i + 1], x2 = P[2 * j], y2 = P[2 * j + 1];
      if (y1 >= lo && y1 <= hi) { if (x1 < xl) xl = x1; if (x1 > xh) xh = x1; }
      if (y1 !== y2) {
        for (const yy of [lo, hi]) {
          const t = (yy - y1) / (y2 - y1);
          if (t >= 0 && t <= 1) { const x = x1 + t * (x2 - x1); if (x < xl) xl = x; if (x > xh) xh = x; }
        }
      }
    }
    if (xl > xh) continue;
    const xs = Math.max(G.x0, Math.floor(xl) - 1), xe = Math.min(gx1, Math.ceil(xh) + 1);
    const rowk = (py - G.y0) * G.bw - G.x0;
    for (let px = xs; px <= xe; px++) {
      const kk = rowk + px;
      if (bits[kk] === 0xffff) continue;
      let m;
      if (inside(px - 0.5, py - 0.5) && inside(px + 0.5, py - 0.5) && inside(px - 0.5, py + 0.5) && inside(px + 0.5, py + 0.5)) m = 0xffff;
      else {
        m = 0;
        for (let sy = 0; sy < 4; sy++) for (let sx = 0; sx < 4; sx++) if (inside(px + SUB[sx], py + SUB[sy])) m |= 1 << (sy * 4 + sx);
        if (m === 0) continue;
      }
      bits[kk] |= m; touch(G, px, py);
    }
  }
}

// band of half-width r along a closed outline of corners [[x, y], …]: one rectangle per side, mitred corners
// (bevelled where the mitre would reach past 4 x r)
function addBand(G, pts, r) {
  const k = pts.length;
  for (let i = 0; i < k; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[(i + 1) % k];
    const dx = bx - ax, dy = by - ay, len = Math.sqrt(dx * dx + dy * dy);
    if (len === 0) continue;
    const nx = -dy / len * r, ny = dx / len * r;
    addConvex(G, [ax + nx, ay + ny, bx + nx, by + ny, bx - nx, by - ny, ax - nx, ay - ny]);
  }
  for (let i = 0; i < k; i++) {
    const [px, py] = pts[(i + k - 1) % k], [vx, vy] = pts[i], [qx, qy] = pts[(i + 1) % k];
    const d1x = vx - px, d1y = vy - py, d2x = qx - vx, d2y = qy - vy;
    const l1 = Math.sqrt(d1x * d1x + d1y * d1y), l2 = Math.sqrt(d2x * d2x + d2y * d2y);
    if (l1 === 0 || l2 === 0) continue;
    const turn = d1x * d2y - d1y * d2x;
    if (turn === 0) continue;
    const side = turn > 0 ? -1 : 1;   // the outer side of the corner
    const o1x = side * -d1y / l1 * r, o1y = side * d1x / l1 * r, o2x = side * -d2y / l2 * r, o2y = side * d2x / l2 * r;
    const cos = (o1x * o2x + o1y * o2y) / (r * r);
    if (1 + cos >= 0.125) {
      const mx = (o1x + o2x) / (1 + cos), my = (o1y + o2y) / (1 + cos);
      addConvex(G, [vx, vy, vx + o1x, vy + o1y, vx + mx, vy + my, vx + o2x, vy + o2y]);
    } else addConvex(G, [vx, vy, vx + o1x, vy + o1y, vx + o2x, vy + o2y]);
  }
}

// paints the grid's coverage in colour over a layer (or erases with it) and clears the grid → touched box or null
function flushGrid(G, layer, rgb, erase) {
  if (G.dx1 < 0) return null;
  const D = layer.data, W = layer.width, bits = G.bits;
  for (let y = G.dy0; y <= G.dy1; y++) {
    for (let x = G.dx0; x <= G.dx1; x++) {
      const k = (y - G.y0) * G.bw + (x - G.x0), m = bits[k];
      if (m === 0) continue;
      const a = COVER[popcount16(m)], j = (y * W + x) << 2;
      if (rgb) blendOver(D, j, rgb[0], rgb[1], rgb[2], a);
      else if (erase) {
        for (const E of erase) {
          const na = ((E[j + 3] * (255 - a) + 127) / 255) | 0;
          E[j + 3] = na;
          if (na === 0) { E[j] = 0; E[j + 1] = 0; E[j + 2] = 0; }
        }
      }
    }
  }
  const box = [G.dx0, G.dy0, G.dx1 + 1, G.dy1 + 1];
  for (let y = G.dy0; y <= G.dy1; y++) G.bits.fill(0, (y - G.y0) * G.bw + G.dx0 - G.x0, (y - G.y0) * G.bw + G.dx1 + 1 - G.x0);
  G.dx0 = G.dy0 = Infinity; G.dx1 = G.dy1 = -1;
  return box;
}

function strokeGrid(w, h, pts, size) {
  const r = size / 2;
  let xmin = Infinity, ymin = Infinity, xmax = -Infinity, ymax = -Infinity;
  for (const [x, y] of pts) { if (x < xmin) xmin = x; if (x > xmax) xmax = x; if (y < ymin) ymin = y; if (y > ymax) ymax = y; }
  const x0 = Math.max(0, Math.floor(xmin - r - 1)), y0 = Math.max(0, Math.floor(ymin - r - 1));
  const x1 = Math.min(w - 1, Math.ceil(xmax + r + 1)), y1 = Math.min(h - 1, Math.ceil(ymax + r + 1));
  if (x1 < x0 || y1 < y0) return null;
  const G = newGrid(x0, y0, x1 - x0 + 1, y1 - y0 + 1);
  if (pts.length === 1) addCapsule(G, pts[0][0], pts[0][1], pts[0][0], pts[0][1], r);
  for (let i = 1; i < pts.length; i++) addCapsule(G, pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1], r);
  return G;
}
const brushSize = (size) => q16(numIn(size, MIN_BRUSH, MAX_BRUSH, "bad_size", "brush size"));

/** A round brush with smooth edges along the points (1 – 2000; size = diameter 1 – 200 px) in colour, over the
 *  layer. Overlaps within one stroke do not darken twice. → touched box [x0, y0, x1, y1] or null (all off the page). */
export function stroke(layer, pts, { size, color } = {}) {
  checkPic(layer, "layer");
  const p = normPoints(pts), s = brushSize(size), rgb = rgbOf(normColor(color));
  const G = strokeGrid(layer.width, layer.height, p, s);
  return G ? flushGrid(G, layer, rgb, null) : null;
}

/** The eraser: makes the layers (e.g. [mul, top]; null entries skipped) transparent along the points, smooth edges
 *  as stroke(). → touched box or null. */
export function eraseStroke(layers, pts, { size } = {}) {
  if (!Array.isArray(layers)) fail("bad_image", "layers must be a list of pictures");
  const L = layers.filter((l) => l !== null && l !== undefined);
  if (!L.length) fail("bad_image", "no layer to erase");
  L.forEach((l, i) => checkPic(l, `layer ${i}`));
  const w = L[0].width, h = L[0].height;
  if (L.some((l) => l.width !== w || l.height !== h)) fail("bad_image", "the layers must have the same size");
  const p = normPoints(pts), s = brushSize(size);
  const G = strokeGrid(w, h, p, s);
  return G ? flushGrid(G, { data: null, width: w }, null, L.map((l) => l.data)) : null;
}

/** The frames layer (w x h) of a list of frame shapes (each checked with normFrame): first every shape's cover band
 *  (paper white, cover_width wide, along its `cover` corners), then every shape's line (width, color, along `pts`),
 *  both closed with mitred corners, in list order. */
export function renderFrames(w, h, frames) {
  checkSize(w, h);
  if (!Array.isArray(frames)) fail("bad_frame", "frames must be a list");
  const F = frames.map(normFrame), layer = newLayer(w, h);
  if (!F.length) return layer;
  const G = newGrid(0, 0, w, h), paper = rgbOf(PAPER);
  for (const f of F) if (f.cover) { addBand(G, f.cover, f.cover_width / 2); flushGrid(G, layer, paper, null); }
  for (const f of F) { addBand(G, f.pts, f.width / 2); flushGrid(G, layer, rgbOf(f.color), null); }
  return layer;
}

const median = (a) => { const s = a.slice().sort((x, y) => x - y); return s[s.length >> 1]; };
/** A panel's border measured on a picture (the lettered page itself, without its drawing), so that a panel can become a
 *  frame shape lying on its old border: per side nine dark runs across the box edge (within R px of it; R = 3 % of the
 *  box's shorter side, 8 – 40 px), the run nearest the edge (a run touching the scan's ends or wider than the widest
 *  frame line does not count); the shape's corners = the runs' middles (median per side), width = their median
 *  thickness, colour = their median colour. A side with fewer than three runs keeps the box edge; no border found =
 *  width 3, black. box = [x0, y0, x1, y1] (x1, y1 one past the last pixel). -> {found, width, color, pts} */
export function measureBorder(page, box) {
  checkPic(page, "page");
  if (!Array.isArray(box) || box.length !== 4 || !box.every((v) => typeof v === "number" && Number.isFinite(v)))
    fail("bad_option", `box must be [x0, y0, x1, y1], got ${shown(box)}`);
  const [bx0, by0, bx1, by1] = box.map(Math.round), P = page.data, w = page.width, h = page.height;
  const R = Math.max(8, Math.min(40, Math.round(0.03 * Math.min(bx1 - bx0, by1 - by0))));
  // dark = luma (0.299 R + 0.587 G + 0.114 B) below 110
  const dark = (x, y) => { if (x < 0 || y < 0 || x >= w || y >= h) return false; const i = (y * w + x) * 4; return P[i] * 299 + P[i + 1] * 587 + P[i + 2] * 114 < 110000; };
  const at = (x, y) => (y * w + x) * 4;
  const thick = [], cols = [], cen = {};
  const side = (name, vertical, edge, from, to) => {
    const found = [];
    for (let k = 1; k <= 9; k++) {
      const along = Math.round(from + ((to - from) * k) / 10);
      let best = null;
      for (let t = edge - R; t <= edge + R; t++) {
        if (!(vertical ? dark(t, along) : dark(along, t))) continue;
        let e = t; while (e + 1 <= edge + R && (vertical ? dark(e + 1, along) : dark(along, e + 1))) e++;
        const touches = t === edge - R || e === edge + R, c = (t + e) / 2;
        if (!touches && e - t + 1 <= MAX_FRAME_WIDTH && (!best || Math.abs(c - edge) < Math.abs(best.c - edge))) best = { s: t, e, c };
        t = e;
      }
      if (best) {
        found.push(best.c); thick.push(best.e - best.s + 1);
        const m = Math.round(best.c - 0.25), i = vertical ? at(m, along) : at(along, m);
        cols.push([P[i], P[i + 1], P[i + 2]]);
      }
    }
    if (found.length >= 3) cen[name] = median(found);
  };
  side("l", true, bx0, by0, by1); side("r", true, bx1 - 1, by0, by1);
  side("t", false, by0, bx0, bx1); side("b", false, by1 - 1, bx0, bx1);
  const found = Object.keys(cen).length > 0, wd = found ? Math.max(MIN_FRAME_WIDTH, Math.min(MAX_FRAME_WIDTH, median(thick))) : 3;
  const color = found ? hexOf(median(cols.map((c) => c[0])), median(cols.map((c) => c[1])), median(cols.map((c) => c[2]))) : "#000000";
  const hw = (wd - 1) / 2;
  const l = cen.l ?? bx0 + hw, r = cen.r ?? bx1 - 1 - hw, t = cen.t ?? by0 + hw, b = cen.b ?? by1 - 1 - hw;
  return { found, width: wd, color, pts: [[l, t], [r, t], [r, b], [l, b]] };
}

// ---------------------------------------------------------------- the colour and the line at a point
export const DEFAULT_LINE_TOL = 48;          // lineWidthAt: per-channel difference to the picked colour that is still the line
export const MAX_LINE_WIDTH = 60;            // lineWidthAt: a shorter way across than this is a line, anything wider an area
function pixelAt(pic, x, y) {
  checkPic(pic, "picture");
  if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y)) fail("out_of_page", "x and y must be numbers");
  const px = Math.round(x), py = Math.round(y);
  if (px < 0 || py < 0 || px >= pic.width || py >= pic.height) fail("out_of_page", `(${x}, ${y}) is outside the ${pic.width} x ${pic.height} picture`);
  return [px, py, (py * pic.width + px) * 4];
}
/** The colour of the pixel at (x, y) as "#rrggbb" (out_of_page outside the picture). */
export function colorAt(pic, x, y) {
  const i = pixelAt(pic, x, y)[2], d = pic.data;
  return hexOf(d[i], d[i + 1], d[i + 2]);
}
/** How wide the line under a point is, to redraw a piece of it with the same brush: the shortest way across it through
 *  (x, y) of four (level, upright, the two diagonals), counted in pixels whose colour lies within tol (largest
 *  per-channel difference) of the pixel's own; a diagonal step counts √2. A smoothed edge pixel adds the share of the
 *  line's colour it holds. -> whole px (at least 1), or null when every way across is longer than 60 px or runs out of
 *  the picture (an area, not a line). pic = {width, height, data} (e.g. composite()'s result). */
export function lineWidthAt(pic, x, y, tol) {
  const [px, py, i0] = pixelAt(pic, x, y), d = pic.data, w = pic.width, h = pic.height;
  const t = tol === undefined || tol === null ? DEFAULT_LINE_TOL : numIn(tol, 0, 255, "bad_option", "tol");
  const r0 = d[i0], g0 = d[i0 + 1], b0 = d[i0 + 2];
  const away = (i) => Math.max(Math.abs(d[i] - r0), Math.abs(d[i + 1] - g0), Math.abs(d[i + 2] - b0));
  const inside = (cx, cy) => cx >= 0 && cy >= 0 && cx < w && cy < h;
  // one way from the point: the pixels of the line's colour, then the shares of the two pixels past them (a smoothed or
  // scanned edge is one or two pixels wide; the pixel after those is taken as the ground: an edge pixel half way
  // between the line's colour and the ground's counts half)
  const arm = (dx, dy) => {
    let n = 0, off = 0, cx = px + dx, cy = py + dy;
    for (let a; n <= MAX_LINE_WIDTH && inside(cx, cy) && (a = away((cy * w + cx) * 4)) <= t; cx += dx, cy += dy) { n++; off += a; }
    if (n > MAX_LINE_WIDTH) return n;
    if (!inside(cx, cy)) return Infinity;   // it runs out of the picture: no far side to measure to
    const two = inside(cx + 2 * dx, cy + 2 * dy);
    if (!two && !inside(cx + dx, cy + dy)) return n;
    const far = away(((cy + (two ? 2 : 1) * dy) * w + cx + (two ? 2 : 1) * dx) * 4);
    if (far <= t) return n;   // the line's colour again right behind: no edge to share
    const s1 = Math.max(0, 1 - away((cy * w + cx) * 4) / far);
    const s2 = two ? Math.max(0, Math.min(s1, 1 - away(((cy + dy) * w + cx + dx) * 4) / far)) : 0;
    return n - off / far + s1 + s2;   // (a pixel of the line that is a little off its colour holds a little ground)
  };
  let best = Infinity;
  for (const [dx, dy, step] of [[1, 0, 1], [0, 1, 1], [1, 1, Math.SQRT2], [1, -1, Math.SQRT2]]) {
    const across = (1 + arm(dx, dy) + arm(-dx, -dy)) * step;
    if (across < best) best = across;
  }
  return best > MAX_LINE_WIDTH ? null : Math.max(1, Math.round(best));
}

// ---------------------------------------------------------------- PNG (Node only; a browser reads and writes with canvas)
// The PNG format as published (signature, length-type-data-CRC chunks, IHDR / PLTE / tRNS / IDAT / IEND, zlib
// data, the five row filters). zlib itself comes from Node; nothing is loaded in a browser.
const zlib = (typeof process === "object" && process !== null && process.versions && process.versions.node)
  ? await import("node:zlib") : null;
const needZlib = () => zlib || fail("no_codec", "PNG files are read and written here only under Node (in a browser use a canvas)");

const CRC_TABLE = (() => {
  const t = new Int32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c; }
  return t;
})();
function crc32(b, start, end) {
  let c = -1;
  for (let i = start; i < end; i++) c = CRC_TABLE[(c ^ b[i]) & 255] ^ (c >>> 8);
  return (c ^ -1) >>> 0;
}
const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];
const u32 = (b, p) => ((b[p] << 24) | (b[p + 1] << 16) | (b[p + 2] << 8) | b[p + 3]) >>> 0;
const putU32 = (b, p, v) => { b[p] = v >>> 24; b[p + 1] = (v >>> 16) & 255; b[p + 2] = (v >>> 8) & 255; b[p + 3] = v & 255; };
const paeth = (a, b, c) => {
  const p = a + b - c, pa = p > a ? p - a : a - p, pb = p > b ? p - b : b - p, pc = p > c ? p - c : c - p;
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
};

/** PNG bytes (Uint8Array; 8-bit RGBA, not interlaced) of a picture {width, height, data}. Node only (no_codec). */
export function encodePNG(layer) {
  const z = needZlib();
  checkPic(layer, "picture");
  const w = layer.width, h = layer.height, D = layer.data, stride = w * 4;
  const raw = new Uint8Array(h * (stride + 1));
  const cand = [0, 1, 2, 3, 4].map(() => new Uint8Array(stride));
  for (let y = 0; y < h; y++) {
    const o = y * stride, up = o - stride;
    let best = 0, bestSum = Infinity;
    for (let f = 0; f < 5; f++) {
      const C = cand[f];
      let sum = 0;
      for (let i = 0; i < stride; i++) {
        const x = D[o + i], a = i >= 4 ? D[o + i - 4] : 0, b = y > 0 ? D[up + i] : 0, c = i >= 4 && y > 0 ? D[up + i - 4] : 0;
        const v = (f === 0 ? x : f === 1 ? x - a : f === 2 ? x - b : f === 3 ? x - ((a + b) >> 1) : x - paeth(a, b, c)) & 255;
        C[i] = v; sum += v < 128 ? v : 256 - v;
        if (sum >= bestSum) break;
      }
      if (sum < bestSum) { bestSum = sum; best = f; }
    }
    // a filter stops counting once it cannot win, so only the winner's row is always complete
    raw[y * (stride + 1)] = best;
    raw.set(cand[best], y * (stride + 1) + 1);
  }
  const idat = z.deflateSync(raw, { level: 6 });
  const ihdr = new Uint8Array(13);
  putU32(ihdr, 0, w); putU32(ihdr, 4, h); ihdr[8] = 8; ihdr[9] = 6; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
  const out = new Uint8Array(8 + 25 + 12 + idat.length + 12);
  out.set(SIGNATURE, 0);
  let p = 8;
  for (const [type, data] of [["IHDR", ihdr], ["IDAT", idat], ["IEND", new Uint8Array(0)]]) {
    putU32(out, p, data.length);
    for (let i = 0; i < 4; i++) out[p + 4 + i] = type.charCodeAt(i);
    out.set(data, p + 8);
    putU32(out, p + 8 + data.length, crc32(out, p + 4, p + 8 + data.length));
    p += 12 + data.length;
  }
  return out;
}

/** A picture {width, height, data (RGBA)} from PNG bytes (Uint8Array, Buffer or ArrayBuffer): grey (1/2/4/8/16-bit),
 *  grey + alpha, RGB, RGBA (8/16-bit; 16-bit keeps the high byte) and palette (1/2/4/8-bit), with tRNS transparency;
 *  not interlaced. Checksums are checked. Node only (no_codec); a bad file is refused (bad_png). */
export function decodePNG(bytes) {
  const z = needZlib();
  const b = bytes instanceof Uint8Array ? bytes : bytes instanceof ArrayBuffer ? new Uint8Array(bytes)
    : ArrayBuffer.isView(bytes) ? new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength) : fail("bad_png", "PNG bytes are needed");
  const bad = (why) => fail("bad_png", `not a readable PNG: ${why}`);
  if (b.length < 8 || SIGNATURE.some((v, i) => b[i] !== v)) bad("no PNG signature");
  let pos = 8, hdr = null, pal = null, trns = null, ended = false;
  const parts = [];
  while (pos + 12 <= b.length) {
    const len = u32(b, pos);
    if (len > b.length - pos - 12) bad("a chunk is cut off");
    const type = String.fromCharCode(b[pos + 4], b[pos + 5], b[pos + 6], b[pos + 7]), ds = pos + 8, de = ds + len;
    if (crc32(b, pos + 4, de) !== u32(b, de)) bad(`checksum of ${type} does not match`);
    if (!hdr && type !== "IHDR") bad("IHDR is not first");
    if (type === "IHDR") {
      if (len !== 13) bad("IHDR length");
      hdr = { w: u32(b, ds), h: u32(b, ds + 4), depth: b[ds + 8], ct: b[ds + 9], cm: b[ds + 10], fm: b[ds + 11], im: b[ds + 12] };
    } else if (type === "PLTE") pal = b.subarray(ds, de);
    else if (type === "tRNS") trns = b.subarray(ds, de);
    else if (type === "IDAT") parts.push(b.subarray(ds, de));
    else if (type === "IEND") { ended = true; break; }
    pos = de + 4;
  }
  if (!hdr) bad("no IHDR");
  if (!parts.length) bad("no image data");
  if (!ended) bad("no IEND (file cut off?)");
  const { w, h, depth, ct } = hdr;
  const depths = { 0: [1, 2, 4, 8, 16], 2: [8, 16], 3: [1, 2, 4, 8], 4: [8, 16], 6: [8, 16] }[ct];
  if (!depths || !depths.includes(depth)) bad(`colour type ${ct} with bit depth ${depth}`);
  if (hdr.cm !== 0 || hdr.fm !== 0) bad("unknown compression or filter method");
  if (hdr.im !== 0) bad("interlaced PNG files are not read here");
  if (w < 1 || h < 1 || w > MAX_SIDE || h > MAX_SIDE || w * h > MAX_PIXELS) bad(`size ${w} x ${h} is over the limits`);
  if (ct === 3 && (!pal || pal.length % 3 !== 0 || pal.length === 0)) bad("palette missing");
  const chans = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 }[ct], bitsPP = chans * depth;
  const rowBytes = Math.ceil(w * bitsPP / 8), bpp = Math.max(1, bitsPP >> 3), expected = h * (rowBytes + 1);
  let total = 0; for (const p of parts) total += p.length;
  const zdata = new Uint8Array(total); let o = 0; for (const p of parts) { zdata.set(p, o); o += p.length; }
  let raw;
  try { raw = z.inflateSync(zdata, { maxOutputLength: expected }); } catch (e) { bad("image data does not unpack (or is too long)"); }
  if (raw.length < expected) bad("image data too short");
  // undo the row filters in place
  for (let y = 0; y < h; y++) {
    const s = y * (rowBytes + 1), f = raw[s], c = s + 1, u = c - rowBytes - 1;
    if (f > 4) bad(`row filter ${f}`);
    if (f === 0) continue;
    for (let i = 0; i < rowBytes; i++) {
      const a = i >= bpp ? raw[c + i - bpp] : 0, up = y > 0 ? raw[u + i] : 0, cu = i >= bpp && y > 0 ? raw[u + i - bpp] : 0;
      raw[c + i] = (raw[c + i] + (f === 1 ? a : f === 2 ? up : f === 3 ? (a + up) >> 1 : paeth(a, up, cu))) & 255;
    }
  }
  const out = new Uint8ClampedArray(w * h * 4);
  const maxv = (1 << Math.min(depth, 8)) - 1, scale = depth < 8 ? 255 / maxv : 1;
  const tr16 = (k) => (trns[2 * k] << 8) | trns[2 * k + 1];
  for (let y = 0; y < h; y++) {
    const c = y * (rowBytes + 1) + 1;
    for (let x = 0; x < w; x++) {
      const j = (y * w + x) << 2;
      if (ct === 3 || (ct === 0 && depth < 8)) {
        const bit = x * depth, v = (raw[c + (bit >> 3)] >> (8 - depth - (bit & 7))) & maxv;
        if (ct === 3) {
          if (v * 3 + 2 >= pal.length) bad("palette index out of range");
          out[j] = pal[v * 3]; out[j + 1] = pal[v * 3 + 1]; out[j + 2] = pal[v * 3 + 2];
          out[j + 3] = trns && v < trns.length ? trns[v] : 255;
        } else {
          const g = v * scale; out[j] = g; out[j + 1] = g; out[j + 2] = g;
          out[j + 3] = trns && trns.length >= 2 && tr16(0) === v ? 0 : 255;
        }
        continue;
      }
      const bw = depth >> 3, p = c + x * chans * bw;   // 8- or 16-bit samples; the first byte is the high one
      const smp = (k) => raw[p + k * bw], full = (k) => (bw === 2 ? (raw[p + 2 * k] << 8) | raw[p + 2 * k + 1] : raw[p + k]);
      if (ct === 0) {
        const g = smp(0); out[j] = g; out[j + 1] = g; out[j + 2] = g;
        out[j + 3] = trns && trns.length >= 2 && tr16(0) === full(0) ? 0 : 255;
      } else if (ct === 2) {
        out[j] = smp(0); out[j + 1] = smp(1); out[j + 2] = smp(2);
        out[j + 3] = trns && trns.length >= 6 && tr16(0) === full(0) && tr16(1) === full(1) && tr16(2) === full(2) ? 0 : 255;
      } else if (ct === 4) {
        const g = smp(0); out[j] = g; out[j + 1] = g; out[j + 2] = g; out[j + 3] = smp(1);
      } else {
        out[j] = smp(0); out[j + 1] = smp(1); out[j + 2] = smp(2); out[j + 3] = smp(3);
      }
    }
  }
  return { width: w, height: h, data: out };
}

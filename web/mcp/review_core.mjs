// SPDX-License-Identifier: AGPL-3.0-only
// 🤖 The review picture of the agent's lettering (mcp/letter_tools.mjs get_line_review and letter_lines): the
// original beside the lettering now (and the erased page when asked), the same crop and scale, magenta corner marks at
// the original's place in every panel, no text drawn in the picture (the caption says the numbers). Plain JavaScript
// without imports, the same bytes in web/mcp/ (tools/sync_mcp.py), so both routes show the same thing. Pictures are
// {width, height, data (RGBA)}; the parts come from backend.crop (each with the rectangle it really covers, page px),
// the PNG bytes from host.encodePNG (the bridge: draw_core.encodePNG; the tab: a canvas).

export const REVIEW = {
  panel: 512,                        // a panel's longer side for one line (px)
  whole: 1600,                       // … for a whole page
  grow: 0.4, grow_min: 32,           // the part round a line: grown by 40 % of its longer side, at least 32 page px
  pictures: 8,                       // pictures in one answer
  answer_bytes: 4 * 1024 * 1024,     // their PNG bytes in one answer
  gap: 6,                            // px between panels
  back: [128, 128, 128, 255],        // the gap, and a panel shorter than the sheet
  mark: [255, 0, 255, 255],          // the corner marks
  halo: [255, 255, 255, 255],        // a 1 px line round them: seen on dark and on magenta-ish art too
};

const isBox = (b) => Array.isArray(b) && b.length === 4 && b.every((v) => typeof v === "number" && Number.isFinite(v)) && b[2] > b[0] && b[3] > b[1];

/** The part of the page to show round one line: the union of its boxes (bbox, area, the look's region; any may be
 *  null), grown by REVIEW.grow of its longer side (at least REVIEW.grow_min px), kept on the page (W × H; a side that is
 *  not known is kept at ≥ 0 only), whole pixels outwards. -> [x0, y0, x1, y1] | null (no box). */
export function reviewRect(boxes, W, H) {
  const bs = (boxes || []).filter(isBox);
  if (!bs.length) return null;
  let x0 = Math.min(...bs.map((b) => b[0])), y0 = Math.min(...bs.map((b) => b[1]));
  let x1 = Math.max(...bs.map((b) => b[2])), y1 = Math.max(...bs.map((b) => b[3]));
  const g = Math.max(REVIEW.grow_min, REVIEW.grow * Math.max(x1 - x0, y1 - y0));
  x0 = Math.max(0, Math.floor(x0 - g)); y0 = Math.max(0, Math.floor(y0 - g));
  x1 = Math.ceil(x1 + g); y1 = Math.ceil(y1 + g);
  if (Number.isFinite(W) && W > 0) x1 = Math.min(W, x1);
  if (Number.isFinite(H) && H > 0) y1 = Math.min(H, y1);
  return x1 > x0 && y1 > y0 ? [x0, y0, x1, y1] : null;
}

/** How one part maps page px to its own px: {ox, oy, sx, sy} from the rectangle it covers and its size. */
function mapOf(part) {
  const r = part.rect;
  return { ox: r[0], oy: r[1], sx: part.width / Math.max(1e-9, r[2] - r[0]), sy: part.height / Math.max(1e-9, r[3] - r[1]) };
}

function fillRect(sheet, x0, y0, x1, y1, rgba, clip) {
  const X0 = Math.max(clip[0], Math.round(x0)), Y0 = Math.max(clip[1], Math.round(y0));
  const X1 = Math.min(clip[2], Math.round(x1)), Y1 = Math.min(clip[3], Math.round(y1));
  const W = sheet.width, D = sheet.data;
  for (let y = Y0; y < Y1; y++) {
    for (let x = X0; x < X1; x++) { const i = (y * W + x) * 4; D[i] = rgba[0]; D[i + 1] = rgba[1]; D[i + 2] = rgba[2]; D[i + 3] = rgba[3]; }
  }
}

/** Corner marks round box b (sheet px): an L at each corner, 1 px outside the box, so neither they nor their white line
 *  cover any of its letters. */
function cornerMarks(sheet, b, clip) {
  const t = 2, len = Math.max(6, Math.min(16, Math.round(Math.min(b[2] - b[0], b[3] - b[1]) * 0.3)));
  const ls = [];
  for (const [cx, dx] of [[b[0], 1], [b[2], -1]]) {
    for (const [cy, dy] of [[b[1], 1], [b[3], -1]]) {
      const ox = dx > 0 ? cx - t - 1 : cx + 1, oy = dy > 0 ? cy - t - 1 : cy + 1;   // the corner square, outside the box
      const hx = dx > 0 ? [ox, cx + len] : [cx - len, ox + t];            // the arm along the top / bottom edge
      const vy = dy > 0 ? [oy, cy + len] : [cy - len, oy + t];            // the arm along the left / right edge
      ls.push([hx[0], oy, hx[1], oy + t], [ox, vy[0], ox + t, vy[1]]);
    }
  }
  for (const r of ls) fillRect(sheet, r[0] - 1, r[1] - 1, r[2] + 1, r[3] + 1, REVIEW.halo, clip);
  for (const r of ls) fillRect(sheet, r[0], r[1], r[2], r[3], REVIEW.mark, clip);
}

/** The review sheet: the parts side by side (left to right, in the order given), each part's own pixels as they are,
 *  then the corner marks of every box in `marks` (page px) in every panel, mapped by that part's own rectangle and
 *  size. parts: [{width, height, data, rect}]. -> {width, height, data: Uint8Array (RGBA)}. */
export function reviewSheet(parts, marks) {
  if (!Array.isArray(parts) || !parts.length) throw new Error("no picture to put on the sheet");
  for (const p of parts) {
    if (!(p && p.width > 0 && p.height > 0 && p.data && p.data.length === p.width * p.height * 4 && isBox(p.rect)))
      throw new Error("a part of the page came without its pixels or its rectangle");
  }
  const gap = REVIEW.gap;
  const width = parts.reduce((s, p) => s + p.width, 0) + gap * (parts.length - 1), height = Math.max(...parts.map((p) => p.height));
  const sheet = { width, height, data: new Uint8Array(width * height * 4) };
  fillRect(sheet, 0, 0, width, height, REVIEW.back, [0, 0, width, height]);
  let left = 0;
  for (const p of parts) {
    const D = sheet.data, S = p.data, row = p.width * 4;
    for (let y = 0; y < p.height; y++) D.set(S.subarray ? S.subarray(y * row, (y + 1) * row) : S.slice(y * row, (y + 1) * row), (y * width + left) * 4);
    const m = mapOf(p), clip = [left, 0, left + p.width, p.height];
    for (const b of (marks || []).filter(isBox)) {
      cornerMarks(sheet, [left + (b[0] - m.ox) * m.sx, (b[1] - m.oy) * m.sy, left + (b[2] - m.ox) * m.sx, (b[3] - m.oy) * m.sy], clip);
    }
    left += p.width + gap;
  }
  return sheet;
}

/** A part's scale (its px per page px), two decimals: what the caption says. */
export function scaleOf(part) {
  return Math.round(mapOf(part).sx * 100) / 100;
}

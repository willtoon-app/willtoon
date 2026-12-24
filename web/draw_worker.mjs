// SPDX-License-Identifier: AGPL-3.0-only
// 🎨 The drawing engine of the page editor (web/draw.js): it holds one page's pixels, its three edit layers (mul, top,
// frames) and the flattened page every fill looks at, and runs every pixel operation through the shared core
// (mcp/draw_core.mjs, copied to web/mcp/ by tools/sync_mcp.py), so the page paints exactly the pixels an agent's tools
// paint. It runs as a module Web Worker (a fill of a big page takes longer than a frame of the page may wait); when no
// Worker can start, web/draw.js imports this same file and calls handle() in the page.
// It also reads and writes the layers as PNG files itself (zlib through CompressionStream): a canvas would round the
// colours of half-transparent pixels, and saved layers must come back with exactly the same pixels.
import * as C from "./mcp/draw_core.mjs";

// the page being edited: w, h, page / mul / top / frames as {width, height, data}, list = the frame shapes,
// comp = the flattened page (page × mul, then top, then frames), kept up to date region by region
const S = { w: 0, h: 0, page: null, mul: null, top: null, frames: null, list: [], comp: null };

// ---------------------------------------------------------------- regions [x0, y0, x1, y1] (x1, y1 one past the last pixel)
function clip(b) {
  if (!b) return null;
  const x0 = Math.max(0, Math.floor(b[0])), y0 = Math.max(0, Math.floor(b[1]));
  const x1 = Math.min(S.w, Math.ceil(b[2])), y1 = Math.min(S.h, Math.ceil(b[3]));
  return x1 > x0 && y1 > y0 ? [x0, y0, x1, y1] : null;
}
const union = (a, b) => (!a ? b : !b ? a : [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
function crop(pic, b) {
  const [x0, y0, x1, y1] = b, bw = x1 - x0, out = new Uint8ClampedArray(bw * (y1 - y0) * 4);
  for (let y = y0; y < y1; y++) out.set(pic.data.subarray((y * pic.width + x0) * 4, (y * pic.width + x1) * 4), (y - y0) * bw * 4);
  return out;
}
function paste(pic, b, data) {
  const [x0, y0, x1, y1] = b, bw = x1 - x0;
  for (let y = y0; y < y1; y++) pic.data.set(data.subarray((y - y0) * bw * 4, (y - y0 + 1) * bw * 4), (y * pic.width + x0) * 4);
}
const sub = (pic, b) => (pic ? { width: b[2] - b[0], height: b[3] - b[1], data: crop(pic, b) } : null);
/** The flattened page again inside box b (after a change of the layers there). */
function recomp(b) {
  b = clip(b); if (!b) return;
  paste(S.comp, b, C.composite(sub(S.page, b), { mul: sub(S.mul, b), top: sub(S.top, b), frames: sub(S.frames, b) }).data);
}

// ---------------------------------------------------------------- what undo keeps: a region, packed as runs of equal pixels
// (an edit layer is mostly empty or one colour, so a region of a whole-page fill packs into a few bytes)
export function pack(u8) {
  const px = new Uint32Array(u8.buffer, u8.byteOffset, u8.length >> 2), n = px.length;
  let out = new Uint32Array(64), k = 0;
  for (let i = 0; i < n;) {
    const v = px[i]; let j = i + 1;
    while (j < n && px[j] === v) j++;
    if (k + 2 > out.length) { if (out.length * 4 > u8.length) return { n, raw: u8.slice() }; const o = new Uint32Array(out.length * 2); o.set(out); out = o; }
    out[k++] = j - i; out[k++] = v; i = j;
  }
  return { n, runs: out.slice(0, k) };
}
export function unpack(p) {
  if (p.raw) return p.raw.slice();
  const px = new Uint32Array(p.n);
  for (let i = 0, at = 0; i < p.runs.length; i += 2) { px.fill(p.runs[i + 1], at, at + p.runs[i]); at += p.runs[i]; }
  return new Uint8ClampedArray(px.buffer);
}
export const packedBytes = (p) => (p.raw ? p.raw.byteLength : p.runs.byteLength) + 32;

// ---------------------------------------------------------------- PNG (8-bit RGBA written; 8-bit grey / RGB / RGBA read)
const CRC = (() => { const t = new Int32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c; } return t; })();
function crc32(b) { let c = -1; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ -1) >>> 0; }
async function zpipe(u8, stream) { return new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(stream)).arrayBuffer()); }
function chunk(type, data) {
  const out = new Uint8Array(12 + data.length), dv = new DataView(out.buffer);
  dv.setUint32(0, data.length);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8);
  dv.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)));
  return out;
}
/** pic {width, height, data RGBA} -> a PNG Blob (8-bit RGBA, not interlaced, each row with the "sub" filter). */
export async function pngEncode(pic) {
  const w = pic.width, h = pic.height, d = pic.data, row = w * 4 + 1, raw = new Uint8Array(row * h);
  for (let y = 0; y < h; y++) {
    const o = y * row, s = y * w * 4;
    raw[o] = 1;
    for (let i = 0; i < 4 && i < w * 4; i++) raw[o + 1 + i] = d[s + i];
    for (let i = 4; i < w * 4; i++) raw[o + 1 + i] = (d[s + i] - d[s + i - 4]) & 255;
  }
  const ihdr = new Uint8Array(13), dv = new DataView(ihdr.buffer);
  dv.setUint32(0, w); dv.setUint32(4, h); ihdr[8] = 8; ihdr[9] = 6;
  const z = await zpipe(raw, new CompressionStream("deflate"));
  return new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", z), chunk("IEND", new Uint8Array(0))], { type: "image/png" });
}
const paeth = (a, b, c) => { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); return pa <= pb && pa <= pc ? a : pb <= pc ? b : c; };
const Z_SLICE = 8192;   // compressed bytes handed to the inflater at a time (deflate gives at most about 1 MB per 1 kB)
/** The first `need` bytes of a zlib stream, or fewer when the stream ends before. The stream is fed in small slices and
 *  read only as far as needed, then cancelled: a stream that goes on far past its rows is never inflated whole. */
async function inflateRows(z, need) {
  let off = 0;
  const src = new ReadableStream({
    pull(c) { if (off >= z.length) c.close(); else { c.enqueue(z.slice(off, off + Z_SLICE)); off += Z_SLICE; } },
  }, { highWaterMark: 0 });
  const rd = src.pipeThrough(new DecompressionStream("deflate")).getReader(), out = new Uint8Array(need);
  let got = 0;
  try {
    while (got < need) {
      const { done, value } = await rd.read();
      if (done) break;
      const n = Math.min(value.length, need - got);
      out.set(value.subarray(0, n), got); got += n;
    }
  } catch (e) {
    throw new C.DrawError("bad_png", "the picture data does not unpack");
  } finally {
    rd.cancel().catch(() => {});
  }
  return got < need ? out.subarray(0, got) : out;
}
/** PNG bytes -> {width, height, data RGBA} with the exact stored values; null for a kind this reader leaves to the
 * browser (palette, 16-bit, interlaced). A picture over the core's size limits (MAX_SIDE a side, MAX_PIXELS in all) is
 * refused before anything is allocated; the image data is read only as far as its rows. */
export async function pngDecode(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const sig = [137, 80, 78, 71, 13, 10, 26, 10];
  if (b.length < 33 || sig.some((v, i) => b[i] !== v)) throw new C.DrawError("bad_png", "not a PNG picture");
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let p = 8, w = 0, h = 0, depth = 0, ct = 0, inter = 0; const idat = [];
  while (p + 12 <= b.length) {
    const len = dv.getUint32(p), type = String.fromCharCode(b[p + 4], b[p + 5], b[p + 6], b[p + 7]);
    if (p + 12 + len > b.length) throw new C.DrawError("bad_png", "a cut PNG picture");
    const data = b.subarray(p + 8, p + 8 + len);
    if (type === "IHDR") { w = dv.getUint32(p + 8); h = dv.getUint32(p + 12); depth = b[p + 16]; ct = b[p + 17]; inter = b[p + 20]; }
    else if (type === "IDAT") idat.push(data);
    else if (type === "IEND") break;
    p += 12 + len;
  }
  const ch = { 0: 1, 2: 3, 4: 2, 6: 4 }[ct];
  if (w > C.MAX_SIDE || h > C.MAX_SIDE || w * h > C.MAX_PIXELS)
    throw new C.DrawError("bad_png", `picture size ${w} x ${h} is over the limits (${C.MAX_SIDE} px a side, ${C.MAX_PIXELS} px)`);
  if (!w || !h || depth !== 8 || !ch || inter) return null;
  let total = 0; idat.forEach((x) => { total += x.length; });
  const z = new Uint8Array(total); let at = 0; idat.forEach((x) => { z.set(x, at); at += x.length; });
  const stride = w * ch;
  const raw = await inflateRows(z, (stride + 1) * h);
  if (raw.length < (stride + 1) * h) throw new C.DrawError("bad_png", "a cut PNG picture");
  const cur = new Uint8Array(stride), prev = new Uint8Array(stride), out = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], s = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let i = 0; i < stride; i++) {
      const a = i >= ch ? cur[i - ch] : 0, up = prev[i], c = i >= ch ? prev[i - ch] : 0;
      cur[i] = (s[i] + (f === 0 ? 0 : f === 1 ? a : f === 2 ? up : f === 3 ? (a + up) >> 1 : paeth(a, up, c))) & 255;
    }
    for (let x = 0; x < w; x++) {
      const o = (y * w + x) * 4, q = x * ch;
      if (ch === 4) { out[o] = cur[q]; out[o + 1] = cur[q + 1]; out[o + 2] = cur[q + 2]; out[o + 3] = cur[q + 3]; }
      else if (ch === 3) { out[o] = cur[q]; out[o + 1] = cur[q + 1]; out[o + 2] = cur[q + 2]; out[o + 3] = 255; }
      else { out[o] = out[o + 1] = out[o + 2] = cur[q]; out[o + 3] = ch === 2 ? cur[q + 1] : 255; }
    }
    prev.set(cur);
  }
  return { width: w, height: h, data: out };
}
/** The flattened page (core composite) as a PNG Blob. */
export async function flattenPNG(page, layers) { return pngEncode(C.composite(page, layers || {})); }

// ---------------------------------------------------------------- the operations (web/draw.js calls them by name)
const layerOf = (k) => (k === "mul" ? S.mul : k === "top" ? S.top : null);
const fnv = (d) => { let x = 0x811c9dc5; for (let i = 0; i < d.length; i++) { x ^= d[i]; x = Math.imul(x, 0x01000193); } return (x >>> 0).toString(16).padStart(8, "0"); };
const empty = (pic) => { const d = pic.data; for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return false; return true; };
function pic(buf) { return buf ? { width: S.w, height: S.h, data: new Uint8ClampedArray(buf) } : C.newLayer(S.w, S.h); }
// a touched region: before (packed, for undo) and after (raw, for the screen)
function grab(layer, b, fn) {
  const before = pack(crop(layerOf(layer), b));
  fn();
  return { layer, bbox: b, before, after: crop(layerOf(layer), b) };
}
// the box a stroke can touch: its points ± half the brush and a pixel of smooth edge
function strokeBox(pts, size) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  const r = size / 2 + 2;
  return clip([x0 - r, y0 - r, x1 + r + 1, y1 + r + 1]);
}
const OPS = {
  ping: () => ({ ok: true }),
  /** {w, h, page: ArrayBuffer RGBA, mul?, top?: ArrayBuffer | null, list} -> {frames: ArrayBuffer} */
  init(m) {
    C.newLayer(m.w, m.h);   // (checks the size)
    Object.assign(S, { w: m.w, h: m.h });
    S.page = pic(m.page); S.mul = pic(m.mul); S.top = pic(m.top);
    S.list = m.list || []; S.frames = C.renderFrames(S.w, S.h, S.list);
    S.comp = C.composite(S.page, { mul: S.mul, top: S.top, frames: S.frames });
    const f = S.frames.data.slice();
    return { r: { frames: f.buffer }, tr: [f.buffer] };
  },
  /** the lettered page changed (lettered again): the same size, new pixels */
  page(m) { S.page = pic(m.page); recomp([0, 0, S.w, S.h]); return { ok: true }; },
  /** {x, y, color, gap, tol, mode: "keep" | "cover"} -> {area, bbox, leaked, gap, parts} */
  fill(m) {
    const f = C.fillAt(S.comp.data, S.w, S.h, m.x, m.y, { tol: m.tol ?? C.DEFAULT_TOL, gap: m.gap ?? C.DEFAULT_GAP });
    if (!f.area) return { r: { area: 0, parts: [] } };
    const layer = m.mode === "cover" ? "top" : "mul";
    const part = grab(layer, f.bbox, () => C.paintMask(layerOf(layer), f.mask, m.color));
    recomp(f.bbox);
    return { r: { area: f.area, bbox: f.bbox, leaked: f.leaked, gap: f.gap, parts: [part] }, tr: [part.after.buffer] };
  },
  /** {chunks: [points…] (one stroke in pieces of at most 2000 points), size, color, kind: "brush" | "edits" (erase my
   * edits) | "paper" (erase to paper)} -> {bbox, parts} (one region per layer, so undo puts it back in one piece) */
  stroke(m) {
    const chunks = (m.chunks || [m.pts]).map((p) => C.normPoints(p)), b = strokeBox(chunks.flat(), m.size);
    if (!b) return { r: { bbox: null, parts: [] } };
    const parts = [];
    if (m.kind === "brush") parts.push(grab("top", b, () => chunks.forEach((pts) => C.stroke(S.top, pts, { size: m.size, color: m.color }))));
    else {
      parts.push(grab("mul", b, () => chunks.forEach((pts) => C.eraseStroke([S.mul], pts, { size: m.size }))));
      parts.push(grab("top", b, () => chunks.forEach((pts) => {
        C.eraseStroke([S.top], pts, { size: m.size });
        if (m.kind === "paper") C.stroke(S.top, pts, { size: m.size, color: C.PAPER });
      })));
    }
    recomp(b);
    return { r: { bbox: b, parts }, tr: parts.map((p) => p.after.buffer) };
  },
  /** undo / redo: {parts: [{layer, bbox, data (packed)}]} -> the parts as they were (packed) and now (raw) */
  put(m) {
    let all = null;
    const parts = m.parts.map((p) => { const b = clip(p.bbox); all = union(all, b); return grab(p.layer, b, () => paste(layerOf(p.layer), b, unpack(p.data))); });
    recomp(all);
    return { r: { parts }, tr: parts.map((p) => p.after.buffer) };
  },
  /** {list} -> {frames: ArrayBuffer} (the frames layer drawn again) */
  frames(m) {
    const next = C.renderFrames(S.w, S.h, m.list);
    S.list = m.list; S.frames = next; recomp([0, 0, S.w, S.h]);
    const f = next.data.slice();
    return { r: { frames: f.buffer }, tr: [f.buffer] };
  },
  /** {x, y} -> {color: "#rrggbb" of the flattened page there, width: how wide the line under the point is in px, or
   * null where it is an area, not a line (the core's lineWidthAt: the same measure the agent tools give)} */
  pick(m) {
    const x = Math.max(0, Math.min(S.w - 1, Math.round(m.x))), y = Math.max(0, Math.min(S.h - 1, Math.round(m.y))), i = (y * S.w + x) * 4;
    let width = null;
    try { width = C.lineWidthAt(S.comp, x, y); } catch (e) { width = null; }
    return { r: { color: "#" + [0, 1, 2].map((k) => S.comp.data[i + k].toString(16).padStart(2, "0")).join(""), width } };
  },
  // a panel's border measured on the lettered page (the edit layers left out: a fill or a shape beside the border is not
  // border), by the core's rule, the same the agent tools use
  measure: (m) => ({ r: C.measureBorder(S.page, m.box) }),
  /** -> {mul, top, frames: PNG Blob | null (an empty layer)} */
  async encode() {
    const r = {};
    for (const k of C.DRAW_PARTS) { const p = k === "frames" ? S.frames : layerOf(k); r[k] = empty(p) ? null : await pngEncode(p); }
    return { r };
  },
  /** for the tests: a hash of each layer and of the flattened page, and one pixel of each */
  info(m) {
    const px = (p) => (m.at ? Array.from(p.data.subarray((m.at[1] * S.w + m.at[0]) * 4, (m.at[1] * S.w + m.at[0]) * 4 + 4)) : null);
    return { r: { w: S.w, h: S.h, list: S.list, hash: { mul: fnv(S.mul.data), top: fnv(S.top.data), frames: fnv(S.frames.data), comp: fnv(S.comp.data) },
      at: m.at ? { mul: px(S.mul), top: px(S.top), frames: px(S.frames), comp: px(S.comp) } : null } };
  },
  /** whole layers, packed (🗑 keeps them for undo) */
  snapshot() { return { r: { mul: pack(crop(S.mul, [0, 0, S.w, S.h])), top: pack(crop(S.top, [0, 0, S.w, S.h])) } }; },
  async flatten(m) { return { r: { png: await flattenPNG(m.page, m.layers) } }; },
  async decode(m) { const p = await pngDecode(new Uint8Array(await m.blob.arrayBuffer())); return p ? { r: p, tr: [p.data.buffer] } : { r: null }; },
};
/** One operation {op, …} -> {r: the answer, tr: buffers that may be moved instead of copied}. Errors are thrown. */
export async function handle(m) {
  const f = OPS[m && m.op];
  if (!f) throw new C.DrawError("bad_option", "unknown operation");
  if (m.op !== "ping" && m.op !== "init" && m.op !== "flatten" && m.op !== "decode" && !S.page) throw new C.DrawError("bad_image", "no page loaded");
  const out = await f(m);
  return out.r !== undefined ? out : { r: out };
}
// as a Worker: one message per operation, answered with the same id
if (typeof WorkerGlobalScope !== "undefined" && typeof self !== "undefined" && self instanceof WorkerGlobalScope) {
  self.onmessage = async (e) => {
    const id = e.data && e.data.id;
    try {
      const { r, tr } = await handle(e.data);
      self.postMessage({ id, ok: true, r }, tr || []);
    } catch (err) {
      self.postMessage({ id, ok: false, code: (err && err.code) || "", message: String((err && err.message) || err) });
    }
  };
}

// SPDX-License-Identifier: AGPL-3.0-only
// Made-up pictures for the stand and its tests: a plain page with a few "panels" and a white "bubble", as a PNG (no
// library: zlib from Node, CRC-32 by hand). Also reads a PNG's size from its header.
import { deflateSync } from "node:zlib";

const CRC_T = new Uint32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
export function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_T[(c ^ b) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type, "latin1"), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}

/** A w×h RGB page: background `bg`, panel lines, a white bubble; `mark` (0…255) shifts the shade so pages differ. */
export function makePage(w = 300, h = 420, bg = [236, 232, 220], mark = 0) {
  const rows = [];
  for (let y = 0; y < h; y++) {
    const row = Buffer.alloc(1 + w * 3);   // filter byte 0
    for (let x = 0; x < w; x++) {
      let c = bg;
      const border = x < 6 || x >= w - 6 || y < 6 || y >= h - 6 || Math.abs(y - h / 2) < 2;
      const bubble = ((x - w * 0.35) ** 2) / (w * 0.2) ** 2 + ((y - h * 0.25) ** 2) / (h * 0.08) ** 2 < 1;
      const stripe = (x + y + mark) % 40 < 3;
      if (border) c = [30, 30, 36];
      else if (bubble) c = [255, 255, 255];
      else if (stripe) c = [Math.max(0, bg[0] - 40), Math.max(0, bg[1] - 40 + (mark % 40)), Math.max(0, bg[2] - 40)];
      row[1 + x * 3] = c[0]; row[2 + x * 3] = c[1]; row[3 + x * 3] = c[2];
    }
    rows.push(row);
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4);
  ihdr[8] = 8; ihdr[9] = 2; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(Buffer.concat(rows))), chunk("IEND", Buffer.alloc(0))]);
}

/** -> {w, h} of a PNG, or null. */
export function pngSize(buf) {
  const b = Buffer.from(buf);
  if (b.length < 24 || b.readUInt32BE(0) !== 0x89504e47) return null;
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}

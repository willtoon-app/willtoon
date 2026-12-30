// SPDX-License-Identifier: AGPL-3.0-only
// What every part of the extension knows about a picture: where it comes from, how big it may be, what its first bytes say it is, and
// how it travels between the parts (as text, a data: address: the one form that every browser hands on).
"use strict";
var wtPicture = globalThis.wtPicture || (() => {
  const MAX = 40 * 1048576, DOTS = 40e6, SIDE = 32000;   // bytes; and for a picture drawn anew here: its points and its longest side (our page works with no more)

  /** The one website a picture comes from, or null: { host, at }, `at` as the browser is asked for it. A picture without an address (data:,
   *  blob:) has none, and a host counts only with a plain name: in the browser's question a star would stand for every website. */
  function place(src) {
    let u; try { u = new URL(src); } catch (e) { return null; }
    if (!/^https?:$/.test(u.protocol) || !/^(?:[a-z0-9_-]+(?:\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\])$/.test(u.hostname)) return null;
    return { host: u.hostname, at: `${u.protocol}//${u.hostname}/*` };
  }
  /** How much smaller a picture of this size must be drawn (1: as it is). */
  const fit = (w, h) => Math.min(1, SIDE / Math.max(w, h), Math.sqrt(DOTS / (w * h)));
  const text = (b, from, to) => String.fromCharCode(...b.subarray(from, to));

  /** The kind of a picture by its first bytes, or "" for anything else (a web page, an SVG, a video). What a site calls it does not count. */
  function kind(b) {
    if (b[0] === 0x89 && text(b, 1, 4) === "PNG") return "image/png";
    if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "image/jpeg";
    if (text(b, 0, 4) === "GIF8") return "image/gif";
    if (text(b, 0, 4) === "RIFF" && text(b, 8, 12) === "WEBP") return "image/webp";
    if (text(b, 4, 8) === "ftyp" && /avif|avis/.test(text(b, 8, 40))) return "image/avif";
    return "";
  }

  // (a script in a page may not touch bytes that the page's side made, so they are read as text)
  const asText = (blob) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(r.error); r.readAsDataURL(blob); });
  function bytes(base64) { const s = atob(base64), b = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i); return b; }

  /** A blob as { data } with its true kind, or { why: "big" | "none" }. */
  async function pack(blob) {
    if (!blob?.size) return { why: "none" };
    if (blob.size > MAX) return { why: "big" };
    const type = kind(bytes((await asText(blob.slice(0, 64))).replace(/^[^,]*,/, "")));
    if (!type) return { why: "none" };
    return { data: `data:${type};base64,` + (await asText(blob)).replace(/^[^,]*,/, "") };
  }

  /** Asks for a picture and packs the answer. As soon as it is too much, or takes longer than `ms`, the request itself is ended. */
  async function get(src, how, ms) {
    const stop = new AbortController(), late = setTimeout(() => stop.abort(), ms), big = () => { stop.abort(); return { why: "big" }; };
    try {
      const r = await fetch(src, { ...how, signal: stop.signal }); if (!r.ok || !r.body) return { why: "none" };
      if (Number(r.headers.get("content-length")) > MAX) return big();
      const parts = [], from = r.body.getReader(); let size = 0;
      for (let p; !(p = await from.read()).done;) { size += p.value.byteLength; if (size > MAX) return big(); parts.push(p.value); }
      return await pack(new Blob(parts));
    } finally { clearTimeout(late); }
  }

  /** The way back: a blob, or null when the text is no picture of ours. */
  function unpack(data) {
    const m = typeof data === "string" && data.length < MAX * 1.4 && /^data:(image\/(?:png|jpeg|gif|webp|avif));base64,/.exec(data);
    if (!m) return null;
    let b; try { b = bytes(data.slice(m[0].length)); } catch (e) { return null; }
    return kind(b) === m[1] ? new Blob([b], { type: m[1] }) : null;
  }
  /** By this a picture is known again: how long it is, and what stands at a thousand places of it. */
  const print = (data) => (data ? data.length + ":" + Array.from({ length: 1000 }, (_, i) => data[Math.floor((i * data.length) / 1000)]).join("") : "");
  return { place, fit, kind, pack, get, unpack, print };
})();

// SPDX-License-Identifier: AGPL-3.0-only
// A server of this app with an access key (config server.token): the key travels in the Authorization header only, never
// in an address the page builds (an address ends up in the browser's history, copied links and proxy logs).
// - The key: asked in a small box after a 401 (accessAsk), kept in sessionStorage (this tab) or, with "Remember on this
//   device" ticked, in localStorage (app.js token() reads both); "Forget the access key" clears both.
// - Pictures: fetched with the header and shown through blob: addresses (accessPicUrl / accessPicLoad), opened when they
//   come near the view, released when no page shows them any more and when another project opens.
// - Live events: GET /api/events read through fetch() as a text/event-stream (an EventSource cannot send a header),
//   connected again after a break with a growing pause (accessEvents).
// - The .cbz download: POST …/download-ticket answers an address with a one-time ticket (60 s, that project only), opened
//   as a download, so a large file still streams to disk.
// Without a key (the default 127.0.0.1 server) pictures and the download keep their plain addresses. The hosted mode
// (web/cloud.js) has its own pictures, polling and download; nothing here runs there.
"use strict";
const ACCESS = { pics: new Map(), gen: 0, asking: null, ev: null, io: null, ioRoot: null, ioStrip: null, watchSoon: false, pruneT: 0 };
const accessOn = () => !inCloud() && !!token();

// ---------------------------------------------------------------- the key: asked, kept, forgotten
function accessKeep(key, remember) {
  for (const s of [sessionStorage, localStorage]) { try { s.removeItem(TOKEN_KEY); } catch (e) { /* storage blocked */ } }
  try { (remember ? localStorage : sessionStorage).setItem(TOKEN_KEY, key); } catch (e) { /* storage blocked */ }
  accessSetRow();
}
// the box after a 401: -> true when a key was given (the caller asks again), false when it was cancelled; calls that
// meet a 401 meanwhile wait for the same box
function accessAsk() {
  if (inCloud()) return Promise.resolve(false);
  if (ACCESS.asking) return ACCESS.asking;
  const box = $("#access");
  if (!box) return Promise.resolve(false);
  ACCESS.asking = new Promise((done) => {
    let settled = false;
    const finish = (ok) => { if (settled) return; settled = true; OV.onClose.access = null; ACCESS.asking = null; done(ok); };
    const go = () => {
      const key = $("#ak-key").value.trim();
      if (!key) { $("#ak-key").focus(); return; }
      accessKeep(key, $("#ak-remember").checked);
      $("#ak-key").value = "";
      finish(true); ovClose("access");
      accessAgain();
    };
    $("#ak-key").value = ""; $("#ak-remember").checked = false;
    $("#ak-ok").onclick = go;
    $("#ak-key").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } };
    $("#ak-cancel").onclick = () => ovClose("access");
    OV.onClose.access = () => finish(false);   // ✕, Esc
    ovOpen("access", true);
    $("#ak-key").focus();
  });
  return ACCESS.asking;
}
// a new key: pictures that could not open and a waiting event stream try again at once
function accessAgain() {
  $$('img[data-awatch]').forEach((im) => { delete im.dataset.awatch; });
  accessPicsWatch();
  if (ACCESS.ev) ACCESS.ev.now();
}
// unsaved edits on the page: asked once (the page's own words) before a reload that drops them; yes = no second question
// from the browser
function mgLeaveOk() {
  if (typeof MG === "undefined" || !MG.job || !kpLost()) return true;
  if (!confirm(kpLeaveWords())) return false;
  MG.dirty.clear(); kpDrop(MG.job.id);
  return true;
}
function accessForget() {
  if (!mgLeaveOk()) return;
  for (const s of [sessionStorage, localStorage]) { try { s.removeItem(TOKEN_KEY); } catch (e) { /* storage blocked */ } }
  accessPicsDrop();
  location.reload();   // a clean page: it asks for the key again
}
// ⚙ Settings: the "forget" row, shown while this browser keeps a key of a local server
function accessSetRow() {
  const sec = $("#set-sec-access"); if (sec) sec.hidden = inCloud() || !token();
}

// ---------------------------------------------------------------- pictures: fetched with the header, shown from memory
// Until a picture has been fetched its <img> shows a blank picture whose address names the file (#apic=…, after the # of
// a data: address); it is fetched when it comes near the view and swapped in.
const ACCESS_BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
const accessBlankFor = (path) => ACCESS_BLANK + "#apic=" + encodeURIComponent(path);
const accessPicOfBlank = (src) => { const i = String(src || "").indexOf("#apic="); return src?.startsWith(ACCESS_BLANK) && i > 0 ? decodeURIComponent(src.slice(i + 6)) : ""; };
const accessHeaders = () => (token() ? { Authorization: "Bearer " + token() } : {});
function accessPicUrl(path) {
  const c = ACCESS.pics.get(path);
  if (c?.url) { c.used = Date.now(); return c.url; }
  return accessBlankFor(path);   // (accessPicsWatch fetches it when it comes into view)
}
// only the page's own pictures are fetched with the key: an address that markup names (#apic=, data-apic) and that is
// not a project file of this server is refused before any request. The path must stay the same once resolved on this
// origin, so no ../ or %2e%2e segment walks from a project file to another route.
const ACCESS_PIC_PATH = /^\/api\/projects\/[^/?#]+\/file\//;
function accessPicOk(path) {
  const s = String(path || "");
  if (!ACCESS_PIC_PATH.test(s)) return false;
  try { const u = new URL(s, location.origin); return u.origin === location.origin && u.pathname + u.search === s; } catch (e) { return false; }
}
function accessPicLoad(path) {
  if (!accessPicOk(path)) return Promise.reject(new Error("not a page picture"));
  const have = ACCESS.pics.get(path);
  if (have?.url) { have.used = Date.now(); return Promise.resolve(have.url); }
  if (have?.wait) return have.wait;
  const c = { wait: null, url: "", used: Date.now() }, gen = ACCESS.gen;
  ACCESS.pics.set(path, c);
  c.wait = (async () => {
    let r;
    try { r = await fetch(apiUrl(path), { headers: accessHeaders() }); } catch (err) { throw new Error(t("toast.netFail")); }
    if (!r.ok) throw new Error(String(r.status));
    const blob = await r.blob();
    if (ACCESS.gen !== gen || ACCESS.pics.get(path) !== c) throw new Error("stale");
    c.url = URL.createObjectURL(blob); c.wait = null; c.used = Date.now();
    const mark = accessBlankFor(path);
    $$("img").forEach((im) => { if (im.getAttribute("src") === mark) { im.dataset.apic = path; im.src = c.url; } });
    accessPicsPrune();
    return c.url;
  })();
  c.wait.catch(() => { if (ACCESS.pics.get(path) === c) ACCESS.pics.delete(path); });
  return c.wait;
}
// the blank pictures on the page: fetched when they come near the view (the reader's strip scrolls inside #mgr-stage)
function accessPicsWatch() {
  if (ACCESS.watchSoon || !accessOn()) return;
  ACCESS.watchSoon = true;
  queueMicrotask(() => {
    ACCESS.watchSoon = false;
    const seen = (ents, io) => ents.forEach((en) => { if (!en.isIntersecting) return; io.unobserve(en.target);
      const p = accessPicOfBlank(en.target.getAttribute("src")); if (p) accessPicLoad(p).catch(() => {}); });
    ACCESS.io ||= new IntersectionObserver(seen, { rootMargin: "600px" });
    const st = $("#mgr-stage");
    if (ACCESS.ioRoot !== st) { ACCESS.ioRoot = st; ACCESS.ioStrip = st ? new IntersectionObserver(seen, { root: st, rootMargin: "150% 0px" }) : null; }
    $$('img[src^="data:image/gif"]').forEach((im) => {
      const src = im.getAttribute("src");
      if (im.dataset.awatch === src || !accessPicOfBlank(src)) return;
      im.dataset.awatch = src;
      (st && ACCESS.ioStrip && st.contains(im) ? ACCESS.ioStrip : ACCESS.io).observe(im);
    });
    accessPicsPrune();
  });
}
// fetched pictures that no page shows any more leave memory (a few recent ones of the open project stay for turning back
// and forth); pictures of another project leave at once
function accessPicsPrune() {
  clearTimeout(ACCESS.pruneT);
  ACCESS.pruneT = setTimeout(() => {
    const shown = new Set($$("img").map((im) => im.getAttribute("src")));
    const here = typeof MG !== "undefined" && MG.job ? `/api/projects/${encodeURIComponent(MG.job.id)}/` : "\u0000";
    const idle = [...ACCESS.pics.entries()].filter(([, c]) => c.url && !shown.has(c.url)).sort((a, b) => b[1].used - a[1].used);
    idle.forEach(([p, c], i) => { if (i >= 6 || !p.startsWith(here)) { URL.revokeObjectURL(c.url); ACCESS.pics.delete(p); } });
  }, 1500);
}
// every fetched picture leaves memory (the key is forgotten)
function accessPicsDrop() {
  ACCESS.gen++;
  ACCESS.pics.forEach((c) => { if (c.url) URL.revokeObjectURL(c.url); });
  ACCESS.pics.clear();
}

// ---------------------------------------------------------------- live events: a text/event-stream read through fetch()
// on = {event name: (parsed data) => …}; onOpen() after each connection, onBreak() when one ends or fails. The pause
// before the next try grows from 1 s to 30 s while connections keep failing; -> {close(), now()}
function accessEvents(on, onOpen, onBreak) {
  const ctl = { stop: false, ac: null, timer: 0, wait: 1000 };
  const fire = (block) => {
    let name = "message", data = [];
    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const i = line.indexOf(":"), k = i < 0 ? line : line.slice(0, i), v = i < 0 ? "" : line.slice(i + 1).replace(/^ /, "");
      if (k === "event") name = v; else if (k === "data") data.push(v);
    }
    if (!data.length || !on[name]) return;
    try { on[name](JSON.parse(data.join("\n"))); } catch (e) { /* a broken line */ }
  };
  const run = async () => {
    ctl.timer = 0;
    if (ctl.stop) return;
    ctl.ac = new AbortController();
    const t0 = Date.now();
    try {
      const r = await fetch(apiUrl("/api/events"), { headers: { Accept: "text/event-stream", ...accessHeaders() }, cache: "no-store", signal: ctl.ac.signal });
      if (!r.ok || !r.body) throw new Error(String(r.status));
      onOpen();
      const rd = r.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await rd.read();
        if (done) break;
        buf = (buf + dec.decode(value, { stream: true })).replace(/\r\n?/g, "\n");
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) { fire(buf.slice(0, i)); buf = buf.slice(i + 2); }
      }
    } catch (e) { /* the server went away, refused, or close() */ }
    if (ctl.stop) return;
    onBreak();
    if (Date.now() - t0 > 30000) ctl.wait = 1000;   // a connection that held a while: the next try comes soon again
    ctl.timer = setTimeout(run, ctl.wait);
    ctl.wait = Math.min(30000, ctl.wait * 2);
  };
  run();
  return {
    close() { ctl.stop = true; clearTimeout(ctl.timer); ctl.ac?.abort(); },
    now() { if (ctl.stop || !ctl.timer) return; clearTimeout(ctl.timer); ctl.timer = 0; ctl.wait = 1000; run(); },
  };
}

// ---------------------------------------------------------------- the .cbz download with a one-time ticket
async function accessDownload(id) {
  try {
    const r = await postJSON(`/api/projects/${encodeURIComponent(id)}/download-ticket`, {});
    const a = document.createElement("a");
    a.href = apiUrl(r.url); a.download = ""; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();
  } catch (e) { if (!e.stale) toast(tLater(t, "access.dlFail", { msg: e.message }), true); }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#ak-close")?.addEventListener("click", () => ovClose("access"));
  $("#set-access-forget")?.addEventListener("click", accessForget);
  accessSetRow();
  // a page link opened with the key: the ticket's address instead of the plain one
  $("#mg-download")?.addEventListener("click", (e) => {
    if (!accessOn() || typeof MG === "undefined" || !MG.job) return;
    e.preventDefault(); accessDownload(MG.job.id);
  });
  new MutationObserver(() => { if (accessOn()) accessPicsWatch(); }).observe(document.body, { childList: true, subtree: true });
  // a fetched picture released while it still showed: fetched again, without a reload
  document.addEventListener("error", (e) => {
    const im = e.target; if (!(im instanceof HTMLImageElement) || !accessOn()) return;
    const path = im.dataset.apic; if (!path || !im.src.startsWith("blob:")) return;
    if (ACCESS.retried?.[path] && Date.now() - ACCESS.retried[path] < 10000) return;   // not again and again
    ACCESS.retried = { ...(ACCESS.retried || {}), [path]: Date.now() };
    const c = ACCESS.pics.get(path); if (c?.url === im.src) ACCESS.pics.delete(path);
    im.src = accessBlankFor(path);
    accessPicLoad(path).catch(() => {});
  }, true);
});

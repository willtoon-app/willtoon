// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: page helpers shared by projects.js (the project panel + reader).
// Server: transapp/server.py (docs/CONTRACT.md §5). No framework, no build step.
"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const APP = { info: null, settings: null, llm: null };
const TOKEN_KEY = "transapp_token_v1";
// (web/cloud.js adds the cloud mode; without it, or on a local server, the page works as before)
// the page's words come from i18n.js (t, srvText, uiLang); if it did not load, the page still runs (built texts show their keys)
if (typeof t !== "function") { window.t = (k) => k; window.tHas = () => false; window.srvText = (s) => s; window.uiLang = () => "en"; window.tn = (k) => k; }
if (typeof tLater !== "function") window.tLater = (f, ...a) => () => f(...a);

// ---------------------------------------------------------------- utilities
// msg: the words, or their recipe (tLater(t, "key", vars) or () => …): a toast still showing is worded again in a new
// page language (web/i18n.js tSay). -> the note that says it
// a failure stands as long as it takes to read it: 50 ms a character, twice that for Korean, Japanese and Chinese, 12 s at most
const toastMs = (text, ms) => Math.max(ms, Math.min(12000, [...text].reduce((n, c) => n + (c > "\u2e7f" ? 100 : 50), 0)));
function toast(msg, err = false, ms = 3500) {
  const d = document.createElement("div");
  if (typeof tSay === "function") tSay(d, msg); else d.textContent = typeof msg === "function" ? msg() : msg;
  if (!d.textContent) return;
  if (err) { d.className = "err"; ms = toastMs(d.textContent, ms); }
  // news is read out politely, a failure at once: two live regions inside #toast (made again if something emptied #toast)
  const box = $("#toast"); if (!box) return;
  const id = err ? "toast-alert" : "toast-say";
  let q = box.querySelector("#" + id);
  if (!q) {
    q = document.createElement("section"); q.id = id; q.setAttribute("role", err ? "alert" : "status");
    if (!err) q.setAttribute("aria-live", "polite");
    if (err) box.appendChild(q); else box.prepend(q);
  }
  // a failure said again in the same words (a key held down) is the note that stands or waits already: one that stands has its
  // full time again. Nothing new comes into the region, so a screen reader reads it once
  const same = err && [...q.children].find((x) => x.textContent === d.textContent);
  if (same) { same.stand = Math.max(same.stand, ms); if (!same.hidden) toastStand(same); return same; }
  q.appendChild(d);
  if (!err) { setTimeout(() => d.remove(), ms); return d; }
  d.onclick = () => { clearTimeout(d.timer); d.remove(); toastTurn(); };   // (it may lie over a button: a tap puts it away)
  d.hidden = true; d.stand = ms; toastTurn();
  return d;
}
function toastStand(d) { clearTimeout(d.timer); d.timer = setTimeout(() => { d.remove(); toastTurn(); }, d.stand); }
// Failure notes stand longer and are longer: on a phone three of them lay over the middle of the page and took the finger's
// touch. Together they take at most TOAST_ROOM of the window's height (one alone may be higher): one that finds no room
// takes the place of the oldest, once that has stood TOAST_READ ms, and waits (hidden, in its place) until then. None is lost
const TOAST_ROOM = 0.35, TOAST_READ = 3500;
let toastTimer = 0;
function toastTurn() {
  clearTimeout(toastTimer);
  const q = $("#toast-alert"); if (!q) return;
  for (let d; (d = [...q.children].find((x) => x.hidden));) {
    const up = [...q.children].filter((x) => !x.hidden), now = Date.now();
    d.hidden = false;
    while (up.length && q.offsetHeight > innerHeight * TOAST_ROOM && now - up[0].since >= TOAST_READ) up.shift().remove();
    if (up.length && q.offsetHeight > innerHeight * TOAST_ROOM) {
      d.hidden = true;
      toastTimer = setTimeout(toastTurn, Math.max(50, TOAST_READ - (now - up[0].since)));
      return;
    }
    d.since = now; toastStand(d);
  }
}
const inCloud = () => false;   // the shared scripts' switch to the hosted service: always off in this build
// a local server's access key: this tab's (sessionStorage), else the one remembered on this device (localStorage); it is
// sent in the Authorization header only, never in an address (web/access.js asks for it and forgets it)
const tokenKept = () => { for (const s of ["sessionStorage", "localStorage"]) { try { const v = window[s].getItem(TOKEN_KEY); if (v) return v; } catch (e) { /* storage blocked */ } } return ""; };
const token = () => tokenKept();
// Where the API lives: the same origin by default; a page served from somewhere else (a static host) names the server in
// <meta name="transapp-api" content="https://…"> (no slash at the end). Every "/api/…" address goes through apiUrl().
const API_BASE = (document.querySelector('meta[name="transapp-api"]')?.content || "").replace(/\/+$/, "");
const apiUrl = (path) => (path.startsWith("/api") || path.startsWith("/fonts/") ? API_BASE + path : path);
async function api(path, opts = {}, again = true) {
  const headers = { ...(opts.headers || {}), ...(token() ? { Authorization: "Bearer " + token() } : {}) };
  // a network failure (offline, the server down) in the page's own words, not the browser's English "Failed to fetch"
  let r;
  try { r = await fetch(apiUrl(path), { ...opts, headers }); }
  catch (err) { const e = new Error(t("toast.netFail")); e.net = true; throw e; }
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (r.status === 401 && again) {   // a server with an access key: asked once (web/access.js), then this call again
    if (await accessAsk()) return api(path, opts, false);
  }
  if (!r.ok) {   // the server's fixed messages in the page's language (i18n.js srvText), others as they came
    const msg = srvText(typeof body === "string" ? body : (body.error?.message || body.error || JSON.stringify(body)));
    const e = new Error(msg);
    e.body = body; e.status = r.status; throw e;
  }
  return body;
}
const sendJSON = (method) => (path, data) => api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const postJSON = sendJSON("POST"), putJSON = sendJSON("PUT");
// exact form for measured times: 48 s · 3 min 21 s · 1 h 05 min; Korean and Japanese write no leading zero (1분 3초, 1分3秒)
const fmtTook = (s) => {
  s = Math.round(s);
  const pad = (v) => (uiLang() === "en" ? String(v).padStart(2, "0") : String(v));
  return s < 60 ? t("time.s", { s }) : s < 3600 ? t("time.ms", { m: Math.floor(s / 60), s: pad(s % 60) })
    : t("time.hm", { h: Math.floor(s / 3600), m: pad(Math.round((s % 3600) / 60)) });
};
// POST a form with files, reporting the upload's progress (fetch cannot): onProgress(percent). Same answers and errors as api().
function apiUpload(path, fd, onProgress, again = true) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", apiUrl(path));
    if (token()) x.setRequestHeader("Authorization", "Bearer " + token());
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(Math.min(100, Math.floor((100 * e.loaded) / e.total))); };
    x.onerror = () => reject(new Error(t("toast.netFail")));
    x.onload = async () => {
      let body = x.responseText;
      try { body = JSON.parse(body); } catch (e) { /* a plain text answer */ }
      if (x.status === 401 && again && await accessAsk()) {   // a server with an access key: asked once (as api())
        apiUpload(path, fd, onProgress, false).then(resolve, reject); return;
      }
      if (x.status < 200 || x.status >= 300) {
        const e = new Error(srvText(typeof body === "string" ? body : (body?.error?.message || body?.error || JSON.stringify(body))));
        e.body = body; e.status = x.status; reject(e); return;
      }
      resolve(body);
    };
    x.send(fd);
  });
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ---------------------------------------------------------------- ⚙ Settings and the other boxes by keyboard: the focus
// goes into the box when it opens, Tab stays inside it, Esc closes it, and the focus goes back to what opened it
// over = true: a small box opened from inside another one stays on top of it; closing it
// gives the keyboard back to the box below, and closing the box below closes it too
const OV = { open: null, opener: null, onClose: {}, below: [] };   // onClose[id]: what else closing that box does
// (what lies in a closed <details> has a place on the page but takes no focus: only checkVisibility tells; its summary does.
// Round buttons of one group are one stop: the marked one)
const ovFocusables = (box) => [...box.querySelectorAll('button, select, input, textarea, summary, a[href], [tabindex]:not([tabindex="-1"])')]
  .filter((el) => !el.disabled && el.getClientRects().length > 0 && el.checkVisibility?.() !== false)
  .filter((el, _, all) => el.type !== "radio" || el.checked || !el.name || !all.some((r) => r.type === "radio" && r.checked && r.name === el.name && r.form === el.form));
function ovOpen(id, over = false) {
  const el = document.getElementById(id);
  if (OV.open !== id) {
    if (over && OV.open) OV.below.push({ open: OV.open, opener: OV.opener });
    else { while (OV.open) ovClose(OV.open, false); }
    OV.opener = document.activeElement;
  }
  OV.open = id; el.hidden = false;
  ovFocusables(el)[0]?.focus();
}
function ovClose(id, back = true) {
  const el = document.getElementById(id);
  // a box below this one: the boxes opened over it close first
  if (OV.open !== id && OV.below.some((b) => b.open === id)) { while (OV.open && OV.open !== id) ovClose(OV.open, false); }
  if (el && !el.hidden) { el.hidden = true; OV.onClose[id]?.(); }
  if (OV.open !== id) return;
  const o = OV.opener, prev = OV.below.pop();
  OV.open = prev?.open || null; OV.opener = prev?.opener || null;
  if (back && o && document.contains(o) && o.getClientRects().length) o.focus();
}
document.addEventListener("keydown", (e) => {
  if (!OV.open) return;
  const box = document.getElementById(OV.open);
  if (!box || box.hidden) { const p = OV.below.pop(); OV.open = p?.open || null; OV.opener = p?.opener || null; return; }
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); ovClose(OV.open); return; }
  if (e.key !== "Tab" || box.id === "dr-ed") return;   // (Draw is a part of ✎ Edit mode's window: Tab goes round there, reader.js)
  const f = ovFocusables(box), i = f.indexOf(document.activeElement);
  if (!f.length) { e.preventDefault(); return; }
  // (the focus on something that is no stop itself, such as the heading a link led to: on from there, not from the top)
  const a = document.activeElement;
  if (i < 0 && a && a !== box && box.contains(a)) {
    const n = f.findIndex((el) => a.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING), to = e.shiftKey ? (n < 0 ? f.length : n) - 1 : n;
    e.preventDefault(); (f[to] || f[e.shiftKey ? f.length - 1 : 0]).focus(); return;
  }
  if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
  else if (!e.shiftKey && (i < 0 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
}, true);

// ---------------------------------------------------------------- languages (from GET /api/info = langs.describe())
// the comic languages' names in the page's language (i18n.js lang.*); the server's English name for any other code
const langName = (code) => (tHas("lang." + code) ? t("lang." + code) : APP.info?.langs?.[code]?.name || code);
// the comic languages wherever the page lists them, in the server's own order (langs.LANGS): English first (the default
// and fallback language), then by ISO 639 language code; a code not named here goes last
const LANG_ORDER = ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"];
// (only keys that are language codes: the list comes from the server and goes into markup)
const langCodes = (L) => Object.keys(L || {}).filter((c) => /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/.test(c)).sort((a, b) => ((LANG_ORDER.indexOf(a) + 1) || 99) - ((LANG_ORDER.indexOf(b) + 1) || 99));
const langNative = (code) => APP.info?.langs?.[code]?.native || code;
const targetOf = (code) => APP.info?.langs?.[code]?.target || { fonts: {}, css: {}, directions: ["horizontal"], default_font: "" };
// a direction's label in a picker (⚙ Settings: long = the vertical one says columns, right to left); "Automatic" says what
// the engine does for that target (transapp/worker/typeset.py pick_direction): a target lettered vertically by default
// starts in columns (flat wide boxes in lines), any other in lines (columns tried only where lines do not fit)
function dirLabel(tg, d, long = false) {
  const k = d === "auto" ? (tg?.direction === "vertical" ? "dirOpt.auto" : "dirOpt.autoLines")
    : d === "vertical" ? (long ? "dirOpt.verticalLong" : "dirOpt.vertical") : d === "horizontal" ? "dirOpt.horizontal" : "";
  return k ? t(k) : d;
}
const sourceOf = (code) => APP.info?.langs?.[code]?.source || { page_rtl: false, strip_ratio: 0 };
const fontLabel = (dst, key) => String(targetOf(dst).fonts[key] || key).split(" (")[0];
// a font in the pickers: the family name as it is, its note in the page's language (i18n.js font.<key>), else the server's label
const fontText = (dst, key) => (tHas("font." + key) ? `${fontLabel(dst, key)} (${t("font." + key)})` : String(targetOf(dst).fonts[key] || key));
function fontStyle(dst, key) { const f = targetOf(dst).css?.[key]; return f ? `font-family:'${f[0]}',sans-serif;font-weight:${f[1]};font-style:${f[2] || "normal"}` : ""; }
// the fonts shipped with the app (info.faces): the page loads them from the server, so a line's preview is in its real font
// on any device; fonts of the server's machine are named by family only (shown when this device has them too)
// (the FontFace API, not an inline <style>: the hosted site's Content-Security-Policy allows no inline styles)
function fontFaces() {
  if (typeof FontFace === "undefined" || !document.fonts) return;
  APP.faces?.forEach((ff) => document.fonts.delete(ff));
  APP.faceUrls = [];
  const faces = (APP.info?.faces || []).map((f) => {
    const url = apiUrl("/fonts/" + encodeURIComponent(f.file));
    APP.faceUrls.push(url);
    return new FontFace(String(f.family).replace(/['"\\]/g, ""), `url("${url}")`,
      { weight: String(Number(f.weight) || 400), style: f.style === "italic" ? "italic" : "normal", display: "swap" });
  });
  APP.faces = faces;
  const add = () => { if (APP.faces === faces) faces.forEach((ff) => document.fonts.add(ff)); };
  add();
}
// Styles computed in script (a progress bar's width, a text box's place, a line's font) are written into HTML as
// data-css="…" and set here through the CSSOM: the Content-Security-Policy refuses style="…" attributes, not el.style
function cssApply(root = document) {
  root.querySelectorAll("[data-css]").forEach((el) => { el.style.cssText = el.dataset.css; el.removeAttribute("data-css"); });
}
new MutationObserver((list) => { if (list.some((m) => m.addedNodes.length)) cssApply(); })
  .observe(document.documentElement, { childList: true, subtree: true });

// ---------------------------------------------------------------- what draws itself (the clock, the readings) and a press
// A press counts only when what was pressed is still there at the release. So while a finger, the mouse button or the space
// bar is down, whatever draws by itself waits: `await pressEnd()` after its answer came, or afterPress(draw). It goes on right
// after the click, or after 2 s of holding (the clock must not stand); presses one after another without a click (a finger
// that draws) hold it back 5 s, then it goes on between two of them.
// of: each press that is on, with the project that was open when it began: a finger or the mouse by its number, a key by its
// name. So a key pressed while the mouse is held (or a second finger) changes nothing about the first press. What acts on the
// open project asks for it at the release; when another one is there by then (held for longer than the drawing waits), the
// click does nothing. hand, key: the press a click comes from, the last one of its kind (a key's click has detail 0). The same
// for the second click of a double click (first: the project at its first one) and for Enter held down, which clicks again
// and again: the other project comes right after the first click.
const PRESS = { on: false, p: null, go: null, t: 0, at: 0, of: new Map(), hand: null, key: null, first: "" };
const pressOpen = () => (typeof MG !== "undefined" && MG.job?.id) || "";
const PRESS_FREE = "header, footer, .mg-side, #now-pop, #nc-screen, #toast, #agent-live, .overlay:not(#box-quote, #rp, #ex, #ed-ask, #dr-ed)";
// (a press that became no click, a drag or a scroll, is forgotten: a later click without one, a screen reader's, is its own)
const pressGone = (by) => { const x = PRESS.of.get(by); setTimeout(() => { if (PRESS.of.get(by) === x) PRESS.of.delete(by); }, 1000); };
const pressEnd = () => (PRESS.on ? PRESS.p : null);
const afterPress = (draw) => { if (PRESS.on) PRESS.p.then(() => draw()); else draw(); };
function pressOver(ms) {
  clearTimeout(PRESS.t);
  PRESS.t = setTimeout(() => { const go = PRESS.go; PRESS.on = false; PRESS.p = PRESS.go = null; go?.(); }, ms);
}
function pressBegin(by) {
  PRESS.on = true; PRESS.of.set(by, { id: pressOpen() }); PRESS.p ||= new Promise((ok) => { PRESS.go = ok; PRESS.at = Date.now(); });
  pressOver(2000);
}
const pressKey = (e) => e.isTrusted && e.key === " " && !!e.target.closest?.("button, summary, [role=button], input[type=checkbox], input[type=radio]");
window.addEventListener("pointerdown", (e) => { if (e.isTrusted && !(e.button > 0)) { PRESS.hand = e.pointerId; if (e.isPrimary) pressBegin(e.pointerId); else PRESS.of.set(e.pointerId, { id: pressOpen() }); } }, true);
window.addEventListener("keydown", (e) => {
  if (!e.repeat && pressKey(e)) pressBegin(" ");
  else if (e.isTrusted && e.key === "Enter") { PRESS.key = "Enter"; if (!e.repeat || !PRESS.of.has("Enter")) PRESS.of.set("Enter", { id: pressOpen() }); }
}, true);
// (the click follows its release at once, on a touch screen a moment later, up to 350 ms on a page made larger with two
// fingers; the page's own answer to it comes first)
window.addEventListener("pointerup", (e) => { PRESS.hand = e.pointerId; pressGone(e.pointerId); if (PRESS.on) pressOver(Date.now() - PRESS.at > 5000 ? 0 : 500); }, true);
window.addEventListener("keyup", (e) => { if (e.key === " ") { PRESS.key = " "; pressGone(" "); } else if (e.key === "Enter") PRESS.of.delete("Enter"); if (PRESS.on && e.key === " ") pressOver(350); }, true);
window.addEventListener("click", (e) => {
  if (!e.isTrusted) return;
  const kind = e.detail > 0 ? "hand" : "key", by = PRESS[kind], now = pressOpen(), of = PRESS.of.get(by)?.id ?? now;
  PRESS.hand = PRESS.key = null;   // (a press on keeps its project until its release, which names it again: a click in between may be another's)
  if (!(e.detail > 1)) PRESS.first = of;
  if (PRESS.on) { PRESS.on = false; pressOver(0); }
  if ((of !== now || (e.detail > 1 && PRESS.first !== now)) && !e.target.closest?.(PRESS_FREE)) { e.preventDefault(); e.stopImmediatePropagation(); }
}, true);
for (const n of ["pointercancel", "dragstart", "blur"]) window.addEventListener(n, (e) => {
  // (no click follows: the finger's, or of a drag the mouse's; a key that is held stays)
  if (n !== "blur") for (const by of [...PRESS.of.keys()]) if (n === "dragstart" ? typeof by === "number" : by === e.pointerId) PRESS.of.delete(by);
  if (PRESS.on && (n !== "blur" || e.target === window)) pressOver(0);
}, true);

/** `html` into `box`, which the clock draws again and again: what is there already stays the same node, and only its words
 * and attributes change. So the keyboard's place stays, and a bar's light goes on. Another project's row or button (its
 * data-…) is a new node; the keyboard then follows the project it was on. */
function drawKeep(box, html) {
  const next = document.createElement("template"); next.innerHTML = html;
  const who = (e) => Object.keys(e.dataset).filter((k) => k !== "css").map((k) => k + "=" + e.dataset[k]).join("&");
  const css = (e) => e.hasAttribute("data-css") || e.hasAttribute("style");
  const same = (a, b) => a.nodeType === b.nodeType && (a.nodeType !== 1 || (a.tagName === b.tagName && who(a) === who(b)
    && css(a) === css(b) && (!css(b) || a.getAttribute("class") === b.getAttribute("class"))));
  const put = (at, to) => {
    const old = [...at.childNodes], now = [...to.childNodes];
    now.forEach((n, i) => {
      const o = old[i];
      if (!o) { at.append(n); return; }
      if (!same(o, n)) { o.replaceWith(n); return; }
      if (n.nodeType !== 1) { if (o.nodeValue !== n.nodeValue) o.nodeValue = n.nodeValue; return; }
      for (const a of [...o.attributes]) if (a.name !== "style" && !n.hasAttribute(a.name)) o.removeAttribute(a.name);
      for (const a of n.attributes) if (a.name !== "data-css" && o.getAttribute(a.name) !== a.value) o.setAttribute(a.name, a.value);
      if (n.dataset.css) {   // (its length, not its movement: that one is on its way)
        const s = document.createElement("i").style; s.cssText = n.dataset.css;
        for (const k of [...s]) if (!k.startsWith("animation")) o.style.setProperty(k, s.getPropertyValue(k));
      }
      put(o, n);
    });
    old.slice(now.length).forEach((o) => o.remove());
  };
  const its = (e) => (e && e !== box && box.contains(e) ? who(e) : ""), now = (id) => [...box.querySelectorAll("*")].find((e) => who(e) === id);
  const f = document.activeElement, id = its(f);
  // (a box is open over it: closed, it gives the keyboard back to the button or row it was on)
  const back = [OV, ...OV.below].map((o) => [o, its(o.opener)]).filter((x) => x[1]);
  put(box, next.content); cssApply(box);
  if (id && !box.contains(f)) now(id)?.focus({ preventScroll: true });
  for (const [o, was] of back) if (!box.contains(o.opener)) o.opener = now(was) || o.opener;
}

// a button's word: into its <span> when it also holds an icon, else the whole button
// (the same word again is not written: Safari drops the press on a button whose text is put in anew before the release)
function btnText(el, s) { const e = el && (el.querySelector("span") || el); if (e && e.textContent !== String(s)) e.textContent = s; }
// an icon of the page's sprite (index.html <!-- icons -->), hidden from screen readers: the button's word or aria-label names it
const icoSvg = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
// ---------------------------------------------------------------- stars: starred projects are also listed in a ★ Starred group
// on top (newest star first, drag to reorder, click the heading to fold); every project keeps its place under All.
let FAV = { projects: {} }, favLoaded = null;
function favLoad(force = false) {
  if (!favLoaded || force) favLoaded = api("/api/favorites").then((d) => { FAV = { projects: {}, ...d }; }).catch(() => {});
  return favLoaded;
}
const favOn = (kind, id) => FAV[kind]?.[String(id)] !== undefined;
function favStarred(list, kind, idOf) {
  const f = FAV[kind] || {}, t = (x) => f[String(idOf(x))];
  return list.filter((x) => t(x) !== undefined).sort((a, b) => t(b) - t(a));
}
function favSort(list, kind, idOf) {
  const f = FAV[kind] || {}, star = favStarred(list, kind, idOf);
  return star.length ? [...star, ...list.filter((x) => f[String(idOf(x))] === undefined)] : list;
}
const FAV_FOLD_KEY = "transapp_fav_fold_v1";
function favFolded(kind) { try { return !!JSON.parse(localStorage.getItem(FAV_FOLD_KEY) || "{}")[kind]; } catch (e) { return false; } }
function favGrouped(list, kind, idOf, render, allLabel, tag = "div") {   // -> html: ★ Starred heading + group, All heading, every item
  const star = favStarred(list, kind, idOf);
  if (!star.length) return list.map((x) => render(x, false)).join("");
  const fold = favFolded(kind);
  return `<${tag} class="fav-sec" data-fav-sec="${kind}" role="button" tabindex="0" aria-expanded="${!fold}" title="${esc(t(fold ? "fav.showTitle" : "fav.foldTitle"))}">` +
    `${icoSvg(fold ? "chev-right" : "chev-down")} ${esc(t("fav.starred"))} <span>${star.length}</span>${star.length > 1 && !fold ? `<em>${esc(t("fav.drag"))}</em>` : ""}</${tag}>` +
    (fold ? "" : star.map((x) => render(x, true)).join("")) +
    `<${tag} class="fav-sec all">${allLabel} <span>${list.length}</span></${tag}>` + list.map((x) => render(x, false)).join("");
}
const LIST_RERENDER = { projects: () => window.mgRenderJobs?.() };
let favDrag = null;
const favKindOf = (el) => (el.closest("#mg-jobs") ? "projects" : null);
const favMarks = () => $$(".fav-drop-before, .fav-drop-after").forEach((x) => x.classList.remove("fav-drop-before", "fav-drop-after"));
document.addEventListener("dragstart", (e) => {
  const el = e.target.closest?.(".in-star"); if (!el) return;
  const kind = favKindOf(el); if (!kind) return;
  e.stopPropagation();
  favDrag = { kind, id: el.dataset.id, target: null };
  e.dataTransfer.setData("application/x-transapp-fav", favDrag.id); e.dataTransfer.effectAllowed = "move";
  setTimeout(() => el.classList.add("fav-dragging"), 0);
}, true);
document.addEventListener("dragover", (e) => {
  if (!favDrag) return;
  const el = e.target.closest?.(".in-star");
  favMarks(); favDrag.target = null;
  if (!el || favKindOf(el) !== favDrag.kind || el.dataset.id === favDrag.id) return;
  e.preventDefault(); e.dataTransfer.dropEffect = "move";
  const r = el.getBoundingClientRect(), after = ORD_HOOKS[favDrag.kind]?.horizontal ? e.clientX > r.left + r.width / 2 : e.clientY > r.top + r.height / 2;
  el.classList.add(after ? "fav-drop-after" : "fav-drop-before");
  favDrag.target = { id: el.dataset.id, after };
});
document.addEventListener("drop", async (e) => {
  if (!favDrag?.target) return;
  e.preventDefault(); e.stopPropagation();
  const { kind, id, target } = favDrag; favDrag = null; favMarks();
  const f = FAV[kind] || {};
  const order = Object.keys(f).sort((a, b) => f[b] - f[a]).filter((x) => x !== String(id));
  let i = order.indexOf(String(target.id)); if (i < 0) return;
  if (target.after) i++;
  order.splice(i, 0, String(id));
  try { FAV = { projects: {}, ...(await postJSON("/api/favorites/order", { kind, ids: order })) }; }
  catch (err) { toast(tLater(t, "toast.orderFail", { msg: err.message }), true); }
  LIST_RERENDER[kind]?.();
}, true);
document.addEventListener("dragend", () => { if (!favDrag) return; favDrag = null; favMarks(); $$(".fav-dragging").forEach((x) => x.classList.remove("fav-dragging")); });
document.addEventListener("click", (e) => {   // fold / unfold the ★ Starred group
  const h = e.target.closest?.("[data-fav-sec]"); if (!h) return;
  e.preventDefault(); e.stopPropagation();
  let st = {}; try { st = JSON.parse(localStorage.getItem(FAV_FOLD_KEY) || "{}"); } catch (err) { st = {}; }
  st[h.dataset.favSec] = !st[h.dataset.favSec];
  try { localStorage.setItem(FAV_FOLD_KEY, JSON.stringify(st)); } catch (err) { /* ignore */ }
  LIST_RERENDER[h.dataset.favSec]?.();
}, true);
document.addEventListener("keydown", (e) => {   // the ★ Starred heading by keyboard: Enter / Space folds it like a click
  if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches?.("[data-fav-sec]")) return;
  e.preventDefault(); e.target.click();
  $(`[data-fav-sec="${e.target.dataset.favSec}"]`)?.focus();
});
function favBtn(kind, id, cls = "") {
  const on = favOn(kind, id);
  return `<button class="fav ${cls}${on ? " on" : ""}" data-fav-kind="${kind}" data-fav-id="${esc(String(id))}" aria-pressed="${on}" title="${esc(t(on ? "fav.onTitle" : "fav.offTitle"))}" aria-label="${esc(t(on ? "fav.onTitle" : "fav.offTitle"))}">${icoSvg(on ? "star-fill" : "star")}</button>`;
}
async function favToggle(kind, id) {
  try { FAV = { projects: {}, ...(await postJSON("/api/favorites", { kind, id: String(id), on: !favOn(kind, id) })) }; }
  catch (e) { toast(tLater(t, "toast.starFail", { msg: e.message }), true); return; }
  LIST_RERENDER[kind]?.();
}
document.addEventListener("click", (e) => {   // before the row's own click, so a star click does not open the project
  const b = e.target.closest?.("[data-fav-id]"); if (!b) return;
  e.preventDefault(); e.stopPropagation(); favToggle(b.dataset.favKind, b.dataset.favId);
}, true);

// ---------------------------------------------------------------- ✋ own order: drag any project under "All projects" to a new place
// A list joins with ORD_HOOKS[kind] = { ids() (every id, top first), rerender(), horizontal } and items carrying
// data-ord="<kind>" data-ord-id="<id>" draggable="true". New projects (not in the saved order) come first.
const ORD_HOOKS = {};
let ORD = { projects: [] }, ordLoaded = null, ordDrag = null;
function ordLoad(force = false) {
  if (!ordLoaded || force) ordLoaded = api("/api/orders").then((d) => { ORD = { projects: [], ...d }; }).catch(() => {});
  return ordLoaded;
}
function ordSort(list, kind, idOf) {
  const o = ORD[kind] || []; if (!o.length) return list;
  const pos = new Map(o.map((id, i) => [String(id), i])), p = (x) => pos.get(String(idOf(x)));
  return [...list.filter((x) => p(x) === undefined), ...list.filter((x) => p(x) !== undefined).sort((a, b) => p(a) - p(b))];
}
async function ordSave(kind, ids) {
  ORD = { ...ORD, [kind]: ids.map(String) };
  try { ORD = { projects: [], ...(await postJSON("/api/orders", { kind, ids: ORD[kind] })) }; return true; }
  catch (e) { toast(tLater(t, "toast.orderSaveFail", { msg: e.message }), true); return false; }
}
document.addEventListener("dragstart", (e) => {
  const el = e.target.closest?.("[data-ord]"); if (!el || el.closest(".in-star") || !ORD_HOOKS[el.dataset.ord]) return;
  e.stopPropagation();
  ordDrag = { kind: el.dataset.ord, id: el.dataset.ordId, target: null };
  e.dataTransfer.setData("application/x-transapp-order", ordDrag.id); e.dataTransfer.effectAllowed = "move";
  setTimeout(() => el.classList.add("fav-dragging"), 0);
}, true);
document.addEventListener("dragover", (e) => {
  if (!ordDrag) return;
  const el = e.target.closest?.("[data-ord]");
  favMarks(); ordDrag.target = null;
  if (!el || el.dataset.ord !== ordDrag.kind || el.dataset.ordId === ordDrag.id) return;
  e.preventDefault(); e.dataTransfer.dropEffect = "move";
  const r = el.getBoundingClientRect();
  const after = ORD_HOOKS[ordDrag.kind].horizontal ? e.clientX > r.left + r.width / 2 : e.clientY > r.top + r.height / 2;
  el.classList.add(after ? "fav-drop-after" : "fav-drop-before");
  ordDrag.target = { id: el.dataset.ordId, after };
});
document.addEventListener("drop", async (e) => {
  if (!ordDrag?.target) return;
  e.preventDefault(); e.stopPropagation();
  const { kind, id, target } = ordDrag; ordDrag = null; favMarks();
  const h = ORD_HOOKS[kind], ids = h.ids().map(String).filter((x) => x !== String(id));
  let i = ids.indexOf(String(target.id)); if (i < 0) return;
  if (target.after) i++;
  ids.splice(i, 0, String(id));
  await ordSave(kind, ids);
  h.rerender();
}, true);
document.addEventListener("dragend", () => { if (!ordDrag) return; ordDrag = null; favMarks(); $$(".fav-dragging").forEach((x) => x.classList.remove("fav-dragging")); });
// the same moves without dragging (WCAG 2.5.7): Alt + ← / ↑ one place earlier, Alt + → / ↓ one place later, on a focused cover of
// the ★ group (its own order) or of the whole list; the focus stays on the moved cover and the new place is said politely
async function ordStep(el, d) {
  const star = el.closest(".in-star");
  if (star) {
    const kind = favKindOf(star); if (!kind) return null;
    const f = FAV[kind] || {}, order = Object.keys(f).sort((a, b) => f[b] - f[a]), id = String(star.dataset.id);
    const i = order.indexOf(id), j = i + d;
    if (i < 0 || j < 0 || j >= order.length) return null;
    order.splice(i, 1); order.splice(j, 0, id);
    try { FAV = { projects: {}, ...(await postJSON("/api/favorites/order", { kind, ids: order })) }; }
    catch (err) { toast(tLater(t, "toast.orderFail", { msg: err.message }), true); return null; }
    LIST_RERENDER[kind]?.();
    return { kind, id, star: true, i: j, n: order.length };
  }
  const it = el.closest("[data-ord]"); if (!it || !ORD_HOOKS[it.dataset.ord]) return null;
  const kind = it.dataset.ord, h = ORD_HOOKS[kind], ids = h.ids().map(String), id = String(it.dataset.ordId);
  const i = ids.indexOf(id), j = i + d;
  if (i < 0 || j < 0 || j >= ids.length) return null;
  ids.splice(i, 1); ids.splice(j, 0, id);
  if (!(await ordSave(kind, ids))) return null;
  h.rerender();
  return { kind, id, star: false, i: j, n: ids.length };
}
document.addEventListener("keydown", async (e) => {
  if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
  const el = e.target.closest?.(".in-star, [data-ord]"); if (!el || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName || "")) return;
  e.preventDefault(); e.stopPropagation();   // (also keeps Alt + ← from going back in the browser's history)
  const r = await ordStep(el, e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1); if (!r) return;
  const h = ORD_HOOKS[r.kind];
  h?.focus?.(r.id, r.star);
  toast(tLater(t, "list.moved", { name: h?.name ? h.name(r.id) : r.id, i: r.i + 1, n: r.n }));
}, true);

// ---------------------------------------------------------------- live events (Server-Sent Events) + the translator model's state
function llmRender() {
  const el = $("#llm-chip"); if (!el) return;
  const s = APP.llm || {};
  el.textContent = t(s.loading ? "llm.loading" : s.loaded ? (s.busy ? "llm.working" : "llm.loaded") : "llm.resting");
  el.className = "chip" + (s.loaded || s.loading ? " ok" : "");
  // 🧹 only for a translator this server starts itself: an external one (reached by URL) has nothing here to stop
  $("#llm-stop").hidden = s.mode === "external" || s.mode === "cloud" || !s.loaded || !!s.busy;
  // the same state in Settings > Translation (a local server only: the cloud has no model of its own here)
  const sec = $("#set-sec-tr"); if (!sec) return;
  sec.hidden = !APP.llm || s.mode === "cloud";
  $("#set-llm").textContent = el.textContent; $("#set-llm-stop").hidden = $("#llm-stop").hidden;
}
function eventsStart() {
  ACCESS.ev?.close();
  // read through fetch() with the Authorization header (web/access.js), connected again after a break; after a break the
  // lists are fetched again so nothing is missed
  ACCESS.ev = accessEvents({ project: (d) => window.mgOnEvent?.("project", d), llm: (d) => { APP.llm = d; llmRender(); },
    marks: (d) => window.mkOnEvent?.(d), agent: (d) => window.AgentPresence?.seen("*", d?.last_seen) },   // ☑ marked lines, the agent's dot
    () => { if (eventsStart.broken) { eventsStart.broken = false; window.mgNowSyncSoon?.(0); } }, () => { eventsStart.broken = true; });
}

// ---------------------------------------------------------------- ⚙ settings: defaults per language (CONTRACT §6)
async function settingsLoad() {
  try { APP.settings = await api("/api/settings"); } catch (e) { APP.settings = { targets: {}, sources: {}, form: {} }; }
  return APP.settings;
}
const setTarget = (dst) => ({ ...(APP.settings?.targets?.[dst] || {}) });
const setSource = (src) => ({ ...(APP.settings?.sources?.[src] || {}) });
// the letter sizes of a target: the steps, the language's own usual size (de 0.85, fr 0.88 …) and the value in use, sorted
// once each, so the list always holds what is saved and a Save never changes a size nobody touched
const SET_SIZES = [0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.3];
const setSizes = (tg, cur) => [...new Set([...SET_SIZES, tg.size_factor ?? 1, cur].filter((v) => Number.isFinite(v)))].sort((a, b) => a - b);
// the language that keeps ALL CAPS and the honorifics choice (English always; the others whose target says so)
const setHon = (c, tg) => c === "en" || tg.honorifics === true;
// a target's usual choices / a source's, as the server gives them (what "Back to the usual" restores, what "changed" means)
function setUsualT(c) {
  const tg = targetOf(c), u = { font: tg.default_font, size: tg.size_factor ?? 1 };
  if (tg.directions.length > 1) u.direction = "auto";
  if (setHon(c, tg)) { u.caps = !!tg.caps; u.honorifics = "drop"; }
  return u;
}
const setUsualS = (c) => ({ rtl: !!sourceOf(c).page_rtl });
// the open screen's choices for every language (not saved yet): the pair shows two halves of it, Save writes all of it
const SET = { t: {}, s: {}, from: "", into: "" };
function setDraft() {
  const L = APP.info?.langs || {};
  SET.t = {}; SET.s = {};
  langCodes(L).filter((c) => L[c].target).forEach((c) => {
    const tg = targetOf(c), ts = setTarget(c), u = setUsualT(c), d = SET.t[c] = {};
    d.font = tg.fonts[ts.font] !== undefined ? ts.font : u.font;
    d.size = Number.isFinite(+ts.size) && ts.size !== null && ts.size !== "" ? +ts.size : u.size;
    if ("direction" in u) d.direction = tg.directions.includes(ts.direction) ? ts.direction : u.direction;
    if ("caps" in u) { d.caps = typeof ts.caps === "boolean" ? ts.caps : u.caps; d.honorifics = ts.honorifics === "keep" ? "keep" : "drop"; }
  });
  langCodes(L).filter((c) => L[c].source).forEach((c) => { const r = setSource(c).rtl; SET.s[c] = { rtl: typeof r === "boolean" ? r : setUsualS(c).rtl }; });
  // the pair starts at the new-project form's languages (else Japanese → the page's language, else the first ones)
  const srcs = Object.keys(SET.s), dsts = Object.keys(SET.t), ui = typeof uiLang === "function" ? uiLang() : "en";
  const pick = (list, ...want) => want.find((c) => c && list.includes(c)) || list[0] || "";
  SET.from = pick(srcs, $("#mg-src")?.value, "ja");
  SET.into = pick(dsts, $("#mg-dst")?.value, ui, "en");
}
const setSame = (a, b) => Object.keys(b).every((k) => String(a?.[k]) === String(b[k]));
const setChgT = (c) => !!SET.t[c] && !setSame(SET.t[c], setUsualT(c));
const setChgS = (c) => !!SET.s[c] && !setSame(SET.s[c], setUsualS(c));
// keep = true: draw the screen again from the open choices (a language switch); else start from the saved settings
function settingsRender(keep = false) {
  if (!keep || !SET.from && !SET.into) setDraft();
  settingsPair();
  if (!keep) {
    $("#set-finder").checked = APP.settings?.form?.finder !== false;   // 🔍 the text finder's default for new projects
    $("#set-atx").value = APP.settings?.form?.art_text === "narration" ? "narration" : "all";   // 🖼 text on the artwork
  }
  setAtxHint();
  const who = keep ? $("#set-who")?.value : null;
  window.whoSetRender?.();   // 🤖 / ✍ who translates new projects (web/who.js; a language switch keeps the open choice)
  if (who && $("#set-who")) $("#set-who").value = who;
  setWhoHint();
}
// the From → Into pair, its two halves and the changed line, from the open choices (SET)
function settingsPair() {
  const L = APP.info?.langs || {};
  const opt = (v, label, cur) => `<option value="${esc(v)}"${String(cur) === String(v) ? " selected" : ""}>${esc(label)}</option>`;
  const name = (c) => langName(c), both = (c) => (langNative(c) !== name(c) ? `${langNative(c)} · ${name(c)}` : name(c));
  const chgTag = `<span class="set-tag">${esc(t("set.changed"))}</span>`;
  // the pair: each language named in its own words and the page's; the ones changed from the usual say so
  $("#set-from").innerHTML = Object.keys(SET.s).map((c) => opt(c, both(c) + (setChgS(c) ? ` — ${t("set.changed")}` : ""), SET.from)).join("");
  $("#set-into").innerHTML = Object.keys(SET.t).map((c) => opt(c, both(c) + (setChgT(c) ? ` — ${t("set.changed")}` : ""), SET.into)).join("");
  // the From half: the reading direction of the pages of that language
  const f = SET.from, i = SET.into;
  $("#set-read").innerHTML = f ? `<fieldset class="set-half set-src" data-lang="${esc(f)}"><legend>${esc(t("set.from", { lang: name(f) }))}${setChgS(f) ? chgTag : ""}</legend>
      <label class="set-fld"><span>${esc(t("set.readDir"))}</span><select data-src="rtl">${opt("true", t("dir.rtl"), String(SET.s[f].rtl))}${opt("false", t("dir.ltr"), String(SET.s[f].rtl))}</select></label>
      <div class="hint">${esc(t(L[f].source.strip_ratio ? "set.strip" : "set.vert"))}</div>
      ${setChgS(f) ? `<div><button type="button" class="ghost sm" data-set-usual="src"><span aria-hidden="true">↺</span> ${esc(t("set.usualBack"))}</button></div>` : ""}</fieldset>` : "";
  // the Into half: the lettering of that language
  let into = "";
  if (i) {
    const tg = targetOf(i), d = SET.t[i];
    into = `<fieldset class="set-half set-lang" data-lang="${esc(i)}"><legend>${esc(t("set.into", { lang: name(i) }))}${setChgT(i) ? chgTag : ""}</legend>
      <label class="set-fld"><span>${esc(t("set.font"))}</span><select data-set="font">${Object.keys(tg.fonts).map((k) => opt(k, fontText(i, k), d.font)).join("")}</select></label>
      <label class="set-fld"><span>${esc(t("set.size"))}</span><select data-set="size">${setSizes(tg, d.size).map((v) => opt(v, v === (tg.size_factor ?? 1) ? t("set.sizeUsual", { pct: Math.round(v * 100) }) : `${Math.round(v * 100)} %`, d.size)).join("")}</select></label>
      ${tg.directions.length > 1 ? `<label class="set-fld"><span>${esc(t("set.direction"))}</span><select data-set="direction">${tg.directions.map((x) => opt(x, dirLabel(tg, x, true), d.direction)).join("")}</select></label>` : `<div class="hint">${esc(t("set.horiz"))}</div>`}
      ${"caps" in d ? `<label class="inline"><input type="checkbox" data-set="caps"${d.caps ? " checked" : ""}> ${esc(t("form.caps"))}</label>
      <label class="set-fld"><span>${esc(t("set.honorifics"))}</span><select data-set="honorifics">${opt("drop", t("hon.drop"), d.honorifics)}${opt("keep", t("hon.keep"), d.honorifics)}</select></label>` : ""}
      ${setChgT(i) ? `<div><button type="button" class="ghost sm" data-set-usual="tgt"><span aria-hidden="true">↺</span> ${esc(t("set.usualBack"))}</button></div>` : ""}</fieldset>`;
  }
  $("#set-body").innerHTML = into;
  // one line names every half changed from the usual; a click shows that half
  const chg = [...Object.keys(SET.s).filter(setChgS).map((c) => ["src", c]), ...Object.keys(SET.t).filter(setChgT).map((c) => ["tgt", c])];
  const line = $("#set-chg");
  line.hidden = !chg.length;
  line.innerHTML = chg.length ? `${esc(t("set.changedList"))} ${chg.map(([h, c]) => `<button type="button" class="link" data-set-go="${h}" data-lang="${esc(c)}">${esc(t(h === "src" ? "set.from" : "set.into", { lang: name(c) }))}</button>`).join(", ")}` : "";
}
// the explanation under "Text on the artwork" and under "Who translates new projects" follows the choice
const setAtxHint = () => { $("#set-atx-hint").textContent = t($("#set-atx").value === "narration" ? "form.artTextNarrationHint" : "form.artTextAllHint"); };
function setWhoHint() {
  const sel = $("#set-who"), row = $("#who-set-row");
  $("#set-who-wrap").hidden = !row || row.hidden;
  $("#set-who-hint").textContent = sel && tHas("who.hint." + sel.value) ? t("who.hint." + sel.value) : "";
}
// a choice in a half goes into the open choices; the screen is drawn again (marks, the changed line) with the focus kept
function settingsEdit(el) {
  const half = el.closest(".set-half"); if (!half) return;
  const c = half.dataset.lang;
  if (el.dataset.src) SET.s[c].rtl = el.value === "true";
  else { const k = el.dataset.set; SET.t[c][k] = el.type === "checkbox" ? el.checked : k === "size" ? +el.value : el.value; }
  const sel = el.dataset.src ? `[data-src="${el.dataset.src}"]` : `[data-set="${el.dataset.set}"]`, side = el.dataset.src ? "#set-read" : "#set-body";
  settingsPair();
  $(`${side} ${sel}`)?.focus();
}
function settingsClick(e) {
  const usual = e.target.closest("[data-set-usual]"), go = e.target.closest("[data-set-go]");
  if (usual) {
    const src = usual.dataset.setUsual === "src";
    if (src) SET.s[SET.from] = setUsualS(SET.from); else SET.t[SET.into] = setUsualT(SET.into);
    settingsPair();
    $(src ? "#set-from" : "#set-into").focus();   // (the button is gone: the half's language is where it was used)
  } else if (go) {
    if (go.dataset.setGo === "src") SET.from = go.dataset.lang; else SET.into = go.dataset.lang;
    settingsPair();
    $(go.dataset.setGo === "src" ? "#set-from" : "#set-into").focus();
  }
}
async function settingsSave() {
  const out = { targets: {}, sources: {}, form: { finder: $("#set-finder").checked, art_text: $("#set-atx").value === "narration" ? "narration" : "all" } };
  const who = window.whoSetValue?.(); if (who) out.form.who = who;   // 🤖 / ✍ (web/who.js; left out where it is not shown)
  // every language's choices, the shown pair and the rest alike (SET: the saved ones, else the usual, unless changed here).
  // A reading direction only for a language with a source profile in /api/info: a `sources` entry for any other is
  // refused by the server and the Worker.
  Object.keys(SET.t).forEach((c) => { out.targets[c] = { ...SET.t[c] }; });
  Object.keys(SET.s).forEach((c) => { out.sources[c] = { ...SET.s[c] }; });
  // the languages whose defaults changed: their remembered form choices in this browser give way to the new defaults
  const same = (a, b) => Object.keys(b).every((k) => String(a?.[k]) === String(b[k]));
  const tChanged = Object.keys(out.targets).filter((c) => !same(setTarget(c), out.targets[c]));
  const sChanged = Object.keys(out.sources).filter((c) => !same(setSource(c), out.sources[c]));
  try {
    APP.settings = await putJSON("/api/settings", out);
    toast(tLater(t, "toast.setSaved")); ovClose("settings");
    window.mgFormForget?.(tChanged, sChanged); window.mgFormDefaults?.();
  }
  catch (e) { toast(tLater(t, "toast.saveFail", { msg: e.message }), true); }
}

// ---------------------------------------------------------------- 🌐 page language (i18n.js setUiLang calls this after the static
// texts): every built text is drawn again; open things stay open (⚙ Settings with its unsaved choices, the project, the reader)
// the Settings screen's page-language list shows the page's language; the agent and release rows only when their parts exist
const UI_LANG_NAMES = { "en": "English", "de": "Deutsch", "es": "Español", "fr": "Français", "id": "Bahasa Indonesia", "it": "Italiano", "ja": "日本語", "ko": "한국어", "pl": "Polski", "pt": "Português", "ru": "Русский", "uk": "Українська", "vi": "Tiếng Việt", "zh-hans": "简体中文", "zh-hant": "繁體中文" };   // each language in its own words
function settingsMarks() {
  const cur = typeof uiLang === "function" ? uiLang() : "en", saved = typeof uiLangSaved === "function" ? uiLangSaved() : cur;
  const on = saved || "auto";   // no saved choice: "Automatic" is the one pressed
  const pick = $("#set-ui-lang"); if (pick) pick.value = on;
  // what "Automatic" gives in this browser, named in that language
  const now = $("#set-ui-auto-now");
  if (now && typeof i18nBrowser === "function") {
    const c = i18nBrowser(), name = document.createElement("span");
    name.lang = c; name.textContent = UI_LANG_NAMES[c] || c;
    now.replaceChildren(t("setx.autoNow") + " ", name);
  }
  $("#set-sec-agent").hidden = !window.whoAgentLocal?.();   // (the bridge part of the agent connection, web/who.js)
}
// a section (the top bar's agent button opens Agent connection): scrolled to the top of the box (at once when the system asks for less motion), its heading focused
function settingsJump(id) {
  const sec = document.getElementById(id); if (!sec) return;
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  sec.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  const h = sec.querySelector("h3"); if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
}
function settingsOpen() { settingsRender(); settingsMarks(); ovOpen("settings"); }
// ---------------------------------------------------------------- ◐ light / dark (web/theme_boot.js applies the choice before the
// first paint): the top bar's toggle shows the other look with one click (a choice kept in this browser), its tooltip says
// which; Settings > Interface offers Match the system / Light / Dark, the same choice; both follow the system's setting
// while nothing is chosen
const themeOn = () => typeof themeShown === "function";
function themeMarks() {
  if (!themeOn()) return;
  const dark = themeShown() === "dark", tip = t(dark ? "lay.toLight" : "lay.toDark");
  $$("#theme-btn, #theme-item").forEach((b) => { b.setAttribute("aria-pressed", dark ? "true" : "false"); b.title = tip; });
  $$("#set-theme [data-ui-theme]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.uiTheme === themeChoice() ? "true" : "false"));
  const now = $("#set-theme-now"); if (now) now.textContent = t(themeSystem() === "dark" ? "setx.themeNowDark" : "setx.themeNowLight");
}
function themeStart() {
  if (!themeOn()) { $$("#theme-btn, #theme-item").forEach((b) => { b.hidden = true; }); $("#set-theme")?.closest(".set-row")?.setAttribute("hidden", ""); return; }
  $$("#theme-btn, #theme-item").forEach((b) => { b.onclick = () => { themeSet(themeShown() === "dark" ? "light" : "dark"); themeMarks(); }; });
  $$("#set-theme [data-ui-theme]").forEach((b) => { b.onclick = () => { themeSet(b.dataset.uiTheme); themeMarks(); }; });
  themeWatch(themeMarks);
  themeMarks();
}
function uiRelang() {
  settingsMarks();
  themeMarks();
  llmRender();
  if (!$("#settings").hidden && APP.info) settingsRender(true);
  if (APP.noServer != null) $("#mg-noview").textContent = t("view.noServer", { msg: APP.noServer });
  window.mgRelang?.();
  window.barRelang?.();
  topFit();   // (another name in the language list)
  // the My AI Agent button's words (web/agent_status.js): a language from a pack arrives after <html lang> changed
  try { window.agentStatusPaint?.(); } catch (e) { /* agent_status.js not loaded */ }
}

// ---------------------------------------------------------------- the top bar: its real height, its ⋯ menu
// --top-h is the bar's real height (it grows when it wraps or the text is bigger), so the drawers, popovers, the lines
// anchors and the scroll padding sit under it; set through the CSSOM (no inline style)
function topHeight() {
  const bar = document.querySelector("body > header"); if (!bar) return;
  const set = () => document.documentElement.style.setProperty("--top-h", Math.ceil(bar.getBoundingClientRect().height) + "px");
  set();
  if (typeof ResizeObserver === "function") new ResizeObserver(set).observe(bar); else window.addEventListener("resize", set);
}
// An open menu and a press beside it: the press only closes the menu, nothing else hears it, up to its click. The press itself
// is heard, not the click: WebKit (iPhone) makes no click on a plain part of the page. Listened for from the start, before
// any other listener that stops a press. popShut({ open: is it open, inside: its selector, shut: closes it })
const POPS = { list: [], on: false, touched: false, heard: false, t: 0 };
const popShut = (p) => { POPS.list.push(p); };
/** After a menu opened or closed: a finger's events are listened to only meanwhile (a listener that may stop them costs scrolling). */
function popHear() {
  const on = POPS.on || POPS.list.some((p) => p.open()); if (on === POPS.heard) return;
  POPS.heard = on;
  ["touchstart", "touchmove", "touchend", "touchcancel"].forEach((k) => window[on ? "addEventListener" : "removeEventListener"](k, popPress, { capture: true, passive: false }));
}
const popEnd = () => { clearTimeout(POPS.t); POPS.on = false; popHear(); };
function popPress(e) {
  const press = e.type === "pointerdown" || e.type === "touchstart";
  if (POPS.on && press && (e.type === "pointerdown" ? e.isPrimary : POPS.touched && e.touches.length === 1)) popEnd();   // (the next press)
  if (!POPS.on) {
    const open = press ? POPS.list.filter((p) => p.open()) : [];
    if (!open.length || open.some((p) => e.target.closest?.(p.inside))) return;
    // (a mouse's or a pen's press closes the menu and goes on; so does a finger's in a window over the menu)
    const over = (e.type === "pointerdown" && e.pointerType !== "touch") || !!e.target.closest?.(".overlay");
    if (!over) { clearTimeout(POPS.t); POPS.on = true; POPS.touched = false; }
    open.forEach((p) => p.shut());
    if (over) return;
  }
  if (e.type === "touchstart") POPS.touched = true;
  if (e.cancelable) e.preventDefault();
  e.stopImmediatePropagation();
  if (/^(pointerup|pointercancel|touchend|touchcancel)$/.test(e.type)) { clearTimeout(POPS.t); POPS.t = setTimeout(popEnd, 400); }
}
["pointerdown", "pointermove", "pointerup", "pointercancel", "mousedown", "mousemove", "mouseup", "click", "auxclick", "contextmenu"].forEach((k) => window.addEventListener(k, popPress, true));
// ⋯ opens the bar's other tools (on a desk the list under it; on narrow screens every tool of the bar); Esc, a click
// elsewhere or a chosen tool closes it; the keyboard lands on its first tool and comes back to ⋯ on Esc
function topMenu(open, focusBack = false) {
  const m = $("#top-menu"), b = $("#top-more"); if (!m || !b) return;
  m.classList.toggle("open", open); b.setAttribute("aria-expanded", open ? "true" : "false");
  popHear();
  if (open) {
    const list = getComputedStyle(m).display === "contents" ? $("#top-more-items") : m;
    const first = [...list.querySelectorAll("button")].find((x) => x.getClientRects().length && !x.disabled);
    (first || $("#top-more-items")).focus({ preventScroll: true });
  } else if (focusBack) b.focus();
}
function topMenuStart() {
  const m = $("#top-menu"), b = $("#top-more"); if (!m || !b) return;
  b.onclick = () => topMenu(!m.classList.contains("open"));
  m.addEventListener("click", (e) => { if (e.target.closest("button")) topMenu(false); });
  popShut({ open: () => m.classList.contains("open"), inside: "#top-menu, #top-more", shut: () => topMenu(false, true) });
  document.addEventListener("click", (e) => { if (m.classList.contains("open") && !e.target.closest("#top-menu, #top-more")) topMenu(false); });   // (a click without a press: a script, a screen reader)
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && m.classList.contains("open")) { topMenu(false, true); } });
  // Tab out of the menu (or of ⋯) closes it, so the next focused control is not under it (only when the focus lands
  // outside: a click on a tool may leave no focused element)
  const out = (e) => { if (m.classList.contains("open") && e.relatedTarget && !e.relatedTarget.closest?.("#top-menu, #top-more")) topMenu(false); };
  m.addEventListener("focusout", out); b.addEventListener("focusout", out);
}
// the bar keeps one row: while its parts reach past its right edge, wider than 760 px the word of Settings goes
// first, then the tabs' words, then the tools go behind ⋯; last, at any width, smaller gaps and no globe (style.css "fit-");
// signed in on a phone, after those, the globe without the language's name (account.css fit-globe: the logo's name stays);
// measured again whenever the bar or one of its parts changes size (the window, the page's language, a tool
// shown or hidden), once per frame
// fit-out, fit-si: smaller gaps, then the last step, signed out (style.css) and signed in (account.css; signed out, fit-si: the long "Log in / Sign up" words on a 320 px phone)
const TOP_FIT = ["fit-tools", "fit-tabs", "fit-fold", "fit-tight", "fit-out", "fit-globe", "fit-si"];
// a browser without CSS field-sizing makes the language list as wide as the longest of the fifteen names, too wide for a
// phone's bar beside a long "Log in / Sign up": there it gets the width of the name it shows (style.css #ui-lang)
const LANG_FIT = !window.CSS?.supports?.("field-sizing", "content");
function langFit() {
  const s = LANG_FIT && $("#ui-lang"), o = s && s.selectedOptions[0]; if (!o) return;
  const g = (langFit.g ||= document.createElement("canvas").getContext("2d")); if (!g) return;
  const c = getComputedStyle(s), px = (k) => parseFloat(c[k]) || 0, name = o.textContent;
  g.font = `${c.fontWeight} ${c.fontSize} ${c.fontFamily}`;
  const w = g.measureText(name).width + [...name].length * px("letterSpacing") + px("paddingLeft") + px("paddingRight") + px("borderLeftWidth") + px("borderRightWidth");
  s.style.width = Math.ceil(w) + 10 + "px";   // (10: the room such a browser keeps between a list's edge and its words)
}
function topFits(bar) {
  const edge = bar.getBoundingClientRect().right - (parseFloat(getComputedStyle(bar).paddingRight) || 0);
  return [...bar.children].every((e) => !e.getClientRects().length || getComputedStyle(e).position === "fixed"
    || e.getBoundingClientRect().right <= edge + 0.5);
}
function topFit() {
  const bar = document.querySelector("body > header"); if (!bar) return;
  const before = TOP_FIT.filter((c) => bar.classList.contains(c)).join(" ");
  bar.classList.remove(...TOP_FIT);
  const steps = matchMedia("(max-width: 760px)").matches ? ["fit-tight", "fit-out", "fit-globe", "fit-si"] : TOP_FIT;   // narrow: the tools are behind ⋯ already
  langFit();
  for (const c of steps) { if (topFits(bar)) break; bar.classList.add(c); langFit(); }
  const after = TOP_FIT.filter((c) => bar.classList.contains(c)).join(" ");
  if (after !== before && $("#top-menu")?.classList.contains("open")) topMenu(false);   // the list's place changed under it
}
function topFitStart() {
  const bar = document.querySelector("body > header"); if (!bar) return;
  topFit();
  // the page's own fonts (web/uifonts.css, font-display: swap) arrive after the first measure and change the words' widths
  document.fonts?.addEventListener?.("loadingdone", () => topFit());
  if (typeof ResizeObserver !== "function") { window.addEventListener("resize", topFit); return; }
  let queued = false;
  const ro = new ResizeObserver(() => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; topFit(); }); });
  [bar, ...bar.querySelectorAll(":scope > .brand, :scope > .topnav, :scope > .actions")].forEach((el) => ro.observe(el));
}

// the Library tab while the line card is open (the library is folded then; on a phone the card is a sheet over the lower
// half of the library): the card closes, the library comes back, is scrolled to and takes the focus (its heading), so the
// next Tab goes on in the library as when nothing was folded
function libTabStart() {
  $$('header a[href="#mg-lib"]').forEach((a) => a.addEventListener("click", (e) => {
    const side = $(".mg-side"), card = $("#rd-card");
    if (!side || !card || card.hidden) return;
    const sheet = matchMedia("(max-width: 520px)").matches;
    if (side.getClientRects().length && !sheet) return;
    e.preventDefault();
    rdCardClose(false);
    const h = $("#mg-lib"); if (!h) return;
    h.scrollIntoView({ block: "start" });
    h.focus({ preventScroll: true });
  }));
}

// ---------------------------------------------------------------- start
async function appStart() {
  topHeight(); topMenuStart(); topFitStart(); libTabStart(); themeStart();
  $("#btn-settings").onclick = settingsOpen;
  $("#set-ui-lang").onchange = (e) => {
    const v = e.target.value;
    if (v === "auto") { if (typeof setUiLangAuto === "function") setUiLangAuto(); }
    else if (typeof setUiLang === "function") setUiLang(v);
    settingsMarks();
  };
  // the pair, its halves, Back to the usual, the changed line; the explanations that follow a choice
  $("#set-from").onchange = (e) => { SET.from = e.target.value; settingsPair(); };
  $("#set-into").onchange = (e) => { SET.into = e.target.value; settingsPair(); };
  $("#set-sec-defaults").addEventListener("change", (e) => { if (e.target.closest(".set-half")) settingsEdit(e.target); });
  $("#set-sec-defaults").addEventListener("click", settingsClick);
  $("#set-atx").addEventListener("change", setAtxHint);
  $("#set-sec-new").addEventListener("change", (e) => { if (e.target.id === "set-who") setWhoHint(); });
  $("#set-agent-open").onclick = () => { ovClose("settings", false); $("#agent-btn")?.click(); };
  $("#set-llm-stop").onclick =() => $("#llm-stop").click();
  settingsMarks();
  $("#set-close").onclick = () => ovClose("settings");
  $("#set-save").onclick = settingsSave;
  $("#settings").onclick = (e) => { if (e.target.id === "settings") ovClose("settings"); };
  $("#llm-stop").onclick = async () => { try { await postJSON("/api/llm/stop", {}); toast(tLater(t, "toast.llmStopped")); } catch (e) { toast(e.message, true); } };
  try { APP.info = await api("/api/info"); }
  catch (e) {
    infoNone(e);
    return;
  }
  fontFaces();
  window.barRender?.();
  await appRest();
}
function infoNone(e) { APP.noServer = e.message; $("#mg-noview").textContent = t("view.noServer", { msg: e.message }); }
async function appRest() {
  if (APP.started) return;
  APP.started = true;
  await settingsLoad();
  try { APP.llm = await api("/api/llm"); } catch (e) { APP.llm = null; }
  llmRender();
  eventsStart();
  // a page-wide drop adds the files to the new project
  document.addEventListener("dragover", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) e.preventDefault(); });
  document.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length && !e.defaultPrevented) { e.preventDefault(); window.mgAddFiles?.(e.dataTransfer.files); } });
  await window.mgShow();
}
document.addEventListener("DOMContentLoaded", appStart);

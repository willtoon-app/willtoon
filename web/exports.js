// SPDX-License-Identifier: AGPL-3.0-only
// 📤 Export: the project's pages as pictures (the .cbz's pages as a plain .zip, PNG or JPG), its script (five formats) and its way
// back in, the cleaned pages, and the layered Photoshop files (all pages or the open one, with or without editable text).
// The ⋯ menu's Export item (#ex-open, next to the .cbz)
// opens the #ex box; each button there asks GET /api/projects/<id>/download?what=… (docs/CONTRACT.md §5) and the
// browser saves what comes back. The words: web/exports_i18n.js (en / ja / ko) and the packs' EXPORTS_I18N.
//
// Shown only once a page of the project is lettered (as the .cbz). Each group shows only when the server
// lists its kind in GET /api/info `exports` (exKinds; a layered PSD the server does not build yet is no dead button), and
// the Export item only when one group does. With an access key the address is a
// one-time ticket (POST …/download-ticket, as web/access.js does for the .cbz): the key goes in a header, never in an
// address. Without a key the address carries link=1, so a busy server lets the export wait its turn rather than answer
// "busy" (a layered file of a long project can take minutes). The answer is read here, not by a link, so a refusal shows
// the page's own sentence for it (with the server's own words below), and a long build shows that it is working, can be
// stopped (the server stops the build once its client has gone) and can be left: the file is saved when it comes, and a
// toast says so if the box was closed meanwhile (an open box says it in its own status line).
"use strict";
const EX_FORMATS = ["csv", "tsv", "xlsx", "docx", "txt"];
const EX = { run: null, told: [] };   // run: the export under way, {ctrl, what} (one at a time); told: exTell's toasts
const exId = (j) => encodeURIComponent(j.id);
// the query of one export: what the server's download_kind reads (format; page = a page's name; text=1 = editable text)
function exQuery(kind, fmt, page) {
  if (kind === "script") return `what=script&format=${fmt}`;
  if (kind === "clean" || kind === "pages" || kind === "jpg" || kind === "pdf") return `what=${kind}`;
  return "what=psd" + (page ? `&page=${encodeURIComponent(page.name)}` : "") + (kind === "psdText" ? "&text=1" : "");
}
// what is being made, as a recipe (worded again in a new page language)
function exWhat(kind, fmt, n) {
  if (kind === "script") return () => t("ex.what.script", { ext: fmt.toUpperCase() });
  if (kind === "clean") return () => t("ex.what.clean");
  if (kind === "pages") return () => t("ex.what.pages");
  if (kind === "jpg") return () => t("ex.what.jpg");
  if (kind === "pdf") return () => t("ex.what.pdf");
  const k = kind === "psdText" ? "ex.what.psdText" : "ex.what.psd";
  return n ? () => t(k + "Page", { n }) : () => t(k);
}
// the server's file name (Content-Disposition: attachment; filename*=UTF-8''…), else one made from the project's id
function exFileName(cd, fallback) {
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd || "") || /filename="?([^";]+)"?/i.exec(cd || "");
  if (m) { try { return decodeURIComponent(m[1].trim()); } catch (e) { return m[1].trim(); } }
  return fallback;
}
// a refusal -> [the page's sentence, the server's own words below it or null], both recipes. The page's sentence comes
// from the refusal's code (CONTRACT §5); a fixed server sentence the page knows (i18n.js srvText) is shown in the page's
// language; any other is shown as it came, under "The server says:". A bare status (an "NNN: reason" text answer, a
// proxy's page) never shows its number.
function exRefusal(status, body, kind, what) {
  const code = body && typeof body === "object" && typeof body.code === "string" ? body.code : "";
  let raw = typeof body === "string" ? body : String(body?.error?.message || body?.error || "");
  raw = raw.replace(/^\s*\d{3}:\s*/, "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 300);
  const bare = raw.replace(/^page \S+: /, ""), known = !!raw && srvText(bare) !== bare;   // one of the server's fixed sentences
  let key = ["not_ready", "missing_library", "too_many", "too_slow", "busy", "bad_format", "no_file", "bad_line"].includes(code) ? "ex.err." + code : "";
  if (code === "too_big" || (!code && status === 413)) key = kind === "import" ? "ex.err.fileTooBig" : "ex.err.pageTooBig";
  if (code === "bad_script") key = /^the lines were written/.test(raw) ? "ex.err.letterFail" : known ? "" : "ex.err.bad_script";
  if (!code && status === 503) key = "ex.err.busy";
  if (!key && known) return [() => srvText(raw), null];
  const main = key ? () => t(key) : () => t("ex.fail", { what: tWords(what) });
  return [main, raw && !(key && known) ? () => t("ex.said", { msg: srvText(raw) }) : null];
}
async function exBody(r) {
  const ct = r.headers.get("content-type") || "";
  try { return ct.includes("json") ? await r.json() : await r.text(); } catch (e) { return ""; }
}

// ---------------------------------------------------------------- the box's state line
function exSay(msg, detail, list) {
  tSay($("#ex-msg"), msg || "");
  tSay($("#ex-detail"), detail || "");
  $("#ex-detail").hidden = !detail;
  const ul = $("#ex-list"); ul.replaceChildren();
  for (const r of list || []) { const li = document.createElement("li"); tSay(li, r); ul.appendChild(li); }
  ul.hidden = !ul.children.length;
  // (the live region itself stays in the page, so what is written into it is read out)
  $("#ex-status").classList.toggle("ex-on", !!msg);
}
// the same news as a toast, but only when the box was closed meanwhile: an open box says it in its status line, and
// a toast (drawn above the boxes) would cover its lower buttons for seconds; such a toast still shown when the box is
// opened again goes, as its news is in the box (EX.told)
function exTell(m, err) {
  if (!$("#ex").hidden) return;
  const d = toast(m, err, err ? 9000 : undefined);
  if (d) EX.told.push(d);
}
function exBusy(on) {
  $("#ex-stop").hidden = !on;
  $("#ex").classList.toggle("ex-working", on);
  $("#ex-status").setAttribute("aria-busy", on ? "true" : "false");
  exRender();
}

// "Pages as JPG": the pages that are in the file as PNG after all (their names), as a recipe; none -> null
const jpgAsPng = (names) => (names.length ? () => t("ex.jpgAsPng", { pages: names.slice(0, 12).join(", ") + (names.length > 12 ? " …" : "") }) : null);

// ---------------------------------------------------------------- one download
async function exGet(kind, fmt, onePage) {
  const j = MG.job;
  if (!j || inCloud() || EX.run || !exKinds().has(exKindOf(kind))) return;   // (a kind this server does not build: no button)
  const page = onePage ? mgCur() : null;
  if (onePage && !page?.done) return;
  const n = page ? MG.page + 1 : 0, what = exWhat(kind, fmt, n), name = mgName(j);
  const query = exQuery(kind, fmt, page);
  const base = `/api/projects/${exId(j)}/download`;
  const ctrl = new AbortController();
  EX.run = { ctrl, what };
  exSay(() => t("ex.working", { what: tWords(what), name }), () => t("ex.canLeave"));
  exBusy(true);
  // with a key: a one-time ticket bound to exactly this file (the key stays in the header of the ticket's request)
  const viaTicket = async () => fetch(apiUrl((await postJSON(`${base}-ticket?${query}`, {})).url), { signal: ctrl.signal });
  try {
    let r = accessOn() ? await viaTicket() : await fetch(apiUrl(`${base}?${query}&link=1`), { signal: ctrl.signal });
    if (r.status === 401 && !accessOn() && await accessAsk()) r = await viaTicket();   // the server asks for its key
    if (!r.ok) {
      const [m, d] = exRefusal(r.status, await exBody(r), kind, what);
      exSay(m, d); exTell(m, true);
      return;
    }
    const ext = kind === "script" ? fmt : kind === "pdf" ? "pdf" : kind === "clean" || kind === "pages" || kind === "jpg" || !page ? "zip" : "psd";
    const file = exFileName(r.headers.get("Content-Disposition"), `${j.id}-${["script", "clean", "pages", "jpg", "pdf"].includes(kind) ? kind : "psd"}.${ext}`);
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = file; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    const saved = () => t("ex.saved", { file });
    // (its signs are still being improved: the file has them as they are now, and none is made again by itself)
    const plain = kind !== "script" && kind !== "clean" && !!window.signsLater?.works(MG.job) && MG.job.id === j.id;
    const asPng = kind === "jpg" ? jpgAsPng((r.headers.get("X-Willtoon-Png") || "").split(",").filter(Boolean).map(decodeURIComponent)) : null;
    const more = plain || asPng ? () => [asPng?.(), plain ? t("prog.signs") : ""].filter(Boolean).join(" ") : null;
    exSay(saved, more); exTell(more ? () => `${saved()} ${more()}` : saved);
  } catch (e) {
    if (e?.name === "AbortError") { exSay(() => t("ex.stopped", { what: tWords(what) })); return; }
    // a refusal of the ticket (api() threw with the server's answer), else the network
    const [m, d] = e?.status ? exRefusal(e.status, e.body, kind, what) : [() => t("toast.netFail"), null];
    exSay(m, d); exTell(m, true);
  } finally {
    EX.run = null;
    exBusy(false);
  }
}

// ---------------------------------------------------------------- 📄 a script sent back in
// the server's reasons for a row it did not write (transapp/jobs.py script_rows / edit_many) -> the page's words; a
// reason not listed here is shown as it came
const EX_WHY = {
  "no such page": "page", "no such balloon": "balloon", "the original changed": "original", "kept as drawn": "kept",
  kept: "kept", same: "same", "no check value": "nocheck", "changed since the export": "changed",
  "a line without | in the translation": "bar", "the translation is empty": "empty",
  "the line is in the script twice": "twice", waiting: "waiting", page_waiting: "waiting", changed: "changedNow",
};
function exWhy(why) {
  const s = String(why ?? "");
  const long = /^longer than (\d+) characters$/.exec(s);
  if (long) return t("ex.why.long", { n: long[1] });
  return EX_WHY[s] ? t("ex.why." + EX_WHY[s]) : srvText(s);
}
const EX_ROWS = 8;   // skipped rows listed in the box; the rest counted
async function exImport(file) {
  const j = MG.job;
  if (!j || inCloud() || EX.run || !file || !exKinds().has("script")) return;
  const ext = (file.name.match(/\.([A-Za-z0-9]+)$/)?.[1] || "").toLowerCase();
  const what = () => t("ex.back");
  if (!EX_FORMATS.includes(ext)) { const m = () => t("ex.err.bad_format"); exSay(m); exTell(m, true); return; }
  // unsaved edits on the page would be drawn over by the lines that come back
  if (MG.dirty?.size) { const m = () => t("ex.backUnsaved"); exSay(m); exTell(m, true); return; }
  const name = mgName(j);
  EX.run = { ctrl: null, what };
  exSay(() => t("ex.sending", { name }));
  exBusy(true);
  $("#ex-stop").hidden = true;   // (a script is small: it is sent at once, nothing to stop)
  try {
    const fd = new FormData();
    fd.append("script", file, file.name);
    const a = await apiUpload(`/api/projects/${exId(j)}/script?format=${ext}`, fd);
    const lines = +a?.lines || 0, pages = (a?.pages || []).length, skipped = a?.skipped || [], ignored = a?.ignored || [];
    const lt = { done: "ex.backLettered", queued: "ex.backQueued" }[a?.lettering];
    const notes = [];
    if (lines && lt) notes.push(() => t(lt));
    if (skipped.length) notes.push(() => t("ex.backSkipped", { n: skipped.length }));
    if (ignored.length) notes.push(() => t("ex.backIgnored", { n: ignored.length }));
    const rows = skipped.slice(0, EX_ROWS).map((r) => () => t("ex.backRow", { page: r.page, line: r.line, why: exWhy(r.why) }));
    if (skipped.length > EX_ROWS) rows.push(() => t("ex.backMore", { n: skipped.length - EX_ROWS }));
    const msg = lines ? () => t("ex.backDone", { n: lines, p: pages }) : () => t("ex.backNone");
    exSay(msg, notes.length ? () => notes.map((f) => f()).join(" ") : null, rows);
    exTell(msg);
    if (lines && MG.job?.id === j.id) mgRefresh();
  } catch (e) {
    const [m, d] = e?.status ? exRefusal(e.status, e.body, "import", what) : [() => e?.message || t("toast.netFail"), null];
    exSay(m, d); exTell(m, true);
    if (e?.status === 400 && /^the lines were written/.test(String(e.body?.error || "")) && MG.job?.id === j.id) mgRefresh();
  } finally {
    EX.run = null;
    exBusy(false);
  }
}

// ---------------------------------------------------------------- what this server builds
// GET /api/info `exports`: the kinds of file …/download builds here (the server's DOWNLOAD_KINDS: cbz, pages, script,
// clean, psd and psd_text). A server without the field builds the script and the cleaned pages, never a PSD
const EX_KINDS_UNLISTED = ["script", "clean"];
function exKinds() {
  const k = typeof APP !== "undefined" ? APP.info?.exports : null;
  return new Set(Array.isArray(k) ? k : EX_KINDS_UNLISTED);
}
const exKindOf = (kind) => (kind === "psdText" ? "psd_text" : kind);   // a button's data-ex -> its kind

// ---------------------------------------------------------------- shown / greyed with the project (projects.js mgRenderHead)
function exRender() {
  const open = $("#ex-open"), box = $("#ex");
  if (!open || !box) return;
  // each part of the box needs one of its data-kind kinds, and one with data-at is only for the app on your own PC ("own")
  // or only for the online page; the Export item needs one shown group
  const kinds = exKinds(), placed = (el) => !el.dataset.at || (el.dataset.at === "own") !== inCloud();
  box.querySelectorAll("[data-kind]").forEach((el) => { el.hidden = !placed(el) || !el.dataset.kind.split(" ").some((k) => kinds.has(k)); });
  const groups = ["pages", "jpg", "pdf", "script", "clean", "psd", "psd_text"].some((k) => kinds.has(k));
  const j = typeof MG !== "undefined" ? MG.job : null;
  const show = groups && !!j && (j.pages || []).some((p) => p.done);
  open.hidden = !show;
  if (!show && !box.hidden && !EX.run) ovClose("ex");
  const cur = typeof mgCur === "function" ? mgCur() : null, here = !!cur?.done, busy = !!EX.run;
  box.querySelectorAll("button[data-ex]").forEach((b) => { b.disabled = busy || (b.dataset.scope === "page" && !here); });
  $("#ex-back-pick").disabled = busy;
  const n = j ? (MG.page || 0) + 1 : 1;
  box.querySelectorAll('button[data-scope="page"]').forEach((b) => { b.textContent = t("ex.thisPage", { n }); });
  // a script button shows its file type; a screen reader hears "Script as CSV" (the name holds the shown word)
  box.querySelectorAll('button[data-ex="script"]').forEach((b) => b.setAttribute("aria-label", t("ex.scriptAs", { ext: b.textContent.trim() })));
  $("#ex-page-note").hidden = here || !(kinds.has("psd") || kinds.has("psd_text"));
}
window.exRender = exRender;

document.addEventListener("DOMContentLoaded", () => {
  const box = $("#ex");
  if (!box) return;
  $("#ex-open").addEventListener("click", () => {
    if (typeof MG === "undefined" || !MG.job) return;
    window.rdMenuBtn?.().focus();   // closing the box gives the keyboard back to ⋯ or Download (the menu closes behind it)
    exRender();
    // news told by a toast while the box was closed, still on the screen: it stays in the box's status line, the toast goes
    const told = EX.told.filter((d) => d.isConnected);
    EX.told = [];
    for (const d of told) d.remove();
    if (!EX.run && !told.length) exSay("");
    ovOpen("ex");
  });
  $("#ex-close").addEventListener("click", () => ovClose("ex"));
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-ex]");
    if (!b || b.disabled) return;
    exGet(b.dataset.ex, b.dataset.fmt || "", b.dataset.scope === "page");
  });
  $("#ex-stop").addEventListener("click", () => EX.run?.ctrl?.abort());
  $("#ex-back-pick").addEventListener("click", () => $("#ex-back-file").click());
  $("#ex-back-file").addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";   // the same file can be sent again
    exImport(f);
  });
});

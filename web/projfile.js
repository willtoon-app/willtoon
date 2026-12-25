// SPDX-License-Identifier: AGPL-3.0-only
// The project file (.willtoon): the whole project saved to one file, opened again later here or on the other side (your own
// PC <-> the online service). Saving is one item of the project's ⋯ menu (#mg-save-file). Opening needs no control of its
// own: a project file dropped or chosen where pages are added is known by its first bytes, whatever its name, and opens
// as a new project at once (newproject.js mgAddFiles asks pfTake first). What the file holds: docs/CONTRACT.md §2.9.
//
// Own PC: the server writes the file (GET …/download?what=project) and reads it (POST /api/projects/open).
// Shown only where the server says so: GET /api/info `exports` lists "project" (config [features] project_file).
"use strict";
// What the opened project's notes say, and why a file was not opened: the own PC server's code, or the reason
// web/projfile_cloud.js gives -> a whole sentence of the page's dictionary (web/i18n.js "pf.…") with the file's {name}
const PF_NOTES = {
  font: "pf.noFont", model: "pf.noModel",
};
const PF_WHY = {
  not_project: "pf.badKind", damaged: "pf.badDamaged", newer: "pf.badNewer",
};
/** When the service's next day begins (midnight UTC), as the person's own clock shows it. */
function pfNextDay(now = new Date()) {
  const at = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1));
  try { return new Intl.DateTimeFormat(typeof uiLang === "function" ? uiLang() : undefined, { month: "long", day: "numeric", hour: "numeric", minute: "2-digit" }).format(at); }
  catch (e) { return at.toLocaleString(); }
}
/** Why the file `name` was not opened. A reason without a sentence of its own is told in the server's words. */
const pfWhy = (name, e) => { const k = PF_WHY[e.pf || e.body?.code || e.name]; return k ? t(k, { max: e.body?.max, name, when: pfNextDay() }) : t("pf.openFail", { name, msg: e.message }); };
const PF = { saving: false, pct: 0, queue: [], opening: false };
const PF_EXT = ".willtoon", PF_FIRST = "manifest.json";

/** Is saving and opening switched on here? */
function pfOn() {
  if (typeof APP === "undefined") return false;
  return Array.isArray(APP.info?.exports) && APP.info.exports.includes("project");
}

/** The places that speak of project files (where pages are added; the hosted page's question after a project and its red
 * warning) do so only where they can be opened. Called once GET /api/info is there (newproject.js mgFillOptions). */
function pfPlaces() {
  const on = pfOn(), word = (el, was, now) => { if (el) { el.dataset.i18n = on ? now : was; el.textContent = t(el.dataset.i18n); } };
  word($("#mg-drop"), "form.drop", "pf.drop");
}

// ---------------------------------------------------------------- opening
/** Does the file begin as a project file (a ZIP whose first entry is manifest.json)? */
async function pfIs(f) {
  try {
    const b = new Uint8Array(await f.slice(0, 30 + PF_FIRST.length).arrayBuffer());
    return b[0] === 0x50 && b[1] === 0x4b && b[2] === 3 && b[3] === 4 && new TextDecoder().decode(b.subarray(30)) === PF_FIRST;
  } catch (e) { return false; }
}
/** The files dropped or chosen where pages are added: true = looked at here first (a picture never is). Project files open,
 * one after the other; everything else goes on to the form as before (mgAddFiles). */
function pfTake(files) {
  if (!pfOn() || files.every((f) => MG_PIC.test(f.name))) return false;
  (async () => {
    const rest = [];
    for (const f of files) {
      if (MG_PIC.test(f.name)) rest.push(f);
      else if (await pfIs(f)) PF.queue.push(f);
      else if (f.name.toLowerCase().endsWith(PF_EXT)) toast(() => t("pf.badKind", { name: f.name }), true, 9000);
      else rest.push(f);
    }
    if (rest.length) mgAddFiles(rest, true);
    pfNext();
  })();
  return true;
}
async function pfNext() {
  if (PF.opening) return;
  PF.opening = true;
  try { while (PF.queue.length) await pfOpen(PF.queue.shift()); } finally { PF.opening = false; mgRenderFiles(); }
}
// (the files' line of the form says how far it is; the form itself stays as it is)
function pfShow(key, o) { const el = $("#mg-files"); if (el) el.textContent = t(key, o); }
/** The file sent and opened as a new project -> {id, notes}. */
function pfSend(f, name) {
  // (the bytes as they are: a renamed file's own type would be refused)
  return apiUpload("/api/projects/open", f.slice(0, f.size, "application/octet-stream"),
    (pct) => (pct < 100 ? pfShow("pf.opening", { name, pct }) : pfShow("pf.checking", { name })));
}
async function pfOpen(f) {
  const name = f.name;
  pfShow("pf.opening", { name, pct: 0 });
  try {
    const r = await pfSend(f, name);
    toast(() => t("pf.opened"));
    for (const n of r.notes || []) if (PF_NOTES[n]) toast(() => t(PF_NOTES[n]), false, 9000);
    await mgLoad(); await mgOpen(r.id);
  } catch (e) { if (!e.stale) toast(() => pfWhy(name, e), true, 9000); }
}

// ---------------------------------------------------------------- saving
// a network failure in the page's own words, not the browser's English "Failed to fetch" (as app.js api)
const pfNet = (p) => p.catch(() => { const e = new Error(t("toast.netFail")); e.net = true; throw e; });
/** The open project as one file -> {file (its name), blob}. */
async function pfFile(j) {
  const q = "what=project", base = `/api/projects/${encodeURIComponent(j.id)}/download`;
  // with an access key: a one-time ticket for exactly this file (the key stays in a header, as in web/exports.js)
  const viaTicket = async () => pfNet(fetch(apiUrl((await postJSON(`${base}-ticket?${q}`, {})).url)));
  let r = accessOn() ? await viaTicket() : await pfNet(fetch(apiUrl(`${base}?${q}&link=1`)));
  if (r.status === 401 && !accessOn() && await accessAsk()) r = await viaTicket();
  if (!r.ok) {
    const body = await exBody(r);
    throw new Error(body?.code === "running" ? t("pf.running") : srvText(typeof body === "string" ? body || t("toast.netFail") : body?.error || t("toast.netFail")));
  }
  return { file: exFileName(r.headers.get("Content-Disposition"), j.id + PF_EXT), blob: await pfNet(r.blob()) };
}
// a rest that no file carries -> what is said instead of saving, or "". The open question on the page language: the file would
// open without it, and ▶ Continue would go on in the wrong language
function pfFirst(j) {
  if (window.langqWaits?.(j)) return "langq.waits";
  return "";
}
window.pfFirst = pfFirst;
async function pfSave() {
  const j = MG.job, b = $("#mg-save-file");
  if (!j || !b || PF.saving || !pfOn()) return;
  // changes not applied are in no stored file yet, so the saved one would lack them: said, with their pages, instead
  if (MG.dirty.size) {
    const pages = kpNums(MG.dirty);
    toast(() => mkT("app.unsaved", { pages }), true, 9000);
    return;
  }
  const first = pfFirst(j);
  if (first) { toast(() => t(first), true, 9000); return; }
  PF.saving = true; PF.pct = 0; pfRender();
  try {
    const { file, blob } = await pfFile(j);
    const a = document.createElement("a"), url = URL.createObjectURL(blob);
    a.href = url; a.download = file; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    if (window.signsLater?.works(MG.job?.id === j.id ? MG.job : j)) toast(() => t("prog.signs"));   // (as with a download)
  } catch (e) { if (!e.stale) toast(() => t("pf.saveFail", { msg: e.message || t("toast.netFail") }), true, 9000); }
  finally { PF.saving = false; pfRender(); }
}
/** The menu item, drawn with the project's head (projects.js mgRenderHead). */
function pfRender() {
  const b = $("#mg-save-file"); if (!b) return;
  const j = typeof MG !== "undefined" ? MG.job : null;
  b.hidden = !pfOn() || !j;
  if (b.hidden) return;
  const run = mgJobActive(j);
  b.disabled = run || PF.saving;
  b.title = t(!run ? "pf.saveTitle" : mgNoStop() ? "pf.wait" : "pf.running");   // (no ⏹ here: nothing to stop)
  b.firstElementChild.textContent = t(!PF.saving ? "pf.save" : PF.pct ? "pf.savingPct" : "pf.saving", { pct: PF.pct });
}
window.pfTake = pfTake;
window.pfRender = pfRender;
window.pfPlaces = pfPlaces;
document.addEventListener("DOMContentLoaded", () => {
  $("#mg-save-file")?.addEventListener("click", pfSave);
  // the file picker lists project files too, once they can be opened here
  const inp = $("#mg-file");
  inp?.addEventListener("click", () => { if (pfOn() && !inp.accept.includes(PF_EXT)) inp.accept += "," + PF_EXT; });
});

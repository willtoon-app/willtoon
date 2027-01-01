// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: the project panel (new project, list, ⏳ Now, viewer, lines editor) and the 📖 reader.
// Uses app.js ($, $$, api, postJSON, toast, esc, fmtTook, the language helpers, ★ stars, ✋ own order).
// Server: transapp/jobs.py through /api/projects (docs/CONTRACT.md §5).

const MG = { ready: false, info: null, jobs: [], job: null, page: 0, view: "side", files: [], boxes: false, dirty: new Set(),
  poll: null, hover: null };
const MG_FORM = "transapp_form_v1";
// a project's state in words (i18n.js state.*); an unknown state is shown as the server named it
const mgStateName = (s) => (tHas("state." + s) ? t("state." + s) : s);
// the open project's languages; fonts and their look in the browser come from the target language (GET /api/info)
const mgSrc = () => MG.job?.options?.src || "ja", mgDst = () => MG.job?.options?.dst || "ko";
function mgFontStyle(key) { return fontStyle(mgDst(), key); }
const mgFontName = (key) => fontLabel(mgDst(), key);
// a server without ⏹ (the cloud: features.stop false): no stop buttons; a project ends by itself
const mgNoStop = () => APP.info?.features?.stop === false;
const mgActive = (s) => ["queued", "downloading", "waiting", "reading", "translating", "erasing", "lettering"].includes(s);
// why a page has no translated picture yet: at work, waiting for the user (the quote: after the OK), failed, or stopped
const mgPageWhy = (j) => (j.state === "awaiting" ? (j.note_code === "quote" ? "view.afterOk" : "view.notYet")
  : mgActive(j.state) ? "view.notYet" : j.state === "failed" ? "view.failedPage" : "view.notLettered");
// A cloud project whose upload never finished (the tab was closed or the connection lost after it was added):
// the Worker shows it queued with note_code "waiting_uploads", then failed with error_code "upload_incomplete". Its upload
// links run out after 15 minutes, so from then on it is shown as cut off: not busy, not in ⏳ Now, no ▶ Continue, only 🗑.
// (the list's rows carry both codes)
// One that broke off in this tab is known at once (cloud.js upCutOff)
const MG_UP_LINKS_S = 15 * 60;
const mgUploadCut = (j) => !!j && inCloud() && !window.pfcOpening?.has(j.id) && ((j.state === "queued" && j.note_code === "waiting_uploads"
  && (window.upCutOff?.(j.id) || (Number(j.created) > 0 && Date.now() / 1000 - Number(j.created) > MG_UP_LINKS_S)))
  || (j.state === "failed" && j.error_code === "upload_incomplete"));
const mgJobActive = (j) => !!j && mgActive(j.state) && !mgUploadCut(j);
// a project's name: a locked one (a title that does not open) shows "Locked · <id>" (never an error),
// on the cover after the lock icon, with a tooltip that says how it opens
const mgLocked = (j) => !!(j && !j.title && j.locked);
const mgName = (j) => (j ? j.title || (j.locked ? t("list.locked", { id: j.id }) : j.id) : "");
const mgTip = (j) => mgName(j) + (mgLocked(j) ? "\n" + t("list.lockedTitle") : "");
const MG_ICO_LOCK = '<svg class="ico mg-lock" aria-hidden="true"><use href="#i-lock"/></svg>';
const mgNoteText = (j) => (inCloud() ? cloudNoteText(j) : j.note ? srvText(j.note) : "");
// a project's state in words; one that asks for its page language waits for an answer (web/lang_ask.js); in the cloud
// a task no container has taken yet, and what one at its quote waits for (cloud.js cloudStateWord)
const mgStateWord = (j) => (window.langqWaits?.(j) ? t("langq.waits") : (inCloud() && cloudStateWord(j)) || mgStateName(j.state));
const mgFetch = (id, poll) => (inCloud() ? cloudJob(id, poll) : api(`/api/projects/${encodeURIComponent(id)}`)).then(mgClean);
// a detail's line ids, kinds and boxes go into markup and attributes: ids and box numbers through Number, the kind from
// the known list; a line whose id is no whole number is left out (a copy: the detail as read stays as it is).
// A page hidden by "Hide this page" (detail pages[].hidden, job.json hidden) is left out of `pages`, so the viewer, the
// reader, find, the lines and the .cbz never see it; `pages_hidden` keeps those pages, each with `at`, its place among all
// the pages of the project's folder (the comic check's record counts them all; the list of hidden pages comes from it).
// Kept apart rather than as a second full list, so code that puts a new `pages` into the job cannot leave a stale one.
const MG_KINDS = ["text", "sfx"];
function mgClean(j) {
  if (!j || !Array.isArray(j.pages)) return j;
  const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
  const unit = (u) => ({ ...u, id: Number(u.id), kind: MG_KINDS.includes(u.kind) ? u.kind : "text",
    bbox: Array.isArray(u.bbox) && u.bbox.length === 4 ? u.bbox.map(num) : [0, 0, 0, 0] });
  const all = j.pages.map((p) => (p && Array.isArray(p.units)
    ? { ...p, units: p.units.filter((u) => u && u.id !== null && u.id !== "" && Number.isInteger(Number(u.id))).map(unit) } : p));
  return { ...j, pages: all.filter((p) => !mgIsHidden(p)),
    pages_hidden: all.map((p, at) => (mgIsHidden(p) ? { ...p, at } : null)).filter(Boolean) };
}
const mgIsHidden = (p) => !!p && p.hidden === true;
const mgHiddenOf = (j) => (Array.isArray(j?.pages_hidden) ? j.pages_hidden : []);

// Where the person stopped reading: this browser keeps, for each account and project, the number of the page last looked at (here
// or in Reader mode), and this tab the id of its last project. Ids and numbers only (on the own PC an id is the folder's name).
// Opening a project goes to that page (mgOpen); after a reload the tab opens its last project again (mgShow). The first page
// needs no entry. An entry goes when its project has left the list (mgpTidy)
const MGP_KEY = "transapp_page_v1", MGP_TAB = "transapp_tab_v1", MGP_USERS = 8, MGP = { last: "", tab: "" };
const mgpUser = () => "me";
const mgpObj = (o) => (o && typeof o === "object" && !Array.isArray(o) ? o : {});
function mgpAll() { try { return mgpObj(JSON.parse(localStorage.getItem(MGP_KEY) || "{}")); } catch (e) { return {}; } }   // (blocked or damaged: begun again)
function mgpSave(u, change) {
  const all = mgpAll(), mine = { ...mgpObj(all[u]) }, was = JSON.stringify(mine);
  change(mine);
  if (JSON.stringify(mine) === was) return;
  delete all[u]; if (Object.keys(mine).length) all[u] = mine;
  Object.keys(all).slice(0, -MGP_USERS).forEach((k) => { delete all[k]; });
  try { if (Object.keys(all).length) localStorage.setItem(MGP_KEY, JSON.stringify(all)); else localStorage.removeItem(MGP_KEY); } catch (e) { /* storage blocked: projects open at their first page */ }
}
/** The page on the screen (i = its index): called with every drawing of the project page and of the reader. */
function mgpKeep(i) {
  const j = MG.job, u = mgpUser(); if (!j || j.sample || !u || !j.pages?.length) return;
  const now = `${u}|${j.id}|${i}`; if (now === MGP.last) return;
  MGP.last = now;
  mgpSave(u, (mine) => { if (i > 0) mine[j.id] = i; else delete mine[j.id]; });
}
function mgpAt(id) { const mine = mgpObj(mgpAll()[mgpUser()]), n = Object.hasOwn(mine, id) ? mine[id] : 0; return Number.isInteger(n) && n > 0 ? n : 0; }
/** The list was read: pages of projects that are gone are forgotten. */
function mgpTidy() {
  const u = mgpUser(); if (!u) return;
  const there = new Set(MG.jobs.map((j) => j.id));
  mgpSave(u, (mine) => { Object.keys(mine).forEach((id) => { if (!there.has(id)) delete mine[id]; }); });
}
function mgpTabKeep(id) {
  const now = JSON.stringify([mgpUser(), id]); if (now === MGP.tab) return;
  MGP.tab = now; try { sessionStorage.setItem(MGP_TAB, now); } catch (e) { /* storage blocked: the top of the list, as in a new tab */ }
}
function mgpTabLast() { try { const [u, id] = JSON.parse(sessionStorage.getItem(MGP_TAB) || "[]"); return u === mgpUser() && MG.jobs.some((j) => j.id === id) ? id : null; } catch (e) { return null; } }

async function mgShow() {
  if (!MG.ready) { MG.ready = true; mgWire(); mgrWire(); }
  const gen0 = mgOpenGen;   // the opens in flight (or finished) while the list loads: this fallback only fills an empty screen
  await mgLoad();
  // This tab's last project (a reload), else the top of the list (★ first) — only when nothing is open and no other open was
  // started while the list was loading. A caller's open can be in flight across that await; this fallback would take the screen
  // from a project the person is already reading.
  if (!MG.job && mgOpenGen === gen0 && MG.jobs.length) {
    // (a new project begun while the list was loading keeps the screen: this one opens behind it)
    const form = MG.begun || MG.files.length > 0 || mgHiddenBehind(), open = mgOpen(mgpTabLast() || favSort(mgOrdered(), "projects", (j) => j.id)[0].id);
    if (form) window.ncShow?.(true, true);
    await open;
    if (form && mgHiddenBehind()) window.ncShow(true, true);   // (its ✕, now that there is a project to go back to)
  }
}
// (a top-level function already is window.<name>: assign the function itself; "window.f = (x) => f(x)" would replace f by a
// wrapper that calls itself until the stack overflows)
window.mgShow = mgShow;

async function mgLoad() {
  await Promise.all([favLoad(), ordLoad()]);
  let list; try { list = await api("/api/projects"); if (inCloud()) await cloudRows(list.jobs); }
  catch (e) { if (!e.stale) toast(tLater(t, "toast.loadFail", { msg: e.message }), true); return; }
  MG.info = { ...APP.info, ...list };
  MG.jobs = list.jobs.map(mgRowKeep);
  mgpTidy();
  mgFillOptions();
  mgRenderJobs();
  const ins = APP.info?.installed || {}, ok = !!(ins.layout && ins.lama && ins.llm);
  $("#mg-missing").hidden = ok;
  $("#mg-go").disabled = !ok || !!MG.starting;   // (a project is being sent: web/newproject.js mgStart)
}

const MG_ROW_KEYS = ["progress", "note", "error", "note_code", "error_code", "lock", "timings", "redo", "run_started", "finished", "updated"];
function mgRowKeep(j) {
  if (!inCloud()) return j;
  const from = MG.job?.id === j.id ? MG.job : MG.jobs.find((x) => x.id === j.id);
  if (from && from.state === j.state) MG_ROW_KEYS.forEach((k) => { if (!(k in j) && k in from) j[k] = from[k]; });
  return j;
}
// the open project's numbers on its list row (⏳ Now and the list follow the head)
function mgRowSync() {
  const i = MG.jobs.findIndex((j) => j.id === MG.job?.id); if (i < 0) return;
  Object.assign(MG.jobs[i], { state: MG.job.state, progress: MG.job.progress, error: MG.job.error, note_code: MG.job.note_code,
    error_code: MG.job.error_code, lock: MG.job.lock, n_done: MG.job.pages.filter((p) => p.done).length || MG.job.n_done || 0,
    n_pages: MG.job.pages.length || MG.job.n_pages || 0, timings: MG.job.timings, note: MG.job.note, redo: MG.job.redo,
    run_started: MG.job.run_started, since: MG.job.since, finished: MG.job.finished, updated: MG.job.updated, awaiting: MG.job.awaiting,
    other_lang: MG.job.other_lang, signs: MG.job.signs, work: MG.job.work });
  if (inCloud()) Object.assign(MG.jobs[i], { title: MG.job.title, locked: MG.job.locked, title_enc: MG.job.title_enc });
}

// ---------------------------------------------------------------- how far a project's work is
// One percentage over the whole of it (`work`: transapp/work_left.py, web/work_cloud.js), never a count of pages. Every place
// that says it asks here (the head, the covers, ⏳ Now, the top bar, the reader, the browser's tab), so no two can differ.
// Seen in this tab: `top` = project -> [the run it belongs to, the highest number shown], `new` = the projects seen at work
// with pages still to come, `ran` = those seen at work at all
const PR = { top: new Map(), new: new Set(), ran: new Set() };
const prLater = (j) => !!j && j.state === "done" && sgWorks(j);   // (every page is there, the signs get better letters)
// Is it news that all pages can be read? Not when only some of a finished project's pages are made again (`redo`): the others
// were there all along
const prNews = (j) => { const again = new Set((j.redo || []).map((r) => r?.page)).size, n = j.pages?.length || j.n_pages || 0;
  return !again || again >= n || n - (j.pages ? j.pages.filter((p) => p.done).length : j.n_done || 0) > again; };
/** {on: at work, pct: 0 to 99, or null: not known, or its turn has not come; read: the pages it began without can all be
 * read now}. 100 is no number of a project at work: only "Done" says that nothing changes any more. */
function prOf(j) {
  const later = prLater(j);
  if (!later && !mgJobActive(j)) {
    // (the list may know of the end before the open project's own reading does: its number stays until that one has ended too)
    if (j && !(MG.job && MG.job !== j && MG.job.id === j.id && mgJobActive(MG.job))) { PR.top.delete(j.id); PR.new.delete(j.id); }
    return { on: false, pct: null, read: false };
  }
  PR.ran.add(j.id);
  const w = j.work, n = w ? Number(w.pct) : NaN;
  if (w && !w.readable && !later && prNews(j)) PR.new.add(j.id);
  const read = later || (!!w?.readable && PR.new.has(j.id));
  if (j.state === "queued" || !Number.isFinite(n)) return { on: true, pct: null, read };
  // (an answer that comes late may hold an older number: the bar never goes back)
  // (a row of the list that is a stage ahead of the open project does not say when its run began, mgRowKeep: it is the known one)
  const top = PR.top.get(j.id), run = j.run_started || top?.[0] || 0;
  const pct = Math.max(top && top[0] === run ? top[1] : 0, Math.min(99, Math.max(0, Math.floor(n))));
  PR.top.set(j.id, [run, pct]);
  return { on: true, pct, read };
}
// "35 %" as the page's language writes it
const prPct = (n) => new Intl.NumberFormat(uiLang(), { style: "percent", maximumFractionDigits: 0 }).format(n / 100);
/** A project's state in words, with the number while it is at work: "Translating · 35%", then "You can start reading · 82%".
 * o.stage: the stage's own word (beside a button that waits for it); o.by: the number in steps of that many. */
function prWord(j, o = {}) {
  if (mgUploadCut(j)) return t("state.upCut");
  const { pct, read } = prOf(j);
  return (read && (!o.stage || prLater(j)) ? t("prog.read") : mgStateWord(j)) + (pct === null ? "" : " · " + prPct(pct - (pct % (o.by || 1))));
}
// what goes in brackets after it: a stage's note, never beside "You can start reading"
const prNote = (j) => (prOf(j).read ? "" : mgNoteText(j));
/** The page being worked on, and the names of those not finished: {at, left}. The signs' second round names its pages
 * (`signs.pages`); before it a page is finished when it is lettered. */
function prPages(j) {
  const all = j.pages || [], signs = prLater(j) ? new Set(j.signs?.pages || []) : null, p = j.progress;
  const left = all.filter((x) => (signs ? signs.has(x.name) : !x.done));
  const goes = signs || ["reading", "erasing", "translating", "lettering"].includes(j.state);
  const named = !signs && p && p.of === all.length ? all[Math.max(0, p.step - 1)] : null;
  return { at: goes ? (left.includes(named) ? named : left[0])?.name || "" : "", left: new Set(left.map((x) => x.name)) };
}
// The browser's tab speaks of the open project, so it can be watched from another tab: its number while it is at work, its
// state while it waits, "Done" at the end, and what stopped it. No project open, or one that was finished before this tab
// saw it at work: the page's own title.
function prTab(j) {
  if (!j || j.sample) return "";
  const { on, pct } = prOf(j);
  if (on) return pct === null || j.state === "waiting" ? mgStateWord(j) : prPct(pct);
  if (mgUploadCut(j)) return t("state.upCut");
  return j.state !== "done" || PR.ran.has(j.id) ? mgStateWord(j) : "";
}
function prTitle() {
  const s = prTab(MG.job) || t("doc.title");
  if (document.title !== s) document.title = s;
}
window.prTitle = prTitle;

// A message that ends with "Watch it in Now.": in ✎ Edit mode, where ⏳ Now is not in sight, without that sentence. It is the
// last one in every language (tests/test_i18n_packs.mjs looks)
const NOW_LAST = /^([\s\S]*[.。])\s*[^.。]+[.。]$/;
const tNow = (k, v) => (window.edOn?.() ? t(k, v).replace(NOW_LAST, "$1") : t(k, v));

// ---------------------------------------------------------------- job list
function mgStatusLine(j) {
  if (mgUploadCut(j)) return t("state.upCut");
  return `${prWord(j)}${window.whoBadge?.(j) || ""}`;
}
// a project's error line: the cut-off upload in the page's words, else the server's text
const mgErrText = (j) => (mgUploadCut(j) ? t("view.upCut") : inCloud() ? cloudErrText(j) : j.error ? srvText(j.error) : "");
// ✋ own order (ORD): the projects as the user dragged them, new ones on top (newest first)
const mgOrdered = () => ordSort(MG.jobs, "projects", (j) => j.id);
// the list is a grid of covers: a dragged project lands before or after a cover by the pointer's side
ORD_HOOKS.projects = { ids: () => mgOrdered().map((j) => j.id), rerender: () => mgRenderJobs(), horizontal: true,
  // the keyboard move (app.js ordKey): the project's name for the message, the focus back on the moved cover
  name: (id) => mgName(MG.jobs.find((j) => j.id === id) || { id }),
  focus: (id, star, o) => $$("#mg-jobs li[data-id]").find((li) => li.dataset.id === id && li.classList.contains("in-star") === !!star)?.querySelector(".mg-j-open")?.focus(o) };
// the page count once it is known (a strip being cut has none yet: no "0/?")
const mgPagesPart = (j, key) => (j.n_pages ? " · " + tn(key, j.n_pages, { done: j.n_done }) : "");
// a part of a cover's state line (" · 35%", " · 2/2 pages", " · 1 min 05 s") as HTML: whole (no-break spaces + .mg-j-pt nowrap),
// so a narrow cover wraps between two parts. The "·" hangs before its part (.mg-j-dot, web/style.css) and is not seen where
// the part begins a line: no line begins or ends with it
const mgRowPart = (s) => (s ? `<span class="mg-j-gap"> </span><span class="mg-j-pt"><span class="mg-j-dot">· </span>${esc(s.replace(/^ · /, "").replace(/ /g, " "))}</span>` : "");
const mgRowState = (j) => mgStatusLine(j).split(" · ").map((x, i) => (i ? mgRowPart(x) : esc(x))).join("");
function mgRenderJobs() {
  const ul = $("#mg-jobs"), add = $("#mg-new");
  // empty list: one clear action that leads to the drop zone
  if (add) {
    add.hidden = MG.jobs.length > 0;
    add.onclick = () => { const dz = $("#mg-drop"); dz.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); dz.focus({ preventScroll: true }); };
  }
  const none = "list.empty", mark = "";
  // (comics made in another browser: their number, never "no projects yet" under the line that speaks of them)
  if (!MG.jobs.length) { const say = inCloud() ? keysFar(none) : t(none); ul.innerHTML = say && `<li class="mg-empty${mark}">${esc(say)}</li>`; mgNowRender(); if (inCloud()) { keysShelf(); cloudKeepCheck(); cloudKeepPaint(); } return; }
  // a cover: its title is a button (Tab reaches it, Enter / Space opens the project); a click anywhere on the cover opens it too;
  // its tooltip = the full name (cut with … on the cover) + how to move it (drag, or Alt + ← / →)
  const focused = document.activeElement?.closest?.("#mg-jobs li[data-id]");
  const focusId = focused?.dataset.id, focusStar = focused?.classList.contains("in-star");
  ul.innerHTML = favGrouped(mgOrdered(), "projects", (j) => j.id, (j, inStar) => `<li data-id="${esc(j.id)}" class="${MG.job?.id === j.id ? "on" : ""} st-${esc(j.state)}${favOn("projects", j.id) ? " starred" : ""}${inStar ? " in-star" : ""}" draggable="true"${MG.job?.id === j.id ? ' aria-current="true"' : ""}${inStar ? ` title="${esc(mgTip(j) + "\n" + t("list.dragStar"))}"` : ` data-ord="projects" data-ord-id="${esc(j.id)}" title="${esc(mgTip(j) + "\n" + t("list.drag"))}"`}>${favBtn("projects", j.id, "fav-row")}
    <button type="button" class="mg-j-title mg-j-open"${MG.job?.id === j.id ? ' aria-current="true"' : ""} aria-describedby="mg-jd-${esc(j.id)}${inStar ? "-s" : ""}">${mgLocked(j) ? MG_ICO_LOCK : ""}${esc(mgName(j))}</button>
    <div id="mg-jd-${esc(j.id)}${inStar ? "-s" : ""}"><div class="mg-j-pair">${esc(langNative(j.options?.src || "ja"))} → ${esc(langNative(j.options?.dst || "ko"))}</div>
    <div class="mg-j-s"><span class="mg-j-w">${mgRowState(j)}${inCloud() && prNote(j) && mgActive(j.state) && !mgUploadCut(j) ? esc(t("view.noteParen", { note: prNote(j) })) : ""}${prOf(j).on ? "" : mgRowPart(mgPagesPart(j, "list.pages"))}${j.timings?.total && j.state === "done" && !prOf(j).on ? mgRowPart(fmtTook(j.timings.total)) : ""}</span></div>
    ${mgErrText(j) ? `<div class="mg-j-err">${esc(mgErrText(j))}</div>` : ""}${inCloud() ? cloudKeepCard(j) : ""}</div></li>`, esc(t("list.all")), "li");
  $$("#mg-jobs li[data-id]").forEach((li) => {
    const id = li.dataset.id;
    li.onclick = () => mgOpen(id, MG.job?.id === id && "press").then(() => { if (MG.job?.id === id) mgToViewer(); });   // (the title button's Enter / Space click lands here too)
  });
  // redrawn: keep the keyboard's place, without moving the window (a redraw comes with every refresh and view switch)
  if (focusId) ORD_HOOKS.projects.focus(focusId, focusStar, { preventScroll: true });
  mgNowRender();
  if (inCloud()) { keysShelf(); cloudKeepCheck(); cloudKeepPaint(); }
}

// one column (a phone, a narrow window): the opened project is under the library, so the window goes to it and the keyboard
// to its name; two columns: nothing moves
function mgToViewer() {
  const v = $("#mg-viewer");
  if (!v || v.hidden || !matchMedia("(max-width: 1000px)").matches) return;
  v.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  const name = $("#mg-title-view"); if (name) { name.tabIndex = -1; name.focus({ preventScroll: true }); }
}
window.mgToViewer = mgToViewer;

// ---------------------------------------------------------------- viewer
let mgComing = null;   // the project on its way to the screen: {id, again: the open one was to be read again meanwhile}
let mgOpenGen = 0;   // the newest mgOpen owns the screen: an older answer that lands late must not take it
/** The open project was read again, and its pages may have moved: hidden, shown, deleted or added, here, in another tab or by
 * a run. A page's number says nothing then: the open page and the pages with changes are found again by their names, right
 * before `fresh` takes the project's place. When the open page itself is gone, its changes are kept under its name (web/
 * collect.js) and never read as those of the page in its place; pages gone with changes are said. -> is the open page gone? */
function mgFollow(fresh) {
  const old = MG.job, names = fresh.pages.map((x) => x?.name); if (!old || old.sample || old.id !== fresh.id) return false;
  if (old.pages.length === names.length && old.pages.every((x, i) => x?.name === names[i])) return false;
  const at = (i) => (old.pages[i]?.name == null ? -1 : names.indexOf(old.pages[i].name)), p = mgCur(), to = at(MG.page), gone = !!p && to < 0;
  const strokes = gone && typeof drDirty === "function" && drDirty(), ms = typeof MS === "undefined" ? null : MS;
  if (gone && MG.dirty.has(MG.page)) { const e = kpForm(p, true); if (e) kpKeep(e); }
  // (a text box not added yet waits with its page too: web/missed.js msCardTurn)
  const cards = ms ? [ms.at, ...ms.away.map((x) => x.at)].filter((x) => x?.job === old.id).map((x) => x.page) : [];
  const flags = [...MG.dirty], left = old.pages.map((x) => x?.name).filter((n, i) => at(i) < 0 && (flags.includes(i) || cards.includes(n)) && !MG_PAGE_BUSY.has(n));
  MG.dirty.clear(); flags.map(at).forEach((i) => { if (i >= 0) MG.dirty.add(i); });
  if (typeof DR !== "undefined" && DR.ed?.job === old.id && names.includes(DR.ed.page)) DR.ed.idx = names.indexOf(DR.ed.page);
  if (gone && ms?.drag) { ms.drag = null; ms.wrap = null; ms.finger = null; }
  if (to >= 0) MG.page = to;
  mgrFollow(at);
  // (MG_PAGE_BUSY: this tab's own Hide / Delete, whose question was answered)
  const hidden = new Set(mgHiddenOf(fresh).map((x) => x.name)), no = (list) => kpNums(list.map((n) => old.pages.findIndex((x) => x?.name === n)));
  const lost = left.filter((n) => !hidden.has(n)), kept = left.filter((n) => hidden.has(n) && (cards.includes(n) || MG_BACK.has(kpKey(old.id, n))));
  const say = [kept.length && ["hid", { pages: no(kept) }], lost.length && ["del", { pages: no(lost) }], strokes && left.includes(p.name) && hidden.has(p.name) && ["hidDraw", { page: no([p.name]) }]].filter(Boolean);
  if (say.length) toast(() => say.map(([k, v]) => lnT(k, v)).join(" "), true, 12000);
  return gone;
}
// The view a project opens with. On a phone Side by side puts the two pages under each other, the original first: a finished
// project showed the page as it was before, its translation below the window's edge. There it opens with the translation; one
// that is not finished has the original to show. MG.viewHow: "hand" = chosen with the three buttons, kept for every project;
// "auto" = set here, given back where it does not fit. A wider window keeps Side by side
const mgViewDone = (j) => !!j?.pages?.length && (j.state === "done" || j.pages.every((p) => p.done));
function mgViewStart() {
  if (MG.viewHow === "hand") return;
  const want = matchMedia("(max-width: 520px)").matches && mgViewDone(MG.job);
  if (want && MG.view === "side") { MG.view = "tr"; MG.viewHow = "auto"; }
  else if (!want && MG.viewHow === "auto") { MG.view = "side"; MG.viewHow = ""; }
}
/** The open project's run just ended: it gets the view of a finished one (mgViewStart). Who reads at its pages keeps the place in the
 * window: the translation stays where it was, or, below the window's middle, takes the place of the original above it. -> what sees to that once the page is drawn, or
 * null. Not in Edit mode (its view is its own, the project's comes back with Close), not over changes not applied (their page is not drawn anew). */
function mgViewEnds(had) {
  if (had === MG.job.state || MG.job.state !== "done" || (typeof ED !== "undefined" && ED.open) || MG.dirty.size) return null;
  const was = MG.view, stage = $("#mg-stage"), figs = stage.querySelectorAll(".mg-fig"), tr = stage.querySelector(".mg-tr");
  mgViewStart();
  if (was === MG.view || !tr || MGR.open) return null;
  const [own, first] = [tr, figs[0]].map((f) => f.getBoundingClientRect().top), top = own < innerHeight / 2 ? own : first; if (top >= innerHeight) return null;
  stage.style.minHeight = stage.offsetHeight + "px";   // (as long as it was: a shorter page would be moved by the browser)
  return () => mgPlaceKeep(top);
}
// the translated page stays at this height of the window until its picture is there, or until somebody moves the page. (The browser's own
// keeping is off meanwhile: with the picture still to come it keeps the place of what stands under it)
function mgPlaceKeep(top) {
  const root = document.documentElement, stage = $("#mg-stage"), id = MG.job.id, from = performance.now(), moves = ["wheel", "touchstart", "pointerdown", "keydown"];
  let moved = false, there = 0;
  const hand = () => { moved = true; }, step = () => {
    const now = performance.now(), here = MG.job?.id === id && MG.view === "tr", im = stage.querySelector(".mg-tr img:not(.pic-next)"), y = stage.querySelector(".mg-tr")?.getBoundingClientRect().top;
    if (!there && im?.complete && im.naturalWidth > 1) there = now;
    if (here && !moved && y !== undefined && Math.abs(y - top) > 1) scrollBy({ top: y - top, behavior: "instant" });
    if (here && now - from < 8000 && !(there && now - there > 500)) return requestAnimationFrame(step);
    moves.forEach((k) => removeEventListener(k, hand, true)); stage.style.minHeight = root.style.overflowAnchor = "";
  };
  root.style.overflowAnchor = "none"; moves.forEach((k) => addEventListener(k, hand, { capture: true, passive: true })); step();
}
// around (💾 Apply's, web/lines.js mgLateEdits): called right before the page is drawn, what it returns right after
async function mgOpen(id, keepPage = false, around = null) {
  // (read again after an answer to something pressed on it, and another one is on the screen by now: that one stays)
  if (keepPage === true && MG.job && MG.job.id !== id) return;
  if (MG.job?.id !== id && kpLost() && !confirm(kpLeaveWords())) return;
  if (MG.renaming && MG.job?.id !== id) mgRenameEnd();
  // Two opens can be in flight at once (the automatic one on load, a caller's own), and answers come back in the order
  // the network chooses, not the order they were asked in. The generation is taken before the fetch: when a newer open
  // has started by the time this answer lands, this answer belongs to a project the person has left — it is dropped
  // whole (before MG.job, MG.knownState and MG.page are written) so it cannot take the screen.
  // `was` = the project in force before the fetch: re-opening THAT project keeps the reader's page (the automatic open on
  // load can land after a page was turned). A page turned during a fetch for ANOTHER project says nothing about that
  // project, so it never carries a page number across: that one opens at its own page last looked at (mgpAt).
  const was = MG.job?.id;
  // (the open one read again, after an answer to something pressed on it, not by a press: the one that was chosen since
  // keeps its turn, and only where that one does not come is the open one read)
  if (keepPage === true && was === id && mgComing && mgComing.id !== id) { mgComing.again = true; return; }
  const gen = ++mgOpenGen, come = mgComing = { id, again: id !== was && !!mgComing && (mgComing.again || mgComing.id === was) }, here = () => { if (mgComing === come) mgComing = null; };
  let fresh;
  try { fresh = await mgFetch(id); } catch (e) {
    here(); if (!e.stale) toast(e.message, true);
    if (come.again && gen === mgOpenGen) { if (MG.job) mgRefresh(); else mgRender(); }
    return;
  }
  if (gen !== mgOpenGen) { here(); return; }   // a newer open owns the screen now
  // a press that began on the project on the screen counts for that one, not for this one under the same finger (web/app.js)
  await pressEnd();
  here();
  if (gen !== mgOpenGen) {
    return;
  }
  mgFollow(fresh);
  MG.job = fresh;
  if (inCloud()) mgRowSync();
  mgSentSync();
  MG.knownState = MG.job.state; MG.knownLater = prLater(MG.job); MG.saidLater = false;
  // Only the PAGE the reader is on is kept, and only for the project already in force. The unsaved drafts are put back
  // as they always were.
  const sameProject = was === id;
  if (!sameProject && was && kpOn()) kpDrop(was);
  if (!keepPage) { if (!sameProject) MG.page = mgpAt(id); MG.dirty.clear(); }
  mgpTabKeep(id);
  if (sameProject || MG_BACK.size) kpSync();   // (changes kept of its pages: what the project has by now is none any more)
  // the project's own page turning (from its source language; the direction button changes and saves it)
  MG.rtl = MGR.rtl = !!MG.job.reader?.rtl; MGR.strip = !!MG.job.reader?.strip;
  MG.page = Math.min(MG.page, Math.max(0, MG.job.pages.length - 1));
  if (!sameProject) mgViewStart();
  mgRenderJobs();
  const after = around?.();
  mgRender();
  if (sameProject) mgrSync();   // (read again under Reader mode)
  after?.();
  clearInterval(MG.poll); MG.poll = null;
  mgPollOn();
}
// the open project is asked for again and again while a run has it: the cloud has no events, and on your own PC they can be cut
// just when it ends (💾 Apply would stay greyed). The cloud also asks while an edit sent from here is on its way
function mgPollOn() {
  if (!MG.poll && (mgJobActive(MG.job) || mgSentFor(MG.job.id) || sgWorks(MG.job))) MG.poll = setInterval(() => mgRefresh(), inCloud() ? 2000 : 4000);
}
let mgAsked = 0, mgSeen = 0;   // the refreshes asked, the newest one drawn
/** away: the cloud's one request a minute while the tab is hidden (cloud.js cloudAway), else nothing is asked then.
 * -> false when no answer came */
async function mgRefresh(away = false) {
  if (!MG.job || (inCloud() && document.hidden && away !== true)) return;
  // what the run was: a page / line redo ends without the "done" toast; a whole run ends with one
  // (had = the state the last full read saw; an event may have put a newer one into MG.job already, for the head)
  const had = MG.knownState ?? MG.job.state, hadLater = MG.knownLater, hadRedo = (MG.job.redo || []).length > 0, hadFin = MG.job.finished || 0;
  const id = MG.job.id, gen = mgOpenGen, no = ++mgAsked, spoke = MG.job.options?.src, was = MG.job, heard = MGN.ev[id];
  let fresh;
  try { fresh = await mgFetch(id, true); } catch (e) { return false; }
  await pressEnd();   // (web/app.js)
  // an answer that comes late is dropped: another project is open by now (or none), this one was opened anew since, or a
  // newer refresh is drawn already. It would bring the old project, or the page as it was, back on the screen
  if (MG.job?.id !== id || gen !== mgOpenGen || no < mgSeen) return;
  const gone = mgFollow(fresh);
  mgSeen = no; MG.job = fresh; MG.knownState = MG.job.state;
  // your own PC: the live line spoke while this answer was on its way, and what it said of the work is newer (as in
  // mgNowSync): several pages made again would else say "Done" once more after "Waiting in line"
  const said = MGN.ev[id] !== heard && MGN.ev[id]; if (said) Object.assign(MG.job, said.d);
  MG.knownLater = prLater(MG.job) && (hadRedo || hadLater === "quiet" ? "quiet" : true);   // (quiet: a page made again, its end is no message)
  if (spoke !== MG.job.options?.src) MG.rtl = MGR.rtl = !!MG.job.reader?.rtl;   // 🈯 changed to the language of its pages: they turn as that one's do
  // The page in force, clamped to the pages the fresh detail has — read AFTER the await, not saved before it: the person
  // may have turned the page (a jump, the left-out list, a page button) while the answer was on its way, and that choice
  // must survive the refresh instead of being snapped back to where the refresh started.
  MG.page = Math.min(MG.page, Math.max(0, MG.job.pages.length - 1));
  mgRowSync();
  const trAt = mgViewEnds(had);
  const backBefore = MG_BACK.n || 0;
  mgSentSync();
  kpSync();
  if (mgActive(had) !== mgActive(MG.job.state)) mgNowSyncSoon(0);   // started / ended: the queue changed
  mgRenderJobs();
  // (a failed edit coming back draws the page, so its lines return to the list, beside what was changed there since)
  const back = (MG_BACK.n || 0) > backBefore && (!MG.dirty.has(MG.page) || MG_BACK.has(MG.job.id + "|" + mgCur()?.name));
  // (a text box being dragged or drawn is not taken from under the hand: the page is drawn when it is let go, mgShowNew)
  const drag = (typeof FR !== "undefined" && FR.drag) || (typeof MS !== "undefined" && MS.drag);
  // (nor is a page drawn anew for the better letters its signs got: web/signs_later.js)
  // (the open page is gone: what is on the screen, a box under the hand too, is not the page's in its place)
  if (MGR.open || (!gone && ((MG.dirty.has(MG.page) && !back) || drag || (!back && sgQuiet(was))))) { mgRenderHead(); mgRenderNo(); window.histRender?.(); window.mgShowNew?.(); } else mgRender();
  trAt?.();
  mgrSync();
  mgPollOn();   // (begun elsewhere, by an agent or in another tab)
  if (!mgJobActive(MG.job)) {
    if (!mgSentFor(MG.job.id) && !sgWorks(MG.job)) { clearInterval(MG.poll); MG.poll = null; }
    // one toast per finished run: several refreshes can be on their way at once (events + the 4 s poll), so the run's own end
    // time is the key; a 💾 Apply that letters one page sets no new end time
    const key = MG.job.id + "|" + MG.job.finished, name = mgName(MG.job), over = tLater(t, "toast.done", { title: name });
    if (mgActive(had) && MG.job.state === "done" && MG.job.finished && MG.job.finished !== hadFin && !hadRedo && MG.doneToast !== key) {
      MG.doneToast = key; toast(MG.knownLater ? () => `${name} · ${t("prog.read")}` : over);
    } else if (hadLater === true && !MG.knownLater && MG.job.state === "done" && !MG.saidLater) { MG.saidLater = true; toast(over); }   // (the signs have their better letters now; once, as above)
    if (MG.knownLater) MG.saidLater = false;
    if (said && no === mgAsked) mgRefresh();   // (ended while the answer was on its way: its pages can be older than the end)
  }
}
function mgCur() { return MG.job?.pages?.[MG.page]; }
// a failure that the same project would meet again on ▶ Continue (the server's fixed sentences, in English)
const mgRetryUseless = (err) => /pages is more than \d+; split the project|gives more than \d+ pages; split the project|^links are switched off|^these pages need the vlm reader|^could not read the files: |^the upload did not finish in time/.test(String(err || ""));
const mgPath = (kind, p) => `/api/projects/${encodeURIComponent(MG.job.id)}/file/${kind}/${encodeURIComponent(kind === "src" ? p.src : p.name + ".png")}?v=${p.v || 0}`;
function mgUrl(kind, p) {
  const path = mgPath(kind, p);
  // the cloud: opened in the page, shown from memory (cloud.js); a server with an access key: fetched with the header,
  // shown from memory (access.js); else the plain address
  return inCloud() ? cloudPicUrl(path) : accessOn() ? accessPicUrl(path) : apiUrl(path);
}
// a picture fetched ahead (the reader's next and previous page), so turning is instant
function mgPreload(kind, p) {
  if (inCloud()) cloudPicAhead(mgPath(kind, p));
  else if (accessOn()) accessPicLoad(mgPath(kind, p)).catch(() => {});
  else new Image().src = mgUrl(kind, p);
}
function mgRenderHead() {
  const j = MG.job;
  if (!MG.renaming) $("#mg-title-view").textContent = mgName(j);
  if (!MG.linking) mgRenderSource(j);
  $("#mg-pair").textContent = `${langNative(mgSrc())} → ${langNative(mgDst())}`;
  const tm = j.timings || {};
  const tt = ["download", "read", "erase", "translate", "letter"].filter((k) => tm[k]).map((k) => t("took." + k, { t: fmtTook(tm[k]) })).join(" · ");
  const cut = mgUploadCut(j), err = mgErrText(j);
  $("#mg-state").innerHTML = `${esc(mgStatusLine(j))}${prNote(j) && mgActive(j.state) && !cut ? ` <small>${esc(t("view.noteParen", { note: prNote(j) }).trim())}</small>` : ""}` +
    (err ? `<div class="mg-j-err">${esc(err)}</div>` : "") +
    (sgWorks(j) ? `<div class="mg-times">${esc(t("prog.signs"))}</div>` : "") +   // (web/signs_later.js)
    (inCloud() ? cloudKeepHead(j) : "");
  $("#mg-src-times").textContent = tt + (tt && tm.total ? ` · ${t("view.total", { t: fmtTook(tm.total) })}` : ""); $("#mg-src-times").hidden = !tt;   // (behind the arrow "Source")
  // (nor while it asks for its page language: the answer comes first)
  const active = mgJobActive(j), useless = cut || (inCloud() ? cloudUseless(j) && !active : j.state === "failed" && mgRetryUseless(j.error)) || !!window.langqWaits?.(j);
  // ▶ Continue / 🈂 / 🔎 are not offered when trying again cannot change the error (too many pages, links off, the upload
  // cut off …); 🈂 / 🔎 not while the project is at work (they would be refused) nor without pages
  if (MG.applying) mgApplyWord();   // (waiting for the card, then lettering: web/lines.js)
  prTitle();
  $("#mg-stop").hidden = !(active || sgWorks(j)) || mgNoStop(); $("#mg-resume").hidden = active || j.state === "done" || j.state === "awaiting" || useless;   // (awaiting: nothing to run)
  $("#mg-retranslate").hidden = $("#mg-reread").hidden = useless || active || !j.pages.length;
  // the cloud refuses 🗑 while a project is at work (there is no ⏹ to stop it first): greyed with the reason
  const delWait = inCloud() && active;
  $("#mg-delete").disabled = delWait;
  $("#mg-delete").title = t(delWait ? "view.deleteBusy" : "view.deleteTitle");
  $("#mg-download").hidden = !j.pages.some((p) => p.done);
  $("#rd-save").hidden = $("#mg-download").hidden || !!j.sample;   // (a sample has nothing to take home)
  $("#mg-read-row").classList.toggle("three", !$("#rd-save").hidden);
  // 🙈 Hide this page / Delete this page for good (the open page; mgPageAct): refused while the project is at work, so
  // greyed with the reason; Delete also when it is the project's only page (a project keeps one: delete the project).
  // In the cloud also while the project is not wholly lettered (the service answers not_finished until ▶ Continue).
  const pageWait = active || mgUploadCut(j), only = j.pages.length + mgHiddenOf(j).length <= 1, unfinished = mgCloudUnfinished(j);
  $("#mg-hide").hidden = $("#mg-page-delete").hidden = !mgCur();
  $("#mg-hide").disabled = pageWait || unfinished;
  $("#mg-hide").title = t(pageWait ? "looks.anywayWait" : unfinished ? "code.not_finished" : "pgact.hideTitle");
  $("#mg-page-delete").disabled = pageWait || unfinished || only;
  $("#mg-page-delete").title = t(pageWait ? "looks.anywayWait" : unfinished ? "code.not_finished" : only ? "pgact.lastPage" : "pgact.deleteTitle");
  mgHiddenRender();
  lnApplySet();   // 💾 Apply: greyed with the reason while a run has the project (web/lines.js)
  // the cloud has no server-side .cbz: cloud.js zips the pictures in the page when the link is clicked; with an access
  // key, access.js opens the download with a one-time ticket instead of this plain address. "link=1": a download the
  // page's link opened waits its turn on a busy server (a link cannot show a "busy" answer; WebKit sends no
  // Sec-Fetch-Mode for it)
  $("#mg-download").href = inCloud() ? "#" : apiUrl(`/api/projects/${encodeURIComponent(j.id)}/download?link=1`);
  mgLooksRender();
  window.exRender?.();   // Export (web/exports.js): shown as the .cbz is
  window.pfRender?.();   // Save to continue later (web/projfile.js), where it is switched on
  window.langqRender?.(); // 🈯 the question on the page language (web/lang_ask.js)
  window.whoRender?.();   // 🤖 / ✍ who translates: waiting lines, page grid, style note (web/who.js)
  if (inCloud()) cloudKeepPaint();
}
// 👀 the comic check (transapp/looks.py; job.json's `looks`): the pages skip_plain left out of the run, name -> {i, kind}.
// A page asked back ("translate it anyway": a redo in job.redo, the run not there yet) is no longer one; a record judged
// on another number of pages (pages added, a strip cut) says nothing about these pages.
function mgLeftOut(j = MG.job) {
  const lk = j?.looks, out = new Map(), hid = mgHiddenOf(j);
  if (!lk || !Array.isArray(lk.skipped) || !lk.skipped.length || !Array.isArray(j.pages)) return out;
  // the record counts every page of the folder, hidden ones too (a hide does not rewrite it): its page numbers are places
  // among all of them; `i` is the page's place among the pages shown (the page buttons go there)
  if (lk.n != null && Number(lk.n) !== j.pages.length + hid.length) return out;
  const back = new Set((j.redo || []).filter((r) => r && (r.what === "translate" || r.what === "read")).map((r) => r.page));
  const kinds = new Map((Array.isArray(lk.left_out) ? lk.left_out : []).filter((x) => x && x.page).map((x) => [x.page, x.kind]));
  const taken = new Set(hid.map((h) => h.at));
  let k = 0;
  j.pages.forEach((p, i) => {
    while (taken.has(k)) k++;
    const place = k++;
    if (!p || !lk.skipped.includes(p.name) || back.has(p.name)) return;
    const kind = kinds.get(p.name) ?? lk.pages?.[String(place + 1)];
    out.set(p.name, { i, kind: kind === "blank" || kind === "text" ? kind : "" });
  });
  return out;
}
const mgLeftSay = (x) => (x.kind ? t("looks.mark", { kind: t("looks.kind." + x.kind) }) : t("looks.markAny"));
const MG_LEFT_SHOWN = 12;   // page buttons in the project's list of left-out pages; the rest as "+N"
// the project's verdict (a calm note, not a pop-up) and the left-out pages: the list under the head, the mark over the page
function mgLooksRender() {
  const j = MG.job, box = $("#mg-looks"), mark = $("#mg-left");
  if (!box || !mark) return;
  const lk = j?.looks || {}, left = mgLeftOut(j), doc = lk.verdict === "document";
  box.hidden = !j || (!doc && !left.size);
  if (!box.hidden) {
    // what was found, that it runs all the same, and what can be done: the switch (on = it was used; off = add the
    // project again with it on: there is no option to change on a project; the hosted service has no such switch)
    const say = doc ? [t("looks.doc"), lk.skip ? t("looks.docOn") : inCloud() ? "" : t("looks.docOff")].filter(Boolean).join(" ") : "";
    $("#mg-looks-text").textContent = say; $("#mg-looks-text").hidden = !say;
    const items = [...left.values()], list = $("#mg-looks-left");
    list.hidden = !items.length;
    // the first 12 drawn, the rest as "+N"; when the page on screen is one of the rest, its own button takes the 12th
    // place, so the list always says where the person is (aria-current) instead of only how many are left over
    const cut = items.findIndex((x) => x.i === MG.page);
    const shown = cut >= MG_LEFT_SHOWN ? [...items.slice(0, MG_LEFT_SHOWN - 1), items[cut]] : items.slice(0, MG_LEFT_SHOWN);
    const hidden = items.length - shown.length;
    list.innerHTML = !items.length ? "" : `<span>${esc(t("looks.left"))}</span>` + shown.map((x) =>
      `<button type="button" class="link" data-left="${x.i}"${x.i === MG.page ? ' aria-current="true"' : ""}>${esc(x.kind ? t("looks.pageKind", { n: x.i + 1, kind: t("looks.kind." + x.kind) }) : t("now.page", { n: x.i + 1 }))}</button>`).join("")
      + (hidden > 0 ? `<span>+${hidden}</span>` : "");
    list.querySelectorAll("[data-left]").forEach((b) => { b.onclick = () => mgGo(+b.dataset.left - MG.page); });
  }
  const p = mgCur(), x = p && left.get(p.name);
  mark.hidden = !x;
  if (x) { $("#mg-left-text").textContent = mgLeftSay(x); mgLeftButton($("#mg-left-go"), p.name); }
}
// "translate it anyway": the page back into the run as a page redo (POST …/redo {page, what: "translate"}; the cloud: its
// redo task); the run then reads, erases, translates and letters it (jobs.py _ask_again). Refused while the project is at
// work, like the page menu's re-translate, so the button waits with the reason.
// one redo in flight per page: a fast second click (or a held Enter) must not send the same page twice. The server keeps
// one entry (`_redo` drops the page from the list before appending), so the second request is only noise: a wasted
// request and a second toast.
const MG_LEFT_BUSY = new Set();
function mgLeftButton(b, name) {
  const busy = mgJobActive(MG.job) || MG_LEFT_BUSY.has(name);
  b.textContent = t("looks.anyway");
  b.disabled = busy;
  b.title = t(busy ? "looks.anywayWait" : "looks.anywayTitle");
  b.onclick = () => mgLeftAnyway(name);
}
async function mgLeftAnyway(name) {
  if (!MG.job || mgJobActive(MG.job) || MG_LEFT_BUSY.has(name)) return;
  MG_LEFT_BUSY.add(name);
  const inReader = MGR.open;
  // off before the request, not after the answer: both marks (the project's and Reader mode's) go off at once
  for (const sel of ["#mg-left-go", "#mgr-left-go"]) {
    const b = $(sel);
    if (b) { b.disabled = true; b.title = t("looks.anywayWait"); }
  }
  try { await mgAction("redo", { page: name, what: "translate" }); }
  finally {
    MG_LEFT_BUSY.delete(name);
    // a refusal leaves the page left out: the button comes back, unless the project is at work (mgLeftButton says so)
    if (MG.job) { mgLooksRender(); if (MGR.open) mgrLeftRender(); }
  }
  if (inReader && MGR.open) { mgrLeftRender(); if ($("#mgr-left").hidden) $("#mg-reader").focus(); }
}
// 🙈 the open page's own actions (the ⋯ menu) and "Show again" (the project's list of hidden pages): POST
// /api/projects/{id}/pages/{page}/hide | show, and …/delete {confirm: true} after the person said yes (it cannot be undone).
// Every one of them moves the pages' places (the viewer counts the pages shown), so unsaved edits are asked about first and
// then let go; the project is read again afterwards. One request in flight per page (a double click sends nothing more).
// In the cloud each is an edit task sealed to the GPU job (cloud.js cloudPageAct): sent, the project is at work until it ends.
const MG_PAGE_BUSY = new Set();
// the service takes no edit task of a project that is not wholly lettered (a hidden page counts as lettered)
// (one that asks for its page language takes it too: web/lang_ask.js)
const mgCloudUnfinished = (j) => inCloud() && Number(j?.n_pages) > 0 && Number(j?.n_done) < Number(j?.n_pages)
  && !window.langqWaits?.(j);
async function mgPageAct(name, what) {
  if (!MG.job || !name || mgJobActive(MG.job) || MG_PAGE_BUSY.has(name)) return;
  const say = { page: mgPageName(name) };
  if (what === "delete" && !confirm(t("pgact.confirmDelete", say))) return;
  // (a hidden page's changes could not be applied: asked first, then they go; other pages' are kept by name: web/collect.js)
  const lost = what === "hide" && MG.dirty.has(MG.job.pages.findIndex((p) => p?.name === name)), here = mgCur()?.name === name;
  if (lost && !confirm(t("confirm.leave"))) return;
  const asked = lost ? kpList(kpNow(name)) : [], no = kpNums([MG.job.pages.findIndex((p) => p?.name === name)]);
  const keep = !MG.dirty.size || (kpOn() && kpLeave());
  if (!keep && !(lost && here) && !confirm(t("confirm.leave"))) return;
  const id = MG.job.id;
  MG_PAGE_BUSY.add(name); mgHiddenRender();
  let done = false;
  try {
    if (inCloud()) await cloudPageAct(id, name, what);
    else await postJSON(`/api/projects/${encodeURIComponent(id)}/pages/${encodeURIComponent(name)}/${what}`, what === "delete" ? { confirm: true } : {});
    done = true;
  } catch (e) {
    // the server's codes (CONTRACT §5): last_page, busy and (the cloud) not_finished in the page's words, anything else as it came
    const code = e.body?.code;
    if (!e.stale) toast(() => (code === "last_page" ? t("pgact.lastPage") : code === "not_finished" ? t("code.not_finished")
      : code === "busy" || e.status === 409 ? t("looks.anywayWait") : t("pgact.fail", { msg: inCloud() ? cryptText(e) : e.message })), true, 8000);
  } finally { MG_PAGE_BUSY.delete(name); }
  // (what is in the open page's fields by now, typed while the answer was on its way too, is kept once more; only what the
  // question was about goes: lines of the hidden page changed after the yes stay with it, as those of a page hidden
  // elsewhere. Another project is open by now: its changes are not touched)
  const since = done && lost && kpOn() && MG.job?.id === id ? kpSince(name, asked) : null;
  if (done && MG.job?.id === id && (!keep || kpLeave())) MG.dirty.clear();
  if (done && (what === "delete" || lost)) kpDrop(id, name);
  if (since) { if (mgCur()?.name === name) mgRender(); kpKeep(since); }   // (the hosted service: the page is there a moment longer, its fields without what went)
  if (!MG.job || MG.job.id !== id) return;
  await mgLoad(); await mgOpen(id, true);
  if (!done) return;
  // shown again: the viewer goes to it; hidden or deleted: the page after it takes its place
  if (what === "show" && MG.job?.id === id) { const i = MG.job.pages.findIndex((p) => p?.name === name); if (i >= 0 && kpLeave()) { MG.page = i; mgRender(); } }
  toast(tLater(t, what === "hide" ? "pgact.didHide" : what === "show" ? "pgact.didShow" : "pgact.didDelete", say), false, 7000);
  // (the hosted service hides it a moment later: mgFollow says it then)
  if (what === "hide" && MG.job?.id === id && MG_BACK.has(kpKey(id, name)) && mgHiddenOf(MG.job).some((p) => p.name === name)) toast(() => lnT("hid", { pages: no }), true, 12000);
}
// the project's hidden pages: "Hidden pages (n):" and each page with its "Show again" (none: the list is not drawn)
function mgHiddenRender() {
  const j = MG.job, box = $("#mg-hidden"), list = $("#mg-hidden-list");
  if (!box || !list) return;
  const hid = mgHiddenOf(j);
  box.hidden = !hid.length;
  list.replaceChildren();
  if (!hid.length) return;
  $("#mg-hidden-head").textContent = t("pgact.hidden", { n: hid.length });
  const wait = mgJobActive(j) || mgUploadCut(j), unfinished = mgCloudUnfinished(j);
  for (const p of hid) {
    const li = document.createElement("li"), name = document.createElement("span"), b = document.createElement("button");
    name.textContent = mgPageName(p.name);
    b.type = "button"; b.className = "ghost sm"; b.dataset.show = p.name;
    b.textContent = t("pgact.show");
    b.disabled = wait || unfinished || MG_PAGE_BUSY.has(p.name);
    b.title = wait ? t("looks.anywayWait") : unfinished ? t("code.not_finished") : t("pgact.showTitle", { page: mgPageName(p.name) });
    b.onclick = () => mgPageAct(p.name, "show");
    li.append(name, b); list.append(li);
  }
}
// a project name's cap (web/namecap.js, the server's rule): the refusal's words for a typed name past it, else null
function mgNameTooLong(s) {
  return NameCap.fits(NameCap.clean(s)) ? null : t("srv.nameLong", { max: NameCap.UNITS, half: NameCap.UNITS / 2 });
}
// the room a typed name leaves, under its box as the person types ("12 left", "3 too many"); an empty box shows nothing
function mgNameRoom(inp, out, always) {
  const r = NameCap.room(inp.value), show = always || !!inp.value.trim();
  out.hidden = !show;
  if (show) out.textContent = r >= 0 ? t("name.left", { n: r }) : t("name.over", { n: -r });
  out.classList.toggle("over", r < 0);
  if (r < 0) inp.setAttribute("aria-invalid", "true"); else inp.removeAttribute("aria-invalid");
}
// 🏷 rename a project: the name in the viewer head becomes a text box; Enter or leaving it saves, Esc cancels. A name past
// the cap is refused and the box keeps what was typed.
function mgRenameStart() {
  if (!MG.job || MG.renaming) return;
  MG.renaming = true;
  const inp = $("#mg-title-input");
  inp.value = MG.job.title || ""; inp.hidden = false; $("#mg-title-view").hidden = true; $("#mg-rename").hidden = true;
  mgNameRoom(inp, $("#mg-title-room"), true);
  inp.focus(); inp.select();
}
function mgRenameEnd() {
  MG.renaming = false;
  $("#mg-title-input").hidden = true; $("#mg-title-room").hidden = true; $("#mg-title-view").hidden = false; $("#mg-rename").hidden = false;
  if (MG.job) $("#mg-title-view").textContent = mgName(MG.job);
}
async function mgRenameSave(fromBlur) {
  if (!MG.renaming || !MG.job) return;
  const title = NameCap.clean($("#mg-title-input").value);
  if (!title) { toast(tLater(t, "toast.nameEmpty"), true); $("#mg-title-input").focus(); return; }
  const long = mgNameTooLong(title);
  if (long) { toast(long, true, 7000); if (fromBlur !== true) $("#mg-title-input").focus(); return; }
  if (title === MG.job.title) { mgRenameEnd(); return; }
  const id = MG.job.id;
  try {
    const r = inCloud() ? await cloudRename(id, title) : await postJSON(`/api/projects/${encodeURIComponent(id)}/rename`, { title });
    if (MG.job?.id === id) MG.job.title = r.title;
    const i = MG.jobs.findIndex((j) => j.id === id); if (i >= 0) MG.jobs[i].title = r.title;
    mgRenameEnd(); mgRenderJobs(); toast(tLater(t, "toast.renamed", { title: r.title }));
  } catch (e) {
    toast(tLater(t, "toast.renameFail", { msg: e.message }), true);
    // the server's cap refusal (a rule changed under an old page): the box stays open with what was typed
    if (e.message !== t("srv.nameLong", { max: NameCap.UNITS, half: NameCap.UNITS / 2 })) mgRenameEnd();
  }
}

// 🔗 Source (every project shows the link it came from; links are long, so hidden by default and expanded
// by a click, each with its own 📋 Copy). Readable link (%-codes decoded); it opens in a new tab without telling the site
// where the click came from; ✎ adds / changes / removes links (Enter saves, Esc cancels). Folded again for each project.
const mgLinkText = (u) => {
  let s = u; try { s = decodeURI(u); } catch (e) { /* keep as is */ }
  return s.replace(/^https?:\/\/(www\.)?/, "");
};
const mgHost = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return t("src.link"); } };
function mgRenderSource(j) {
  const urls = j.urls || [], ups = (j.uploads || []).length;
  if (MG.sourceFor !== j.id) { MG.sourceFor = j.id; MG.sourceOpen = false; }   // a newly opened project starts folded
  const hosts = [...new Set(urls.map(mgHost))];
  const upText = t(ups === 1 ? "src.upOne" : "src.upMany", { n: ups });
  const sum = urls.length ? (urls.length > 1 ? t("src.nLinks", { hosts: hosts.join(", "), n: urls.length }) : hosts.join(", "))
    : ups ? upText : t("src.none");
  const tg = $("#mg-source-toggle");
  tg.innerHTML = icoSvg(MG.sourceOpen ? "chev-down" : "chev-right") + esc(t("src.toggle", { sum, arrow: "" }).trim());
  tg.setAttribute("aria-expanded", MG.sourceOpen ? "true" : "false");
  $("#mg-source-box").hidden = !MG.sourceOpen;
  const links = urls.map((u, i) => `<div class="mg-link"><a href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${esc(t("src.open"))}">${esc(mgLinkText(u))}</a>` +
    `<button class="ghost sm" data-copy-link="${i}" title="${esc(t("src.copyTitle"))}">${esc(t("src.copy"))}</button></div>`).join("");
  const up = ups ? `<div class="mg-source-up" title="${esc((j.uploads || []).slice(0, 12).join(", "))}${ups > 12 ? ", …" : ""}">${esc(upText)}</div>` : "";
  $("#mg-source").innerHTML = links + up || `<div class="mg-source-none">${esc(t("src.noneLong"))}</div>`;
  btnText($("#mg-links-edit"), t(urls.length ? "src.edit" : "src.add"));
  if (inCloud()) $("#mg-links-edit").hidden = APP.info?.features?.links === false;   // the cloud takes files only
}
function mgSourceToggle() {
  if (!MG.job) return;
  if (MG.linking) mgLinksEnd();
  MG.sourceOpen = !MG.sourceOpen; mgRenderSource(MG.job);
}
function mgLinksStart() {
  if (!MG.job || MG.linking) return;
  MG.linking = true;
  const inp = $("#mg-links-input");
  inp.value = (MG.job.urls || []).join(" ");
  inp.hidden = false; $("#mg-source").hidden = true; $("#mg-links-edit").hidden = true;
  inp.focus(); inp.select();
}
function mgLinksEnd() {
  MG.linking = false;
  $("#mg-links-input").hidden = true; $("#mg-source").hidden = false; $("#mg-links-edit").hidden = false;
  if (MG.job) mgRenderSource(MG.job);
}
async function mgLinksSave() {
  if (!MG.linking || !MG.job) return;
  const urls = $("#mg-links-input").value.split(/\s+/).filter(Boolean);
  const bad = urls.find((u) => !/^https?:\/\/\S+$/.test(u));
  if (bad) { toast(tLater(t, "toast.badLink", { url: bad }), true); $("#mg-links-input").focus(); return; }
  if (urls.join(" ") === (MG.job.urls || []).join(" ")) { mgLinksEnd(); return; }
  const id = MG.job.id;
  try {
    const r = await postJSON(`/api/projects/${encodeURIComponent(id)}/links`, { urls });
    if (MG.job?.id === id) MG.job.urls = r.urls;
    const i = MG.jobs.findIndex((j) => j.id === id); if (i >= 0) MG.jobs[i].urls = r.urls;
    mgLinksEnd(); toast(tLater(t, r.urls.length ? "toast.linkSaved" : "toast.linkRemoved"));
  } catch (e) { toast(tLater(t, "toast.linkFail", { msg: e.message }), true); mgLinksEnd(); }
}

/** The open page's number, and which way there is a page to turn to. */
function mgRenderNo() {
  const n = MG.job.pages.length, first = MG.page <= 0, last = MG.page >= n - 1;
  $("#mg-pageno").textContent = n ? `${MG.page + 1} / ${n}` : "–";
  $("#mg-prev").disabled = MG.rtl ? last : first; $("#mg-next").disabled = MG.rtl ? first : last;
}
/** The open page is about to be drawn anew (Apply, Undo, Redo, a project read again): its pictures on the screen, so that it is never
 * white in between. -> [{side, im: the <img>, over: the moved or resized letters shown over it, or an old picture still standing}] */
function mgPicsHeld(p) {
  if (MG.picOf !== MG.job.id + "|" + p.name) return [];
  return $$("#mg-stage .mg-imgwrap").map((w) => {
    const last = w.querySelector(":scope > .pic-last"), im = last ? last.firstElementChild : w.querySelector(":scope > img");
    return { side: w.closest(".mg-orig") ? ".mg-orig" : ".mg-tr", im, over: last || w.querySelector(":scope > .mv-show") };
  }).filter((h) => h.im?.complete && h.im.naturalWidth > 1);
}
/** … and drawn: the same picture stays as it is. A new one loads unseen in its own place, and the old one goes when that is there (or
 * cannot be had: the page shows it as any picture that does not load). */
async function mgPicKeep({ side, im, over }, p) {
  const now = $(`#mg-stage ${side} .mg-imgwrap > img`); if (!now) return;   // (another view)
  if (im.getAttribute("src") === now.getAttribute("src")) { im.alt = now.alt; if (now.dataset.dr) im.dataset.dr = now.dataset.dr; now.replaceWith(im); return; }
  let last = over?.classList.contains("pic-last") ? over : null;
  if (!last) {
    last = document.createElement("div"); last.className = "pic-last"; last.setAttribute("aria-hidden", "true");
    im.removeAttribute("data-dr"); last.append(im);
    if (over) { over.className = "mv-last"; last.append(over); }
  }
  now.classList.add("pic-next"); now.after(last);
  const path = mgPath(side === ".mg-orig" ? "src" : "out", p);
  try {
    if (inCloud()) await cloudPicLoad(path); else if (accessOn()) await accessPicLoad(path);
    // (its load first: Firefox's decode() answers for the blank it still shows)
    while (!now.complete) await new Promise((ok) => { now.addEventListener("load", ok, { once: true }); now.addEventListener("error", ok, { once: true }); });
    await now.decode();
  } catch (e) { /* (said by whoever loads it) */ }
  now.classList.remove("pic-next"); if (last.parentElement === now.parentElement) last.remove();   // (not when the page was drawn once more meanwhile)
}
function mgRender() {
  const j = MG.job;
  $("#mg-viewer").hidden = !j; $("#mg-noview").hidden = !!j;
  if (!j) { prTitle(); return; }
  if (!MGR.open) mgpKeep(MG.page);   // (Reader mode turns its own pages: web/reader.js)
  mgRenderHead();
  const p = mgCur();
  // #mg-prev / #mg-next = the left / right button; right to left (manga, the default): the left one goes to the next page
  btnText($("#mg-prev"), t(MG.rtl ? "nav.leftNext" : "nav.leftPrev")); btnText($("#mg-next"), t(MG.rtl ? "nav.rightPrev" : "nav.rightNext"));
  mgRenderNo();
  // the button changes only the page turning; the bubble order was set when the project was added
  btnText($("#mg-dir"), t(MG.rtl ? "turn.rtl" : "turn.ltr")); $("#mg-dir").classList.toggle("on", MG.rtl);
  // both views named by their language, as in the reader
  $$("#mg-view button").forEach((b) => { if (b.dataset.v === "src") b.textContent = langName(mgSrc()); else if (b.dataset.v === "tr") b.textContent = langName(mgDst()); });
  $$("#mg-view button").forEach((b) => b.classList.toggle("on", b.dataset.v === MG.view));
  const stage = $("#mg-stage");
  stage.className = "mg-stage v-" + MG.view;
  // no pages (yet): no page buttons and no lines list; the cloud downloads nothing, it gets ready
  $("#mg-viewer .mg-bar").hidden = $("#mg-viewer .mg-edit").hidden = $("#mg-read-row").hidden = !p;
  if (!p) {
    const why = mgJobActive(j) ? (inCloud() ? "view.noPagesPrep" : "view.noPagesDl") : "view.noPages";   // (a cut-off upload: its head says why)
    stage.innerHTML = j.lock ? "" : `<div class="mg-empty">${esc(t(why))}</div>`;   // (one that does not open here has pages: its head says what to do)
    $("#mg-units").innerHTML = ""; window.histRender?.(); window.rdRender?.(); return;
  }
  const orig = `<figure class="mg-fig mg-orig"><div class="mg-imgwrap"><img src="${mgUrl("src", p)}" alt="${esc(t("view.altSrc"))}">${mgBoxes(p)}</div><figcaption>${esc(t("view.capOrig", { lang: langName(mgSrc()) }))}</figcaption></figure>`;
  // (relettering: the page's lines were changed by a find and replace or a name change and it is not lettered again yet)
  const relet = p.relettering ? ` <span class="mg-pend mg-relet">${esc(t("unit.relettering"))}</span>` : "";
  const tr = p.done ? `<figure class="mg-fig mg-tr"><div class="mg-imgwrap"><img src="${mgUrl("out", p)}" alt="${esc(t("view.altTr"))}" data-dr="${esc(p.name)}">${mgBoxes(p)}</div><figcaption>${esc(langName(mgDst()))}${relet}</figcaption></figure>`
    : `<figure class="mg-fig mg-tr"><div class="mg-wait">${esc(t(mgPageWhy(j)))}</div><figcaption>${esc(langName(mgDst()))}</figcaption></figure>`;
  const held = mgPicsHeld(p);
  // side by side: always the original on the left (first on a phone), the translation on the right, in every page language
  // and both reading directions (the reading direction only turns the pages)
  stage.innerHTML = MG.view === "src" ? orig : MG.view === "tr" ? tr : orig + tr;
  MG.picOf = j.id + "|" + p.name;
  held.forEach((h) => mgPicKeep(h, p));
  mgImgClicks();
  mgRenderUnits();
  mgBackApply();
  window.frRender?.();   // ▭ the frame editor over the pictures (web/frames.js)
  window.drRender?.();   // 🎨 the drawing editor's button and the drawing over the translated page (web/draw.js)
  window.histRender?.();   // ↶ ↷ 🕘 the page's undo / redo history (web/history.js)
  window.rdRender?.();   // the boxes as buttons (✎ Edit mode) and the line card (web/reader.js)
}
// a click on a page opens the 📖 reader on that side: the original → the original view, the translated page → the translation
// (for this opening; the saved view stays). In ✎ Edit mode a click on the page chooses a line instead; on a touch screen
// a tap on the page's outer quarter turns the page (web/reader.js rdTap).
function mgImgClicks() {
  $$("#mg-stage .mg-imgwrap > img").forEach((im) => {
    im.onclick = MG.boxes ? null : (e) => { if (window.rdTap?.(e, im)) return; mgrOpen(im.closest(".mg-orig") ? "src" : im.closest(".mg-tr") ? "tr" : null); };
  });
}

// after: what to do once the page has turned, when ✎ Edit mode asks first (its own question, answered later: web/reader.js
// edTurnAsk); a turn that needs no question happens at once, and the caller goes on by itself
function mgGo(d, after) {
  if (!MG.job || !mgLeave(() => { mgGo(d); after?.(); })) return;
  MG.page = Math.max(0, Math.min(MG.job.pages.length - 1, MG.page + d)); mgRender();
}
/** The open page is about to be left for another. Its changes are kept for the one Apply (web/collect.js kpLeave): true.
 * Where they cannot be, ✎ Edit mode's question comes first (`go` is called after its answer), or the browser's: false =
 * stay for now. While an Apply of several pages is on its way to the hosted service the turn waits for it. */
function mgLeave(go) {
  const run = MG.applyRun?.many && !kpGone(MG.applyRun);
  if (!run && kpLeave()) { if (MG.applyRun) window.edStay?.(); return true; }
  if ((MG.boxes || run) && typeof edTurnAsk === "function") { edTurnAsk(go); return false; }
  if (!confirm(t("confirm.leave"))) return false;
  MG.dirty.delete(MG.page);
  return true;
}
async function mgAction(action, body = {}, confirmMsg = "", clear = null) {
  if (!MG.job) return;
  const id = MG.job.id, same = JSON.stringify([id, action, body]);   // (another project can be open by the time the answer comes: its changes are not touched)
  if (MG.acts?.has(same) || (confirmMsg && !confirm(confirmMsg))) return;   // (pressed again before the answer: one task)
  (MG.acts ||= new Set()).add(same);
  const page = action === "redo" && body.page ? mgPageName(body.page) : "";
  try {
    // the cloud: ▶ Continue and a page redo are tasks, sealed to the GPU job (what they ask is inside the envelope)
    if (inCloud() && (action === "resume" || action === "redo")) await cloudTask(MG.job.id, action, action === "redo" ? body : {}, null, clear);
    else await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/${action}`, body);
    if (action === "delete") {
      kpDrop(id);
      // (another one was chosen meanwhile: it is on the screen, or on its way there, and stays or comes)
      if (mgComing?.id === id) { mgOpenGen++; mgComing = null; }   // (it was being read again: it does not come back)
      if (MG.job?.id === id) { MG.job = null; MG.dirty.clear(); if (mgComing) mgComing.again = true; }
      await mgLoad();
      if (!MG.job && !mgComing) { if (MG.jobs.length) await mgOpen(mgOrdered()[0].id); else mgRender(); }
      return;
    }
    // (its question said the page's changed lines are replaced: they are not kept over the page as it comes back)
    if (action === "redo") (body.pages || [body.page]).forEach((n) => kpDrop(id, n));
    if (action === "redo" && MG.job?.id === id && (body.pages || [body.page]).includes(mgCur()?.name)) {
      MG.drawn = null;
      if (!window.frAny?.() && !(typeof drDirty === "function" && drDirty())) MG.dirty.delete(MG.page);
    }
    await mgLoad(); if (MG.job?.id === id) await mgOpen(id, true);
    if (action === "resume") toast(tLater(t, "toast.resumed"), false, 5000);
    if (action === "redo" && body.page) {   // where the page stands in the line (⏳ Now shows it live, several pages too)
      const q = MG.info?.queue || [], pos = q.indexOf(id), run = MG.info?.current;
      const say = { page, n: pos + (run ? 1 : 0) };
      toast(tLater(t, run === id ? "redo.now" : pos > 0 || (pos === 0 && run) ? "redo.ahead" : "redo.starts", say), false, 7000);
    }
  } catch (e) { if (!e.stale && !e.cancelled) toast(() => (inCloud() ? cryptText(e) : e.message), true); }
  finally { MG.acts.delete(same); }
}
// 🈂 / 🔎 of the ⋯ menu: the box with the pages to tick (web/redo_pages.js); where it does not open, the open page alone.
// 🈂 on a page with nothing to translate: said, nothing is asked or sent
function mgRedo(what) {
  if (what === "translate" && window.rpNothing?.(mgCur())) { toast(tLater(t, "unit.noText")); return; }
  if (window.rpOpen?.(what)) return;
  mgAction("redo", { page: mgCur()?.name, what }, t(what === "read" ? "confirm.reread" : "confirm.retranslate"));
}

function mgWire() {
  $("#mg-go").onclick = mgStart;
  const dz = $("#mg-drop"), inp = $("#mg-file");
  dz.onclick = () => inp.click();
  dz.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inp.click(); } };   // keyboard
  $("#mg-now-fold").onclick = () => { MGN.open = !MGN.open; mgNowRender(); };
  inp.onchange = () => { mgAddFiles(inp.files); inp.value = ""; };
  dz.ondragover = (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.add("drag"); };
  dz.ondragleave = () => dz.classList.remove("drag");
  dz.ondrop = (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.remove("drag"); mgAddFiles(e.dataTransfer.files); };
  $("#mg-clear-files").onclick = () => { MG.files = []; mgRenderFiles(); };
  $("#mg-src").onchange = () => { mgFormLangs("src"); mgSaveForm(); };
  $("#mg-dst").onchange = () => { mgFormLangs("dst"); mgSaveForm(); };
  ["#mg-model", "#mg-sfx", "#mg-picture", "#mg-skip", "#mg-order"].forEach((s) => $(s).onchange = () => mgSaveForm());
  ["#mg-font", "#mg-direction", "#mg-caps", "#mg-honorifics", "#mg-size"].forEach((s) => $(s).onchange = () => mgSaveForm(true));
  $("#mg-prev").onclick = () => mgGo(MG.rtl ? 1 : -1); $("#mg-next").onclick = () => mgGo(MG.rtl ? -1 : 1);
  $("#mg-dir").onclick = () => { mgrSetDir(!MG.rtl, true); mgRender(); };
  // (a view switch draws the page again: the lines not applied yet stay, as in ✎ Edit mode they must)
  $$("#mg-view button").forEach((b) => b.onclick = () => { const keep = mgUnitsKeep(); MG.view = b.dataset.v; MG.viewHow = "hand"; mgRender(); mgUnitsBack(keep); });
  $("#mg-apply").onclick = mgApply;
  $("#mg-rename").onclick = mgRenameStart;
  $("#mg-title-view").ondblclick = mgRenameStart;
  const ti = $("#mg-title-input");
  ti.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); mgRenameSave(); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); mgRenameEnd(); } };
  ti.onblur = () => { if (MG.renaming) mgRenameSave(true); };
  ti.oninput = () => mgNameRoom(ti, $("#mg-title-room"), true);
  const nt = $("#mg-title");
  nt.oninput = () => mgNameRoom(nt, $("#mg-new-room"));
  $("#mg-links-edit").onclick = mgLinksStart;
  const li = $("#mg-links-input");
  li.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); mgLinksSave(); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); mgLinksEnd(); } };
  li.onblur = () => { if (MG.linking) mgLinksSave(); };
  $("#mg-source-toggle").onclick = mgSourceToggle;
  $("#mg-source").onclick = async (e) => {
    const b = e.target.closest("[data-copy-link]"); if (!b) return;
    const u = (MG.job?.urls || [])[+b.dataset.copyLink]; if (!u) return;
    try { await navigator.clipboard.writeText(u); toast(tLater(t, "toast.copied")); }
    catch (err) {   // no clipboard permission (e.g. not localhost): select the link text instead so Ctrl+C works
      const a = b.previousElementSibling; const r = document.createRange(); r.selectNodeContents(a);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r); toast(tLater(t, "toast.pressCopy"), true);
    }
  };
  $("#mg-retranslate").onclick = () => mgRedo("translate");
  $("#mg-reread").onclick = () => mgRedo("read");
  $("#mg-hide").onclick = () => mgPageAct(mgCur()?.name, "hide");
  $("#mg-page-delete").onclick = () => mgPageAct(mgCur()?.name, "delete");
  $("#mg-stop").onclick = () => mgAction("stop");
  $("#mg-resume").onclick = () => mgAction("resume");
  $("#mg-delete").onclick = () => mgAction("delete", {}, t("confirm.delete"));
  // unsaved lines or frames, pages still being uploaded: the browser asks before a reload, the back button or closing the tab
  // (page turns and other projects ask with confirm.leave)
  window.addEventListener("beforeunload", (e) => {
    if (kpLost() || [...MG_SENT.values()].some((s) => s.run) || MG.uploading != null || window.pfcOpening?.size) { e.preventDefault(); e.returnValue = ""; }
  });
  document.addEventListener("keydown", (e) => {
    if ($("#manga").hidden || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) return;
    if (e.ctrlKey || e.metaKey || MGR.open || OV.open || mgHiddenBehind()) return;   // (not behind ⚙: app.js OV; nor "Add a project")
    // 📖 the reader: Alt + R anywhere on this screen; a bare R only while the focus is in the open project (WCAG 2.1.4)
    const rKey = e.code === "KeyR" || e.key === "r" || e.key === "R";
    if (rKey && !e.shiftKey && MG.job?.pages.length && (e.altKey || (document.activeElement?.closest?.("#mg-viewer") && (typeof mgrSingleKeys !== "function" || mgrSingleKeys())))) { e.preventDefault(); mgrOpen(); return; }
    if (e.altKey || document.activeElement?.closest?.("#mg-units")) return;   // (in the lines table ← → do not turn the page)
    if (e.key === "ArrowRight") mgGo(MG.rtl ? -1 : 1); else if (e.key === "ArrowLeft") mgGo(MG.rtl ? 1 : -1);
  });
  // 🔍 Ctrl / ⌘ + F on an open project: the project's own finder (web/find.js findKey: false = not taken, e.g. its field
  // has the focus already, so a second press gives the browser's own find); also from a text field, whose selected
  // text it looks for. Not in the reader, behind a dialog or behind "Add a project".
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || (e.code !== "KeyF" && e.key !== "f" && e.key !== "F")) return;
    if ($("#manga").hidden || !MG.job || MGR.open || OV.open || mgHiddenBehind() || typeof window.findKey !== "function") return;
    if (window.findKey()) e.preventDefault();
  });
}
window.mgRenderJobs = mgRenderJobs;
// the open project is behind the "Add a project" screen (web/newproject.js): the page's keys leave it alone
function mgHiddenBehind() { return !!$(".mg-wrap")?.classList.contains("nc-on"); }
// The page forgets what it shows: nothing of it stays on the
// page before anything new shows: the open project, its pictures, the lines and their unsaved edits, the
// reader, the list, ⏳ Now, the form's files and name, and every timer that would ask for them again.
function mgWipe() {
  // (a line being edited sends its "change" when it loses the focus: first that, then everything is emptied; a name or
  // links being edited are dropped, not saved on that blur)
  const renaming = MG.renaming, linking = MG.linking;
  MG.renaming = MG.linking = false;
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  window.edWipe?.();   // (✎ Edit mode closes with the session, no question)
  window.fdWipe?.();   // (🔍 Find's word, its hits and the proper nouns: web/find.js)
  window.msWipe?.();   // (the spots that may still be in the source language: web/missed.js)
  clearInterval(MG.poll); MG.poll = null;
  clearInterval(MGN.tick); clearTimeout(MGN.syncT);
  Object.assign(MGN, { syncT: null, syncAt: 0, lastSync: 0, tick: null, ticks: 0, ev: {}, open: false });
  MG.job = mgComing = null; MG.jobs = []; MG.info = null; MG.begun = false; MG.page = 0; MG.dirty.clear(); MG.files = []; MG.uploading = null;
  MG.knownState = null; MG.knownLater = false; MG.doneToast = null; MG.sourceFor = null; MG.sourceOpen = false; MG.applying = false; MG.applyRun = MG.drawn = null;
  MG_SENT.clear(); MG_BACK.clear();
  PR.top.clear(); PR.new.clear(); PR.ran.clear(); prTitle();
  window.ncWipe?.();   // (the top bar's Now and its box: web/newproject.js)
  window.frWipe?.();
  window.drWipe?.();
  window.histWipe?.();
  if (renaming) mgRenameEnd();
  if (linking) mgLinksEnd();
  mgrClose(); MGR.shown = "";
  if (typeof rdCardClose === "function") { rdCardClose(false); rdMenu(false); }
  $("#mg-urls").value = ""; $("#mg-title").value = ""; mgRenderFiles();
  ["#mg-jobs", "#mg-now-body", "#mg-stage", "#mg-units", "#mg-state", "#mg-source", "#mgr-stage", "#mg-looks-left"].forEach((s) => { $(s).innerHTML = ""; });
  ["#mg-now-count", "#mg-title-view", "#mg-pair", "#mgr-title", "#mgr-pageno", "#mgr-status", "#mg-looks-text", "#mg-left-text", "#mgr-left-text", "#mg-src-times"].forEach((s) => { $(s).textContent = ""; });
  ["#mg-looks", "#mg-left", "#mgr-left", "#mg-src-times"].forEach((s) => { $(s).hidden = true; });
  delete $("#mg-units").dataset.pg;   // (which project's page the lines were of: web/lines.js)
  $("#mg-now").classList.remove("busy", "folded"); $("#mg-now").hidden = true; $("#mg-now-fold").hidden = true;
  $("#mg-viewer").hidden = true; $("#mg-noview").hidden = false;
  MG.dirty.clear();
}
window.mgWipe = mgWipe;
// 🌐 a new page language (app.js uiRelang): the form's words, the list, ⏳ Now, the viewer and the reader are drawn again. The
// open project, its page, the reader and the lines list's unsaved edits (texts, ticks, choices, 🈂 marks) stay as they are.
// Each entry: its field `sel`, its line's number `u`, its value `v` (or a button that is on: 🈂 `redo`, "Use this app's
// lettering" `app`). typed: only the fields changed by hand since they were drawn, and a source line opened to correct it.
function mgUnitsKeep(typed = false) {
  const now = (el) => (el.type === "checkbox" ? el.checked : el.value);
  const drawn = (el) => (el.type === "checkbox" ? el.defaultChecked
    : el.tagName === "SELECT" ? ([...el.options].find((o) => o.defaultSelected) || el.options[0])?.value : el.defaultValue.replace(/\r\n?/g, "\n"));
  return $$("#mg-units textarea[data-tr], #mg-units textarea[data-src], #mg-units input[data-keep], #mg-units input[data-scale], #mg-units select[data-font], #mg-units select[data-dir]")
    .filter((el) => !typed || now(el) !== drawn(el) || (el.dataset.src != null && !el.hidden))
    .map((el) => { const a = ["tr", "src", "keep", "scale", "font", "dir"].find((k) => el.dataset[k] != null);
      return { sel: `${el.tagName.toLowerCase()}[data-${a}="${el.dataset[a]}"]`, u: el.dataset[a], v: now(el), hidden: el.hidden, ch: now(el) !== drawn(el) }; })
    .concat($$("#mg-units [data-line-redo].on").map((b) => ({ sel: `[data-line-redo="${b.dataset.lineRedo}"]`, u: b.dataset.lineRedo, redo: true })),
      $$("#mg-units [data-app-look].on").map((b) => ({ sel: `[data-app-look="${b.dataset.appLook}"]`, u: b.dataset.appLook, app: true })));
}
/** The page is drawn again while its changes are not applied (another view or reading direction, a new text box, "Go to
 * line", the project read again): what was changed by hand, for lines.js mgRenderUnits to put back over the new rows.
 * Nothing for a line that is gone or stands elsewhere now (web/collect.js kpCarry), nor once the changes were thrown away, applied or undone
 * (their flag in MG.dirty went first). */
function mgUnitsTyped() {
  const d = MG.drawn, p = mgCur();
  if (!d || !p || d.job !== MG.job.id || d.page !== p.name || !MG.dirty.has(MG.page)) return [];
  const place = (units, id) => JSON.stringify(units.find((x) => String(x.id) === id)?.bbox);
  return mgUnitsKeep(true).filter((k) => place(d.units, k.u) != null && place(d.units, k.u) === place(p.units, k.u));
}
function mgUnitsBack(list) {
  list.forEach(({ sel, v, hidden, redo, app }) => {
    const el = $(`#mg-units ${sel}`); if (!el) return;
    if (redo) { el.classList.add("on"); el.textContent = t("unit.redoOn"); return; }
    if (app) { lnAppLookSet(el, true); return; }
    if (el.type === "checkbox") { el.checked = v; el.closest(".mg-unit")?.classList.toggle("skip", v); return; }
    el.value = v; el.hidden = hidden;
    if (el.dataset.scale != null) lnSizeShow(el);   // (its ↺, web/lines.js)
    if (el.dataset.font != null) { lnFontPut(el, v); const ta = $(`#mg-units textarea[data-tr="${el.dataset.font}"]`); if (ta) ta.style.cssText = mgFontStyle(v || MG.job.options?.font || targetOf(mgDst()).default_font); }
    if (el.dataset.src != null) el.closest(".mg-unit")?.classList.toggle("src-changed", v.trim() !== (mgCur()?.units.find((x) => String(x.id) === el.dataset.src)?.src || ""));
  });
  if (list.length && typeof lnRowSync === "function") $$("#mg-units .mg-unit").forEach(lnRowSync);   // (each row's state chip, web/lines.js)
}
window.mgRelang = () => {
  // the project screen not opened yet: the form and the list may be drawn
  // before a language pack arrived: their words again
  // (as web/app.js draws them: a throw here must not stop the rest of uiRelang)
  if (!MG.ready) {
    try { if ($("#mg-jobs").childElementCount) { if ($("#mg-src").options.length) mgFormTexts(); mgRenderJobs(); } }
    catch (e) { /* the box works without */ }
    return;
  }
  if ($("#mg-src").options.length) mgFormTexts();
  mgRenderFiles();
  mgRenderJobs();   // (and ⏳ Now)
  if (MG.job) {
    const keep = mgUnitsKeep();
    mgRender(); mgUnitsBack(keep);
    if (MG.linking) mgRenderSource(MG.job);
    lnApplySet();   // (an Apply on its way: its word again)
  }
  if (MGR.open) { mgrLabels(); MGR.shown = ""; mgrRender(); }
};
// the project's second round is at work: every page is there, its signs get better letters one page after the other (own PC;
// web/signs_later.js, loaded after this file; without it the page is drawn as before)
const sgWorks = (j) => !!window.signsLater?.works(j);
const sgQuiet = (was) => !!window.signsLater?.quiet(was);
window.mgOnEvent = (type, d) => {
  if (type !== "project" || $("#manga").hidden) return;
  // ⏳ Now: the event's own numbers at once, the full list (queue order, pages lettered) shortly after
  const j = MG.jobs.find((x) => x.id === d.id);
  const live = Object.fromEntries(["state", "progress", "note", "error", "awaiting", "other_lang", "work"].filter((k) => k in d).map((k) => [k, d[k]]));
  live.signs = d.signs;   // (left out of the event = nothing of it is left)
  MGN.ev[d.id] = { at: Date.now(), d: live };
  if (j) Object.assign(j, live);
  if (MG.job && d.id === MG.job.id) Object.assign(MG.job, live);
  mgNowSyncSoon();
  afterPress(() => {   // (web/app.js: not while something is pressed)
    if (j) mgRenderJobs();   // the list row and ⏳ Now (mgRenderJobs draws both)
    if (MG.applying && MG.job) mgApplyWord();   // another project ended or began meanwhile
    // the open project's head follows the event at once (it lagged the list by up to 4 s); the full read follows
    if (MG.job && d.id === MG.job.id) { mgRenderHead(); if (!MG.poll) mgRefresh(); }
  });
};

const MGN = { syncT: null, syncAt: 0, lastSync: 0, tick: null, ticks: 0, ev: {}, open: false };
const MG_SENT = new Map();   // "job|page" -> {job, page, body (as sent), rev / upd (the project's at sending), at, seen}
const MG_BACK = new Map();   // "job|page" -> the failed one, or changes kept for the one Apply (web/collect.js): put back when that page is drawn
const MGR_KEY = "transapp_reader_v1";
// Reading direction and 📜 strip belong to the project (job.reader: right to left for Japanese pages, left to right for Korean
// and English ones, strip for very tall scroll-comic pages); the buttons change them for this project and the server keeps it.
const MGR = { open: false, page: 0, view: "tr", fit: "page", rtl: true, strip: false, hideT: null, wheelT: 0, touch: null, shown: "", full: false };
// the person's own reader view and page size, as stored (reader.js mgrSave)
function mgrLoadOwn() {
  let o = {};
  try { o = JSON.parse(localStorage.getItem(MGR_KEY) || "{}") || {}; } catch (e) { /* defaults */ }
  MGR.view = (o.view === "ja" ? "src" : o.view) || "tr"; MGR.fit = o.fit || "page";
}
mgrLoadOwn();
MG.rtl = MGR.rtl;

// SPDX-License-Identifier: AGPL-3.0-only
// 🈂 Re-translate / 🔎 Re-read of several pages (the ⋯ menu's two items): one box with the pages to tick (the open page is
// ticked), what is replaced or lost, the price on the hosted service, and one button. That button is the only question: its
// task goes out with the price shown here (box_cloud.js boxRedoPrice), so cloud.js cloudTask asks nothing more. One task,
// one fixed setup, one ↶ for all its pages. One page goes as {page, what}, several as {pages, what}: only where the server
// takes a list (your own PC; the hosted service with features.redo_pages, GET /api/info), else the open page alone with
// the question as before (projects.js mgRedo).
"use strict";
const RP = { what: "", id: "", box: null };
const RP_MAX = 500;

const rpOn = () => !inCloud() || APP.info?.features?.redo_pages === true;
// whose page it is: this app's translator writes on no page the person or the person's agent translates
const rpApps = (job, p) => (window.WhoCore ? WhoCore.kindOf(job, p.name) : p.who || "app") === "app";
// a line a new translation asks for (the core's translate.asked): it has an original text, no stray letter of the drawing
const rpAsks = (u) => !!String(u?.src || "").trim() && !u.stray;
/** 🈂 has nothing to translate on this page: it is lettered, was read (w: a page left out of the run never was), and none of
 *  its lines has an original text (no text at all, or only boxes whose words were typed). The server leaves it as it is. */
const rpNothing = (p) => !!p && !!p.done && !!p.w && Array.isArray(p.units) && !p.units.some(rpAsks);
/** The pages that can be ticked, in order: not a hidden one; for a new translation only this app's pages with something to
 *  translate; on the hosted service only lettered ones (a page that is not waits for its own quote, or for ▶ Continue). */
const rpPages = (job, what) => (job?.pages || []).filter((p) => !p.hidden && (!inCloud() || p.done)
  && (what !== "translate" || (rpApps(job, p) && !rpNothing(p))));

const rpTicked = () => [...RP.box.querySelectorAll("input[data-rp]:checked")].map((el) => el.dataset.rp);
/** What is sent for these pages, with its price: {fields, clear, text}. */
function rpTask(names) {
  const fields = names.length === 1 ? { page: names[0], what: RP.what } : { pages: names, what: RP.what };
  return inCloud() && typeof window.boxRedoPrice === "function" ? window.boxRedoPrice(MG.job, fields) : { fields, clear: null, text: "" };
}
function rpSync() {
  const names = rpTicked(), all = RP.box.querySelector("#rp-all"), go = RP.box.querySelector("#rp-go");
  const total = RP.box.querySelectorAll("input[data-rp]").length;
  all.checked = names.length === total;
  all.indeterminate = names.length > 0 && names.length < total;
  go.disabled = !names.length || names.length > RP_MAX;
  go.textContent = tn(RP.what === "read" ? "rp.rd.go" : "rp.tr.go", names.length);
  RP.box.querySelector("#rp-sum").textContent = go.disabled ? "" : rpTask(names).text;
}
function rpBuild() {
  const box = document.createElement("div");
  box.id = "rp"; box.className = "overlay"; box.hidden = true;
  document.body.appendChild(box);
  box.addEventListener("change", (e) => {
    if (e.target.id === "rp-all") box.querySelectorAll("input[data-rp]").forEach((el) => { el.checked = e.target.checked; });
    rpSync();
  });
  box.addEventListener("click", (e) => {
    if (e.target.closest("#rp-close")) ovClose("rp");
    else if (e.target.closest("#rp-go")) rpGo();
  });
  return box;
}
/** Opens the box; false = not for this project or this page (the caller asks about the open page alone). */
function rpOpen(what) {
  const job = typeof MG !== "undefined" ? MG.job : null, cur = typeof mgCur === "function" ? mgCur() : null;
  const pages = rpOn() && job ? rpPages(job, what) : [];
  if (!cur || !pages.some((p) => p.name === cur.name)) return false;
  RP.box = RP.box || rpBuild();
  RP.what = what; RP.id = job.id;
  const read = what === "read";
  RP.box.innerHTML = `<div class="overlay-box ex-box" role="dialog" aria-modal="true" aria-labelledby="rp-h2" aria-describedby="rp-warn">
    <div class="overlay-head"><h2 id="rp-h2">${esc(t(read ? "rp.rd.title" : "rp.tr.title"))}</h2><button type="button" class="ghost sm" id="rp-close">${esc(t("set.close"))}</button></div>
    <label class="rp-tick rp-all"><input type="checkbox" id="rp-all"> ${esc(t("ex.all"))}</label>
    <div class="rp-pages" role="group" aria-label="${esc(t("ex.pages"))}">${pages.map((p) =>
    `<label class="rp-tick"><input type="checkbox" data-rp="${esc(p.name)}"${p.name === cur.name ? " checked" : ""}> ${esc(mgPageName(p.name))}</label>`).join("")}</div>
    <p class="ex-note" id="rp-warn">${esc(t(read ? "rp.rd.warn" : "rp.tr.warn"))}</p>
    <p class="ex-note" id="rp-sum" role="status" aria-live="polite"></p>
    <div class="ex-row"><button type="button" id="rp-go"></button></div>
  </div>`;
  rpSync();
  $("#rd-more")?.focus();   // closing the box gives the keyboard back to ⋯ (the menu closes behind it)
  ovOpen("rp");
  return true;
}
function rpGo() {
  const names = rpTicked();
  // (another project, or one that is at work by now: nothing is sent)
  if (!names.length || names.length > RP_MAX || !RP.id || MG.job?.id !== RP.id || mgJobActive(MG.job)) { ovClose("rp"); return; }
  const { fields, clear } = rpTask(names);
  RP.id = "";      // (one press, one task: a second one before the box is gone does nothing)
  ovClose("rp");
  mgAction("redo", fields, "", clear);
}
function rpWipe() { if (!RP.box) return; ovClose("rp", false); RP.id = ""; RP.box.replaceChildren(); }
Object.assign(window, { rpOpen, rpAsks, rpNothing, rpWipe });

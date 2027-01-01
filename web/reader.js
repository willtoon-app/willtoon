// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: the 📖 reader mode, a full-window reader over the page (#mg-reader, #mgr-stage). Loaded after
// projects.js, which holds its state MGR.

// ---------------------------------------------------------------- 📖 reader mode (side by side, the translation, or the
// original; arrow keys turn pages, Esc leaves)
// A full-window reader over the page: one page at a time, big; the toolbars hide while reading and come back when the mouse
// moves. Keys: ← → / PageUp PageDown / Space (Shift+Space back) turn pages, Home End, 1 2 3 views, W page size, F full
// screen, ? keys, Esc closes. Click the left / right part of the page to turn it, the middle to show or hide the toolbars.
// smooth scrolling, unless the system asks for less movement
function mgrMotion() { return matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"; }
// the view and page size chosen in the reader are the person's own (projects.js mgrLoadOwn)
function mgrSave() {
  try { localStorage.setItem(MGR_KEY, JSON.stringify({ view: MGR.view, fit: MGR.fit })); } catch (e) { /* storage off: this visit only */ }
}
async function mgrSaveReader(patch) {
  if (!MG.job) return;
  MG.job.reader = { ...(MG.job.reader || {}), ...patch };
  try { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/reader`, patch); } catch (e) { toast(tLater(t, "toast.saveDirFail", { msg: e.message }), true); }
}
function mgrSetDir(rtl, quiet = false) {
  MGR.rtl = MG.rtl = rtl; mgrSaveReader({ rtl }); MGR.shown = ""; if (MGR.open) mgrRender();
  if (!quiet) mgrFlash(t(rtl ? "flash.rtl" : "flash.ltr"));
}
function mgrSetStrip(on) {
  MGR.strip = on; mgrSaveReader({ strip: on }); MGR.shown = ""; mgrRender();
  mgrFlash(t(on ? "flash.strip" : "flash.pages"));
}
function mgrLang() { return langName(mgDst()); }
// the view buttons and the key list name the project's languages (data-short: the folded bar's language codes, KO / JA|KO)
function mgrLabels() {
  const code = (c) => String(c).split(/[-_]/)[0].toUpperCase(), src = code(mgSrc()), dst = code(mgDst());
  $$("#mgr-view button").forEach((b) => {
    if (b.dataset.v === "tr") b.textContent = mgrLang(); else if (b.dataset.v === "src") b.textContent = langName(mgSrc());
    b.dataset.short = b.dataset.v === "tr" ? dst : b.dataset.v === "src" ? src : `${src}|${dst}`;
  });
  $$("#mgr-keys [data-k-tr]").forEach((el) => { el.textContent = mgrLang(); }); $$("#mgr-keys [data-k-src]").forEach((el) => { el.textContent = langName(mgSrc()); });
}

function mgrOpen(view = null) {   // view: "src" | "tr" from a click on that page; null = the view last chosen in the reader
  const j = MG.job;
  if (!j || !j.pages.length) { toast(tLater(t, "toast.noPages"), true); return; }
  if (!kpLeave()) {
    if (!confirm(t("confirm.leave"))) return;
    MG.dirty.delete(MG.page);
  }
  Object.assign(MGR, { open: true, page: MG.page, shown: "" });
  mgrEntry();
  if (view === "src" || view === "tr") MGR.view = view;   // (not saved: 📖 Reader mode / R still open the saved view)
  const r = $("#mg-reader");
  r.hidden = false; document.body.classList.add("mg-reading");
  mgrLabels();
  mgrRender(); mgrPoke(); r.focus();
}
// one history entry while Reader mode is open, as Edit mode's (edEntry): the browser's or the phone's Back closes it
function mgrEntry() {
  try {
    if (!history.state?.reading) history.pushState({ ...(history.state && typeof history.state === "object" ? history.state : {}), reading: 1 }, "");
    MGR.entry = true;
  } catch (e) { MGR.entry = false; /* no history here: ✕ and Esc still close it */ }
}
function mgrClose(popped = false) {
  if (!MGR.open) return;
  MGR.open = false;
  if (MGR.entry && popped !== true && history.state?.reading) { ED.skip++; history.back(); }
  MGR.entry = false;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  const r = $("#mg-reader");
  if (r.contains(document.activeElement)) document.activeElement.blur();   // so the panel's ← → and R work again
  r.hidden = true; document.body.classList.remove("mg-reading");
  $("#mgr-keys").hidden = true;
  clearTimeout(MGR.hideT);
  if (MG.job) { MG.page = Math.min(MGR.page, MG.job.pages.length - 1); mgRender(); }
}
function mgrGo(d) {   // d = +1 next page, -1 previous
  const n = MG.job?.pages.length || 0;
  if (MGR.strip) { const st = $("#mgr-stage"); st.scrollBy({ top: d * st.clientHeight * 0.85, behavior: mgrMotion() }); return; }
  const to = Math.max(0, Math.min(n - 1, MGR.page + d));
  if (to === MGR.page) { mgrFlash(t(d > 0 ? "flash.last" : "flash.first")); return; }
  MGR.page = to; mgrRender();
}
function mgrTo(i) { const n = MG.job?.pages.length || 0; MGR.page = Math.max(0, Math.min(n - 1, i)); if (MGR.strip) mgrStripTo(MGR.page); mgrRender(); }
// dir = +1 right side / → key, -1 left side / ← key. A strip reads top to bottom, so it turns as left to right does
// (→ = next) whatever the project's page-turning direction says.
function mgrSide(dir) { mgrGo(MGR.rtl && !MGR.strip ? -dir : dir); }
function mgrFlash(msg) {
  const f = $("#mgr-flash"); f.textContent = msg; f.classList.add("on");
  clearTimeout(f._t); f._t = setTimeout(() => f.classList.remove("on"), 900);
}
// (a translated page carries data-dr: web/draw.js lays the page's drawing over it)
function mgrImg(kind, p, cls) { return `<img class="${cls}" src="${mgUrl(kind, p)}" alt="" draggable="false"${kind === "out" ? ` data-dr="${esc(p.name)}"` : ""}>`; }
function mgrRender() {
  const j = MG.job, p = j?.pages?.[MGR.page];
  if (!p) return;
  if (MGR.open) mgpKeep(MGR.page);
  const n = j.pages.length, lang = mgrLang();
  $("#mgr-title").textContent = mgName(j);
  $("#mgr-pageno").textContent = `${MGR.page + 1} / ${n}`;
  if (matchMedia("(hover: none) and (pointer: coarse)").matches) btnText($("#mgr-close"), t("mgr.close").replace(/\s*[(（][^()（）]*[)）]\s*$/, ""));   // (no Esc key there)
  const sl = $("#mgr-slider"); sl.max = n; sl.value = MGR.page + 1; sl.classList.toggle("rtl", MGR.rtl);
  $$("#mgr-view button").forEach((b) => b.classList.toggle("on", b.dataset.v === MGR.view));
  // one page-size button: it shows the size in use, a click switches
  btnText($("#mgr-fit"), t(MGR.fit === "width" ? "mgr.width" : "mgr.whole"));
  $("#mgr-fit use")?.setAttribute("href", MGR.fit === "width" ? "#i-fit-width" : "#i-fit-page");
  $("#mgr-fit").classList.toggle("on", MGR.fit === "width");
  btnText($("#mgr-dir"), t(MGR.rtl ? "turn.rtl" : "turn.ltr"));
  $("#mgr-dir").classList.toggle("on", MGR.rtl);
  $("#mgr-prev").title = t("mgr.prevKey", { key: MGR.rtl ? "→" : "←" });
  $("#mgr-next").title = t("mgr.nextKey", { key: MGR.rtl ? "←" : "→" });
  $("#mgr-prev").classList.toggle("is-next", MGR.rtl); $("#mgr-next").classList.toggle("is-next", !MGR.rtl);
  btnText($("#mgr-full"), t(document.fullscreenElement ? "mgr.leaveFull" : "mgr.full"));
  const done = j.pages.filter((q) => q.done).length, lettered = tn("now.lettered", n, { done });
  $("#mgr-status").textContent = prOf(j).on ? prWord(j) : (done < n ? lettered : "");
  btnText($("#mgr-strip"), t(MGR.strip ? "mgr.strip" : "mgr.pages")); $("#mgr-strip").classList.toggle("on", MGR.strip);
  $("#mg-reader").classList.toggle("is-strip", MGR.strip);
  mgrBarFold();
  mgrLeftRender();
  if (MGR.strip) return mgrRenderStrip();
  const key = `${MGR.page}|${MGR.view}|${MGR.fit}|${p.v}|${p.done}`;
  if (key === MGR.shown) return;   // nothing new for this page (the 4-second refresh while a project runs)
  const turned = !MGR.shown.startsWith(`${MGR.page}|`);
  if (window.signsLater?.reader(MGR.shown, key, [p])) { MGR.shown = key; return; }   // only its picture is another one: in place
  MGR.shown = key;
  const tr = p.done ? mgrImg("out", p, "mgr-img")
    : `<div class="mgr-pending">${mgrImg("src", p, "mgr-img dim")}<div class="mgr-pending-note">${esc(t(mgActive(j.state) ? "mgr.pendingRun" : "mgr.pending"))}</div></div>`;
  const ja = mgrImg("src", p, "mgr-img");
  const st = $("#mgr-stage");
  st.className = `mgr-stage v-${MGR.view} f-${MGR.fit}`;
  const figT = `<figure>${tr}<figcaption>${esc(lang)}</figcaption></figure>`, figS = `<figure>${ja}<figcaption>${esc(langName(mgSrc()))}</figcaption></figure>`;
  st.innerHTML = MGR.view === "src" ? `<div class="mgr-one">${ja}</div>`
    : MGR.view === "tr" ? `<div class="mgr-one">${tr}</div>`
    : `<div class="mgr-pair">${figS + figT}</div>`;   // side by side: always the original left, the translation right (projects.js)
  window.drOverlays?.(st);
  if (turned) {
    st.scrollTop = 0;
    // ↑ (PageUp, Shift+Space) back past a page's top in Fit to width lands at the END of the page before, as a scroll
    // would, so ↓ then goes on from where the reader was; ← and Home still open a page at its top
    if (MGR.landEnd && MGR.fit === "width") mgrWhenLaid(st, () => { if (MGR.shown === key) st.scrollTop = st.scrollHeight; });
  }
  // the next and previous pages load in the background so turning is instant
  for (const q of [j.pages[MGR.page + 1], j.pages[MGR.page - 1]]) {
    if (!q) continue;
    if (MGR.view !== "src" && q.done) mgPreload("out", q);
    if (MGR.view !== "tr" || !q.done) mgPreload("src", q);
  }
}
// 📜 strip (scroll comics): every page under the other, as wide as the window allows; the page number follows the scrolling
function mgrRenderStrip() {
  const j = MG.job, st = $("#mgr-stage");
  const key = "strip|" + MGR.view + "|" + j.pages.map((p) => `${p.v}${p.done ? 1 : 0}`).join(",");
  if (key === MGR.shown) return;
  const first = !MGR.shown.startsWith("strip|"), top = st.scrollTop;
  if (window.signsLater?.reader(MGR.shown, key, j.pages)) { MGR.shown = key; return; }
  MGR.shown = key;
  st.className = `mgr-stage v-${MGR.view} f-strip`;
  const one = (p, i) => {
    const tr = p.done ? `<img class="mgr-img" loading="lazy" src="${mgUrl("out", p)}" alt="" draggable="false" data-dr="${esc(p.name)}">`
      : `<img class="mgr-img dim" loading="lazy" src="${mgUrl("src", p)}" alt="" draggable="false">`;
    const sr = `<img class="mgr-img" loading="lazy" src="${mgUrl("src", p)}" alt="" draggable="false">`;
    return `<div class="mgr-strip-page${MGR.view === "side" ? " pair" : ""}" data-i="${i}" data-css="aspect-ratio:${p.w && p.h ? `${MGR.view === "side" ? 2 * p.w : p.w} / ${p.h}` : "auto"}">${MGR.view === "src" ? sr : MGR.view === "tr" ? tr : sr + tr}</div>`;
  };
  st.innerHTML = `<div class="mgr-strip">${j.pages.map(one).join("")}</div>`;
  cssApply(st);   // (the pages' heights before scrolling to one)
  window.drOverlays?.(st);
  const el = st.querySelector(`[data-i="${MGR.page}"]`);
  if (first) el?.scrollIntoView(); else st.scrollTop = el && MGR.hold != null ? el.offsetTop - MGR.hold : top;
  MGR.hold = null;
}
/** The project's pages moved (web/projects.js mgFollow, right before the new list takes the old one's place; at(i) = the new number of
 * page i, -1 = it is gone): the page being read keeps its place on the screen under its new number; when it is gone itself, the
 * next one still there stands in its place, from its top. */
function mgrFollow(at) {
  if (!MGR.open) return;
  const last = MG.job.pages.length - 1, st = $("#mgr-stage"), gone = at(MGR.page) < 0;
  let i = MGR.page; while (i < last && at(i) < 0) i++; while (i > 0 && at(i) < 0) i--;
  const to = Math.max(0, at(i));
  if (MGR.strip) {
    const el = st.querySelector(`[data-i="${MGR.page}"]`), y = el ? el.offsetTop - st.scrollTop : 0;
    MGR.hold = gone ? Math.max(0, y) : y; MGR.shown = "strip|";   // (drawn again: every page has its number in it)
  } else MGR.shown = gone ? "" : MGR.shown.replace(/^\d+/, to);
  MGR.page = to;
}
function mgrStripScroll() {   // which page is at the middle of the window
  if (!MGR.open || !MGR.strip) return;
  const st = $("#mgr-stage"), mid = st.scrollTop + st.clientHeight / 2;
  let cur = MGR.page;
  for (const el of st.querySelectorAll(".mgr-strip-page")) { if (el.offsetTop <= mid) cur = +el.dataset.i; else break; }
  if (cur !== MGR.page) { MGR.page = cur; mgpKeep(cur); const n = MG.job.pages.length; $("#mgr-pageno").textContent = `${cur + 1} / ${n}`; $("#mgr-slider").value = cur + 1; mgrLeftRender(); }
}
// 👀 the page on screen was left out of the run (skip_plain; projects.js mgLeftOut): its kind and "translate it anyway",
// under the top bar (its height measured: the bar's tools can make it taller), still there while the bars are away
function mgrLeftRender() {
  const box = $("#mgr-left"); if (!box) return;
  const j = MG.job, p = j?.pages?.[MGR.page], x = p && mgLeftOut(j).get(p.name);
  box.hidden = !x;
  if (!x) return;
  $("#mg-reader").style.setProperty("--mgr-top-h", ($("#mg-reader .mgr-top")?.offsetHeight || 56) + "px");
  $("#mgr-left-text").textContent = mgLeftSay(x);
  mgLeftButton($("#mgr-left-go"), p.name);
}
// The top bar's fold: the name gives way first (down to about five letters, then "…"); while the tools
// still do not fit, they fold step by step: 1 Full screen and Keys show only their icons, 2 the page turning, Pages / Strip
// and the page size too, 3 the view buttons show language codes (KO, JA, JA|KO). The names stay for screen readers (the
// hidden words, the view buttons' aria-label) and in the tooltips. On a phone (two rows) Full screen and Keys are always
// icons beside Close and only the tools' row is measured. Measured again on every render, resize and rotation, so the bar
// unfolds when the window grows.
const MGR_NAME_MIN = 80;
function mgrBarFold() {
  const bar = $("#mg-reader .mgr-top"), tools = bar?.querySelector(".mgr-tools"), name = $("#mgr-title");
  if (!bar || !tools || !MGR.open || !bar.getClientRects().length) return;
  const phone = matchMedia("(max-width: 760px)").matches;
  const fits = () => tools.scrollWidth <= tools.clientWidth + 1
    && (phone || name.scrollWidth <= name.clientWidth + 1 || name.clientWidth >= MGR_NAME_MIN);
  let n = 0;
  for (; n <= 3; n++) { if (n) bar.dataset.fold = String(n); else delete bar.dataset.fold; if (fits()) break; }
  $$("#mgr-view button").forEach((b) => {
    if (n >= 3) { b.setAttribute("aria-label", b.textContent); b.title = b.textContent; } else { b.removeAttribute("aria-label"); b.removeAttribute("title"); }
  });
  $("#mg-reader").style.setProperty("--mgr-top-h", (bar.offsetHeight || 56) + "px");
}
function mgrStripTo(i) { const el = $("#mgr-stage").querySelector(`[data-i="${i}"]`); if (el) el.scrollIntoView(); }
function mgrSync() { if (MGR.open && MG.job) { MGR.page = Math.min(MGR.page, MG.job.pages.length - 1); mgrRender(); } }
function mgrCalm() { clearTimeout(MGR.hideT); $("#mg-reader").classList.add("calm"); }   // bars away at once
function mgrPoke() {   // show the toolbars, hide them again after a pause
  const r = $("#mg-reader"); r.classList.remove("calm");
  clearTimeout(MGR.hideT);
  MGR.hideT = setTimeout(() => { if (!r.querySelector(".mgr-bar:hover")) r.classList.add("calm"); }, 2500);
}
// the stage's page pictures have their size (each loaded or failed): until then its height says nothing about the page
function mgrLaid(st) { return [...st.querySelectorAll("img.mgr-img")].every((i) => i.complete); }
function mgrWhenLaid(st, fn) {
  const left = [...st.querySelectorAll("img.mgr-img")].filter((i) => !i.complete);
  let n = left.length;
  if (!n) return fn();
  const one = () => { if (--n === 0) fn(); };
  for (const i of left) { let seen = false; const go = () => { if (!seen) { seen = true; one(); } }; i.addEventListener("load", go, { once: true }); i.addEventListener("error", go, { once: true }); }
}
function mgrScrollOrTurn(d) {   // ↓ ↑, PageDown PageUp and Space in "fit width": scroll the page first, turn at its end
  if (MGR.strip) return mgrGo(d);   // the strip: a screen on or back (its lazy pictures load as they come)
  const st = $("#mgr-stage"), step = st.clientHeight * 0.85;
  if (MGR.fit === "width") {
    // a page whose picture has not come yet has no height: a key then waits (does nothing) rather than turn past a
    // page nobody has seen
    if (!mgrLaid(st)) return;
    if (st.scrollHeight > st.clientHeight + 2) {
      if (d > 0 && st.scrollTop + st.clientHeight < st.scrollHeight - 2) { st.scrollBy({ top: step, behavior: mgrMotion() }); return; }
      if (d < 0 && st.scrollTop > 2) { st.scrollBy({ top: -step, behavior: mgrMotion() }); return; }
    }
  }
  MGR.landEnd = d < 0;
  try { mgrGo(d); } finally { MGR.landEnd = false; }
}
function mgrSetView(v) { MGR.view = v; mgrSave(); mgrRender(); }
function mgrSetFit(f) { MGR.fit = f; mgrSave(); mgrRender(); }
function mgrFull() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else $("#mg-reader").requestFullscreen?.().catch(() => toast(tLater(t, "toast.noFull"), true));
}
// one-key shortcuts (WCAG 2.1.4): on unless turned off in ⚙ Settings → Interface; off = the same keys only with Alt
const MGR_KEYS1 = "willtoon.keys.single";
function mgrSingleKeys() { try { return localStorage.getItem(MGR_KEYS1) !== "off"; } catch (e) { return true; } }
function mgrKey(e) {
  if (!MGR.open || OV.open || e.defaultPrevented) return;   // (a window over the reader has the keys, the Esc that closed it too: app.js)
  // a text field, a list and the page slider (its own arrow keys step it) keep their keys
  if (e.target?.closest?.("select, input[type=text], input[type=range], textarea")) return;
  // keys never bring the bars back: only a mouse click on the page does (2026-11-20)
  const k = e.key, handled = () => { e.preventDefault(); e.stopPropagation(); };
  if (k === "Escape") { if (!$("#mgr-keys").hidden) $("#mgr-keys").hidden = true; else mgrClose(); return handled(); }
  if (e.ctrlKey || e.metaKey) return;
  if (e.altKey) {   // Alt: only the letter / number keys, and only while one-key shortcuts are off (read by the key's place)
    if (mgrSingleKeys()) return;
    const c = e.code || "", a = c.startsWith("Key") ? c.slice(3).toLowerCase() : c.startsWith("Digit") ? c.slice(5) : c === "Slash" && e.shiftKey ? "?" : "";
    if (!a) return;
    return mgrLetter(a, handled);
  }
  if (k === "ArrowRight") { mgrSide(1); return handled(); }
  if (k === "ArrowLeft") { mgrSide(-1); return handled(); }
  if (k === "PageDown" || (k === " " && !e.shiftKey)) { mgrScrollOrTurn(1); return handled(); }
  if (k === "PageUp" || (k === " " && e.shiftKey)) { mgrScrollOrTurn(-1); return handled(); }
  if (k === "Home") { mgrTo(0); return handled(); }
  if (k === "End") { mgrTo((MG.job?.pages.length || 1) - 1); return handled(); }
  if (k.length === 1 && /[0-9a-z?]/i.test(k) && mgrSingleKeys() && mgrLetter(k.toLowerCase(), handled) !== false) return;
  // ↓ = next, ↑ = previous in every project and direction (PageDown / PageUp alike). Where the page is taller than the
  // screen (Fit to width) they scroll it first and turn only at its edge, so nothing is skipped; in the strip they
  // scroll a screen, as → / ← do.
  if (k === "ArrowDown" || k === "ArrowUp") { mgrScrollOrTurn(k === "ArrowDown" ? 1 : -1); return handled(); }
}
// the reader's letter and number keys (bare, or with Alt when one-key shortcuts are off): false = not one of them
function mgrLetter(a, handled) {
  if (a === "1") { mgrSetView("side"); return handled(); }
  if (a === "2") { mgrSetView("src"); return handled(); }
  if (a === "3") { mgrSetView("tr"); return handled(); }
  if (a === "s") { mgrSetStrip(!MGR.strip); return handled(); }
  if (a === "w") { mgrSetFit(MGR.fit === "width" ? "page" : "width"); mgrFlash(t(MGR.fit === "width" ? "flash.width" : "mgr.whole")); return handled(); }
  if (a === "f") { mgrFull(); return handled(); }
  if (a === "d") { mgrSetDir(!MGR.rtl); return handled(); }
  if (a === "?" || a === "h") { $("#mgr-keys").hidden = !$("#mgr-keys").hidden; return handled(); }
  return false;
}
function mgrWire() {
  const r = $("#mg-reader"), st = $("#mgr-stage");
  document.addEventListener("keydown", mgrKey, true);   // before the panel's own ← → and the page's Esc handlers
  const k1 = $("#set-keys-single");   // ⚙ Settings → Interface: kept in this browser at once
  if (k1) { k1.checked = mgrSingleKeys(); k1.onchange = () => { try { if (k1.checked) localStorage.removeItem(MGR_KEYS1); else localStorage.setItem(MGR_KEYS1, "off"); } catch (e) { /* storage off: this visit only */ } }; }
  $("#mg-read").onclick = mgrOpen;
  $("#mgr-close").onclick = mgrClose;
  // (a press counts as a mouse move: the bars stay up for whoever turns page after page; and when they go, the button a mouse
  // rests on stays, so the next press turns the page too: web/style.css .over)
  for (const [b, dir] of [[$("#mgr-prev"), -1], [$("#mgr-next"), 1]]) {
    b.onclick = () => { if (!r.classList.contains("calm")) mgrPoke(); mgrSide(dir); };
    b.onpointerenter = (e) => b.classList.toggle("over", e.pointerType === "mouse");
    b.onpointerleave = () => b.classList.remove("over");
  }
  $$("#mgr-view button").forEach((b) => b.onclick = () => mgrSetView(b.dataset.v));
  $("#mgr-fit").onclick = () => mgrSetFit(MGR.fit === "width" ? "page" : "width");
  $("#mgr-dir").onclick = () => mgrSetDir(!MGR.rtl);
  $("#mgr-strip").onclick = () => mgrSetStrip(!MGR.strip);
  st.addEventListener("scroll", mgrStripScroll, { passive: true });
  $("#mgr-full").onclick = mgrFull;
  $("#mgr-keys-btn").onclick = () => { $("#mgr-keys").hidden = !$("#mgr-keys").hidden; };
  $("#mgr-keys").onclick = () => { $("#mgr-keys").hidden = true; };
  $("#mgr-slider").oninput = () => mgrTo(+$("#mgr-slider").value - 1);
  // dragged with a mouse or a finger, the slider lets go of the keys again (↓ = next page, not a step down the
  // slider); reached with Tab, it keeps them, as a slider does
  $("#mgr-slider").addEventListener("pointerup", (e) => e.currentTarget.blur());
  // full screen: the bars disappear at once; keys never bring them back. Leaving full screen does not
  // show them either.
  document.addEventListener("fullscreenchange", () => {
    if (!MGR.open) return;
    btnText($("#mgr-full"), t(document.fullscreenElement ? "mgr.leaveFull" : "mgr.full"));
    mgrBarFold();
    if (document.fullscreenElement) { MGR.mouse = null; mgrCalm(); }
  });
  // the top bar folds again (or unfolds) when the window changes size or the phone turns; once the fonts are in, too
  let foldRaf = 0;
  window.addEventListener("resize", () => { if (MGR.open && !foldRaf) foldRaf = requestAnimationFrame(() => { foldRaf = 0; mgrBarFold(); }); });
  document.fonts?.ready?.then(() => mgrBarFold());
  // the bars come and go only with a mouse click on the page (full screen or not); moving the mouse does
  // not bring them back. While they are shown, a real mouse move keeps them up (the 2.5 s auto-hide starts again), so they do
  // not vanish while you aim at a button. Only a real move counts: browsers also send "mousemove" when the page under a still
  // mouse changes (a page turn, entering full screen).
  r.addEventListener("mousemove", (e) => {
    const m = MGR.mouse; MGR.mouse = { x: e.screenX, y: e.screenY };
    if (!m || Math.abs(m.x - e.screenX) + Math.abs(m.y - e.screenY) < 3) return;
    if (!r.classList.contains("calm")) mgrPoke();
  });
  // click anywhere on the page area: show the bars if hidden, hide them at once if shown (no page turning by click any more;
  // pages turn with the keys, the ‹ › buttons, the wheel, the slider or a swipe)
  st.addEventListener("click", () => {
    if (MGR.touch?.moved) return;
    if (r.classList.contains("calm")) mgrPoke(); else mgrCalm();
  });
  // wheel: in "fit page" it turns pages (one per gesture); in "fit width" it scrolls, and turns at the page's end
  st.addEventListener("wheel", (e) => {
    if (e.ctrlKey || MGR.strip) return;
    const atEnd = st.scrollTop + st.clientHeight >= st.scrollHeight - 2, atTop = st.scrollTop <= 2;
    if (MGR.fit === "width" && !((e.deltaY > 0 && atEnd) || (e.deltaY < 0 && atTop))) return;
    e.preventDefault();
    if (Date.now() - MGR.wheelT < 450 || Math.abs(e.deltaY) < 4) return;
    MGR.wheelT = Date.now(); mgrGo(e.deltaY > 0 ? 1 : -1);
  }, { passive: false });
  // touch: swipe left / right (one finger: two zoom)
  st.addEventListener("touchstart", (e) => { const t = e.touches[0]; MGR.touch = e.touches.length === 1 ? { x: t.clientX, y: t.clientY, moved: false } : null; }, { passive: true });
  // a second finger anywhere on the screen, also beside the page, ends the swipe of the first (here and on the project page)
  document.addEventListener("touchstart", (e) => { if (e.touches.length > 1) MGR.touch = RD.touch = null; }, { capture: true, passive: true });
  st.addEventListener("touchend", (e) => {
    const t0 = MGR.touch, t = e.changedTouches[0]; if (!t0) return;
    if (rdZoomed()) { MGR.touch = null; return; }
    const dx = t.clientX - t0.x, dy = t.clientY - t0.y;
    if (!MGR.strip && Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) { t0.moved = true; mgrSide(dx < 0 ? 1 : -1); setTimeout(() => { MGR.touch = null; }, 50); }
    else MGR.touch = null;
  });
  rdWire();
}
window.mgrOpen = mgrOpen;

// ---------------------------------------------------------------- the project screen: ✎ Edit mode, page actions, line card
// The project opens as the reader: the page, its turning and the view switch; it only reads. ✎ Edit mode
// (its button at the page, or Alt+E; edOpen below) makes the page's text boxes numbered buttons; choosing one chooses
// its line in the lines column beside the page. The line card (rdCardOpen: a phone's bottom sheet in Edit mode) mirrors
// the line's row: every change goes to the row at once, so 💾 Apply, the changed marks and a language switch see one set
// of values.
const RD = { line: null, page: -1, pick: null, html: "" };   // (html: what the card was last drawn from)
const RD_KEYS = ["tr", "src", "keep", "scale", "font", "dir"];
const rdW = (k, v) => (typeof rt === "function" ? rt(k, v) : k);   // (web/reader_i18n.js; without it the keys show)
const rdZoomed = () => (window.visualViewport?.scale || 1) > 1.02;   // (zoomed in with two fingers: one finger moves the page, it never turns it)
const rdPhone = () => matchMedia("(max-width: 520px)").matches;
// the row control in the lines table that a card control mirrors
function rdRowOf(el) {
  const k = RD_KEYS.find((a) => el.dataset[a] != null); if (!k) return null;
  return $(`#mg-units ${el.tagName.toLowerCase()}[data-${k}="${el.dataset[k]}"]`);
}
// ✎ Edit mode open or closed (its button at the page, Alt+E, "Move the text", a spot's Show): the full window below
// (edOpen / edClose; closing with changes not applied asks first, so it may not close)
function rdEditSet(on) {
  if (on) edOpen(); else edClose();
}
// The boxes on or off (MG.boxes, only while Edit mode is open): only the boxes on the page are drawn again (the lines
// table keeps its unsaved values). With them on the boxes of the translated page are the lines' text boxes, which a drag
// moves (web/frames.js frEdit).
function rdBoxes(on) {
  MG.boxes = !!on;
  if (!MG.boxes) rdCardClose(false);
  const p = mgCur();
  $$("#mg-stage .mg-box").forEach((b) => b.remove());
  if (p && MG.boxes) $$("#mg-stage .mg-imgwrap > img").forEach((im) => im.insertAdjacentHTML("afterend", mgBoxes(p)));
  mgImgClicks();
  window.frEdit?.(MG.boxes);
  rdRender();
  window.drEdit?.();
  window.msEdit?.(MG.boxes);   // the missed-text button and its dashed boxes (web/missed.js)
}
// the boxes as buttons: the name keeps the line's words ("3: …"); in Side by side only one copy of each is a tab stop
function rdMarkers() {
  const p = mgCur(); if (!p || !MG.boxes) return;
  const twin = !!$("#mg-stage .mg-tr .mg-box");
  $$("#mg-stage .mg-box").forEach((b) => {
    const id = b.dataset.u, u = p.units.find((x) => String(x.id) === id), ta = $(`#mg-units textarea[data-tr="${id}"]`);
    const text = String((ta ? ta.value : u?.tr) || u?.src || "").replace(/\s+/g, " ").trim();
    const extra = twin && b.closest(".mg-orig");
    b.setAttribute("role", "button"); b.tabIndex = extra ? -1 : 0;
    if (extra) b.setAttribute("aria-hidden", "true"); else b.removeAttribute("aria-hidden");
    b.setAttribute("aria-label", text ? rdW("marker", { n: id, text }) : rdW("markerEmpty", { n: id }));
    const on = RD.line ?? RD.pick, sel = on != null && String(on) === id;
    b.classList.toggle("rd-sel", sel);
    if (sel) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  });
}
// after every drawing of the project screen (projects.js mgRender)
function rdRender() {
  const on = !!MG.boxes, sw = $("#rd-edit");
  sw.title = rdW("editTitle");
  $("#rd-edit-label").textContent = rdW("edit");
  $("#mg-viewer").classList.toggle("rd-editing", on);
  $("#rd-more").setAttribute("aria-label", rdW("more")); $("#rd-more").title = rdW("more");
  $("#rd-m-source").textContent = rdW("source");
  $("#mg-view").setAttribute("aria-label", rdW("views"));
  $$("#mg-view button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === MG.view)));
  [["#rd-card-prev", "cardPrev"], ["#rd-card-next", "cardNext"], ["#rd-card-close", "cardClose"]].forEach(([s, k]) => { $(s).setAttribute("aria-label", rdW(k)); $(s).title = rdW(k); });
  // the chosen line belongs to its page: another page, another project or Edit mode closed ends it
  const here = (MG.job?.id ?? "") + "|" + (mgCur()?.name ?? "");
  if (RD.pickAt !== here || !on) { RD.pick = null; RD.pickAt = here; }
  rdMarkers();
  // ✎ Edit mode: the chosen line's row stays marked over a new drawing of the lines (its tools show)
  if (ED.open && RD.pick != null) { const row = $(`#mg-units .mg-unit[data-u="${RD.pick}"]`); if (row && !row.classList.contains("sel")) window.lnRowMark?.(row); }
  rdFitRender();
  // the card follows the page: another page (or ✎ Edit mode closed) closes it; the same page draws it again once the lines table
  // has its values back (a language switch puts the unsaved ones back right after drawing)
  if (RD.line != null) {
    if (!on || RD.page !== mgCur()?.name || !mgCur()?.units?.some((u) => u.id === RD.line)) rdCardClose(false);
    else queueMicrotask(rdCardDraw);
  }
  edKeptRender();
  if (ED.open) edRender();
}
// the card's controls take the row's values (the row holds the unsaved ones); the field being typed in is left alone
function rdPull() {
  const box = $("#rd-card-body"); if (!box || $("#rd-card").hidden) return;
  box.querySelectorAll("textarea, input[data-keep], input[data-scale], select").forEach((el) => {
    const row = rdRowOf(el); if (!row || el === document.activeElement) return;
    if (el.type === "checkbox") el.checked = row.checked; else el.value = row.value;
    if (el.dataset.scale != null) lnSizeShow(el);   // (its ↺, web/lines.js)
    if (el.dataset.src != null) el.hidden = row.hidden;
    if (el.dataset.tr != null && row.style.cssText) el.style.cssText = row.style.cssText;
  });
  const rb = box.querySelector("[data-line-redo]"), rr = rb && $(`#mg-units [data-line-redo="${rb.dataset.lineRedo}"]`);
  if (rr) { rb.classList.toggle("on", rr.classList.contains("on")); rb.textContent = rr.textContent; }
  box.querySelector(".rd-unit")?.classList.toggle("skip", !!box.querySelector("input[data-keep]")?.checked);
  rdCardFoot();
}
// a change in the card goes to the row, through the row's own handlers (unsaved mark, chip, 💾 Apply)
function rdPush(el) {
  const row = rdRowOf(el); if (!row) return;
  if (el.type === "checkbox") row.checked = el.checked; else row.value = el.value;
  if (el.dataset.src != null) row.hidden = el.hidden;
  row.dispatchEvent(new Event(el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  rdPull(); rdMarkers();
}
function rdCardDraw() {
  const p = mgCur(), u = p?.units?.find((x) => x.id === RD.line), card = $("#rd-card");
  if (!u) { rdCardClose(false); return; }
  // (a redraw keeps the focus on the same control, a field its caret; a field being typed in is not drawn anew where nothing of its line changed: a
  // phone's keyboard would close, a syllable being composed break)
  const f = card.contains(document.activeElement) ? document.activeElement : null, typed = f?.tagName === "TEXTAREA";
  const caret = typed && f.closest(".rd-unit")?.dataset.u === String(u.id) ? [f.selectionStart, f.selectionEnd] : null;
  const fk = f && (RD_KEYS.find((a) => f.dataset[a] != null) || (f.dataset.lineRedo != null ? "lineRedo" : f.dataset.srcEdit != null ? "srcEdit" : null));
  const e = lnEditor(u);
  $("#rd-card-title").textContent = rdW("card", { n: u.id });
  const html = `<div class="rd-unit" data-u="${u.id}">${e.head}${e.src}<div class="rd-lab" aria-hidden="true">${esc(rdW("cardTr"))}</div>${e.tr}${e.tools}</div>`, stays = typed && RD.html === html;
  if (!stays) {
    $("#rd-card-body").innerHTML = RD.html = html;
    cssApply($("#rd-card-body"));   // the saved font now, so rdPull's unsaved one is not undone by the page's later data-css pass
  }
  const i = p.units.indexOf(u);
  $("#rd-card-prev").disabled = i <= 0; $("#rd-card-next").disabled = i >= p.units.length - 1 && !(edPhone() && edSpotList(p).length);
  rdPull(); rdGrowAll();
  if (!fk || stays) return;
  const to = $("#rd-card-body").querySelector(`[data-${fk.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())}]`);
  to?.focus({ preventScroll: true }); if (caret && document.activeElement === to) to.setSelectionRange(...caret);
}
function rdCardOpen(id) {
  const p = mgCur(); if (!p?.units?.some((u) => u.id === id)) return;
  window.frChoose?.(id);   // (its text box on the translated page is the chosen one: handles, arrow keys)
  RD.line = id; RD.page = p.name;
  const card = $("#rd-card"); card.hidden = false;
  rdCardDraw(); rdMarkers();
  $("#mg-viewer").classList.add("rd-carding");
  document.documentElement.classList.toggle("rd-sheet", rdPhone());
  $$("#mg-units .mg-unit").forEach((r) => r.classList.toggle("sel", r.dataset.u === String(id)));
  // a phone: the chosen box stays above the sheet; a wider screen: the translation field is ready for typing
  if (rdPhone() || (ED.open && edTouch())) {   // (a touch screen: no keyboard over the page before a field is tapped)
    if (!ED.sheet) $("#rd-card-title").focus({ preventScroll: true });   // (the lines sheet lies over the card: the field tapped in it keeps the keyboard)
    const b = $(`#mg-stage .mg-box[data-u="${id}"]`);
    if (b && !ED.open) { const r = b.getBoundingClientRect(), room = card.getBoundingClientRect().top - 12;   // (the card sits above the tab bar;
      if (r.bottom > room || r.top < 0) scrollBy({ top: r.top - Math.max(12, (room - r.height) / 2) }); }    // ✎ Edit mode: edBoxInView scrolls its page area)
  } else $("#rd-card-body textarea[data-tr]")?.focus({ preventScroll: true });
}
function rdCardClose(focusBack = true) {
  const id = RD.line; RD.line = null;
  const card = $("#rd-card"); if (!card) return;
  const had = !card.hidden;
  card.hidden = true; $("#rd-card-body").innerHTML = "";
  $("#mg-viewer").classList.remove("rd-carding"); document.documentElement.classList.remove("rd-sheet");
  rdMarkers();
  if (had && focusBack && id != null) $(`#mg-stage .mg-box[data-u="${id}"]:not([tabindex="-1"])`)?.focus();
}
function rdCardStep(d) {
  const p = mgCur(), i = p?.units?.findIndex((u) => u.id === RD.line); if (i == null || i < 0) return;
  const u = p.units[i + d];
  if (u) { if (ED.open) edPick(u.id, { open: true }); else rdCardOpen(u.id); return; }
  if (d > 0 && ED.open && edPhone()) edSpotShow(p, edSpotList(p)[0]);   // (after the last line: the page's spots, each its own card)
}
// a phone's card, last row: "Next to check (n)" and the line's place on the page
function rdCardFoot() {
  const p = mgCur(), i = p?.units?.findIndex((u) => u.id === RD.line) ?? -1;
  let f = $("#rd-card-foot");
  if (i < 0 || !ED.open || !edPhone()) { f?.remove(); return; }
  if (!f) {
    f = document.createElement("div"); f.id = "rd-card-foot"; f.className = "rd-card-foot";
    f.innerHTML = `<button type="button" class="ghost sm" id="rd-card-check"></button><span id="rd-card-of"></span>`;
    $("#rd-card").append(f);
    $("#rd-card-check").onclick = () => { const id = rdCheckNext(); if (id != null) edPick(id, { open: true }); };
  }
  const b = $("#rd-card-check"), s = lnT("next", { n: lnCheckRows().length });
  if (b.textContent !== s) b.textContent = s;
  b.disabled = rdCheckNext() == null;
  $("#rd-card-of").textContent = `${i + 1} / ${p.units.length}`;
}
// the next line to check after the card's own, from the top again after the last one (null: no other)
function rdCheckNext() {
  const rows = lnRows(), id = (r) => Number(r.dataset.u), at = rows.findIndex((r) => id(r) === RD.line);
  const c = lnCheckRows().filter((r) => id(r) !== RD.line), to = c.find((r) => rows.indexOf(r) > at) || c[0];
  return to ? id(to) : null;
}
// ---------------------------------------------------------------- a row's number → its line on the page
// Outside Edit mode a row's number (↑3, as a LaTeX back-reference) chooses its line and brings the page into sight; in
// ✎ Edit mode (rdBackTo below) it chooses the line and its box in the page area. A polite line says where the focus is.
const rdBottomH = () => (rdPhone() ? 64 : 0);   // the phone's tab bar (as the card keeps free)
const rdTopH = () => $("body > header")?.offsetHeight || 64;
function rdSay(msg) {
  let s = $("#rd-say");
  if (!s) { s = document.createElement("p"); s.id = "rd-say"; s.className = "rd-sr"; s.setAttribute("aria-live", "polite"); $("#mg-viewer").append(s); }
  s.textContent = msg;
}
function rdFlash(el) {
  el.classList.remove("rd-flash"); void el.offsetWidth; el.classList.add("rd-flash");
  clearTimeout(el._rdFlash); el._rdFlash = setTimeout(() => el.classList.remove("rd-flash"), 1700);
}
// the chosen line: its box on the page and its row (no scrolling)
function rdPick(id) {
  RD.pick = id; rdMarkers();
  $$("#mg-units .mg-unit").forEach((r) => r.classList.toggle("sel", r.dataset.u === String(id)));
}
function rdBack(id) {
  rdPick(id);
  const b = $(`#mg-stage .mg-box[data-u="${id}"]:not([tabindex="-1"])`);
  if (!b || !b.getClientRects().length) {   // no box (Edit off): the page itself comes into sight
    const st = $("#mg-stage"); if (st) scrollTo({ top: Math.max(0, st.getBoundingClientRect().top + scrollY - rdTopH() - 12), behavior: mgrMotion() });
    return;
  }
  const r = b.getBoundingClientRect(), top = rdTopH(), bot = innerHeight - rdBottomH();
  if (r.top < top || r.bottom > bot) scrollTo({ top: Math.max(0, scrollY + r.top - top - Math.max(12, (bot - top - r.height) / 2)), behavior: mgrMotion() });
  rdFlash(b); b.focus({ preventScroll: true });
  rdSay(rdW("backSaid", { text: b.getAttribute("aria-label") || String(id) }));
}
// (✎ Edit mode: a row's number chooses the line and brings its box into sight in the page area, with the focus)
window.rdBackTo = (id) => {
  if (!ED.open) { rdBack(id); return; }
  edPick(id, { fromRow: true });
  ($(`#mg-stage .mg-tr .mg-box[data-u="${id}"]`) || $(`#mg-stage .mg-box[data-u="${id}"]:not([tabindex="-1"])`))?.focus({ preventScroll: true });
};
// Touch: a tap on the outer quarter of the page or a swipe across it turns the page, in the project's direction (dir = +1 the
// right side / a swipe to the left, -1 the left side / a swipe to the right; right to left: the left side is the next page).
// The ◀ ▶ buttons and the ← → keys do the same, so no page turn needs a gesture.
const rdSide = (dir) => mgGo(MG.rtl ? -dir : dir);
const rdTouchScreen = () => rdPhone() || matchMedia("(pointer: coarse)").matches;
function rdTap(e, im) {
  if (Date.now() - (RD.swiped || 0) < 500) return true;   // (the click a swipe may leave behind)
  if (!rdTouchScreen()) return false;
  const r = im.getBoundingClientRect(), fx = (e.clientX - r.left) / (r.width || 1);
  const dir = fx < 0.25 ? -1 : fx > 0.75 ? 1 : 0;
  if (dir) rdSide(dir);
  return !!dir;
}
window.rdTap = rdTap;
// The page's size on a desk (wider than 1000 px): "Fit to screen" shows the whole page in the window under the project's bar,
// "Fit to width" makes it as wide as the column (scroll to read it); the choice is kept in this browser. A strip (a scroll
// comic) always fits the width. The room is measured: from the stage's top (the window scrolled to its top) to the window's
// bottom, less the caption under the page; set as CSS variables through the CSSOM (reader.css uses them).
const RD_FIT = "transapp_page_fit_v1";
function rdFitGet() { try { return localStorage.getItem(RD_FIT) === "width" ? "width" : "page"; } catch (e) { return "page"; } }
function rdFitNow() {
  // (✎ Edit mode: a phone, an upright window and a window under 560 px tall fit the width; a desk under 1000 px wide,
  // without the switch, the screen; else Edit mode's own choice)
  if (ED.open) { if (edPhone() || edShort()) return "width"; if (innerWidth < 1000) return "page"; return edStored().fit; }
  return RD.fit || rdFitGet();
}
function rdFitSet(f) {
  if (ED.open) { ED.fit = f === "width" ? "width" : "page"; edStore(); rdFitRender(); return; }
  try { localStorage.setItem(RD_FIT, f); } catch (e) { /* storage off: this visit only */ }
  RD.fit = f;
  rdFitRender();
}
function rdStrip() { const p = mgCur(); return !!MG.job?.reader?.strip || !!(p?.w && p?.h && p.h / p.w > 2.2); }
function rdFitRender() {
  const v = $("#mg-viewer"), box = $("#mg-fit"); if (!v || !box) return;
  const f = rdFitNow(), strip = rdStrip(), p = mgCur();
  box.hidden = strip;
  box.setAttribute("aria-label", t("lay.fit"));
  $$("#mg-fit button").forEach((b) => { const on = b.dataset.f === f; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); });
  v.classList.toggle("fit-page", f === "page" && !strip);
  if (p?.w && p?.h) v.style.setProperty("--ar", String(p.w / p.h)); else v.style.removeProperty("--ar");
  rdLayout();
}
function rdFitSize() {
  const v = $("#mg-viewer"), st = $("#mg-stage"); if (!v || v.hidden || !st || !st.getClientRects().length) return;
  const top = st.getBoundingClientRect().top + scrollY, bar = $("body > header")?.offsetHeight || 64;
  const cap = st.querySelector("figcaption"), capH = cap ? cap.offsetHeight + parseFloat(getComputedStyle(cap).marginTop || 0) : 0;
  const set = (k, px) => { if (v.style.getPropertyValue(k) !== px) v.style.setProperty(k, px); };
  if (ED.open) { edLayout(); return; }   // ✎ Edit mode: its own sizes (row 1, the column, the page's width)
  // the Reader mode button under the page stays in the window with it
  const rr = $("#mg-read-row"), readH = rr && !rr.hidden && rr.getClientRects().length ? rr.offsetHeight + parseFloat(getComputedStyle(rr).marginTop || 0) : 0;
  // never smaller than about half the window: with a tall head (a long note) the page then needs a scroll
  const room = Math.max(Math.round((innerHeight - bar) * 0.55), Math.floor(innerHeight - top - 16));
  set("--rd-room", room + "px"); set("--rd-fit-h", Math.max(120, Math.floor(room - capH - readH)) + "px");
}
// The project's bar keeps one row: while it is too narrow, first the name of the page turning, then those
// of the page size, then those of Previous / Next give way to their icons (data-fold 1 - 3; the names stay for screen
// readers and in the tooltips). A phone has its own rows (reader.css).
function rdBarFold() {
  const bar = $("#mg-viewer .mg-bar"); if (!bar || bar.hidden || !bar.getClientRects().length) return;
  if (rdPhone()) { delete bar.dataset.fold; return; }
  const oneRow = () => {
    const r = [...bar.children].filter((k) => k.getClientRects().length).map((k) => k.getBoundingClientRect());
    return !r.length || Math.max(...r.map((x) => x.top)) < Math.min(...r.map((x) => x.bottom)) - 2;
  };
  for (let n = 0; n <= 3; n++) { if (n) bar.dataset.fold = String(n); else delete bar.dataset.fold; if (oneRow()) return; }
}
function rdLayout() { rdBarFold(); rdFitSize(); rdGrowAll(); }
// The translation boxes grow with their text (reader.css / lines.css: field-sizing, up to about 10 lines); a browser
// without field-sizing gets their height set here, through the CSSOM, after typing and after each drawing
const RD_GROW = !window.CSS?.supports?.("field-sizing", "content");
function rdGrowAll() {
  if (!RD_GROW) return;
  $$("#rd-card textarea[data-tr], #mg-units textarea[data-tr]").forEach((ta) => {
    if (!ta.getClientRects().length) return;
    ta.style.height = "auto"; ta.style.height = Math.ceil(ta.scrollHeight + ta.offsetHeight - ta.clientHeight) + "px";
  });
}
/** a dividing line shows only between two groups that have something to show (Re-read … Delete are all away while a project
 * without a finished page is stopped: two lines stood under each other) */
function rdMenuLines(m) {
  let line = null, any = false;
  for (const x of m.children) {
    if (x.tagName === "HR") { x.hidden = true; if (any) line = x; continue; }
    if (x.hidden || !x.getClientRects().length) continue;
    if (line) line.hidden = RD.files;
    line = null; any = true;
  }
}
// where the menu opened: at ⋯, or at Download beside Reader mode and Edit mode, where it holds the files only
const rdMenuBtn = () => $(RD.files ? "#rd-save" : "#rd-more");
window.rdMenuBtn = rdMenuBtn;
const RD_MENU_IN = ".rd-more-wrap, #rd-save";
// ⋯ its place: under its button, else over it, else beside it, inside the screen between the top bar and the phone's tab bar,
// never on the button (a second press there closes it). The first place that holds the whole menu; where none does, the
// highest one, and the menu scrolls
function rdMenuPlace() {
  const m = $("#rd-menu"), b = rdMenuBtn(); if (m.hidden) return;
  const r = b.getBoundingClientRect(), gap = 6, edge = 10, wide = document.documentElement.clientWidth, nav = $("header .topnav"), bar = $("body > header");
  const low = nav && getComputedStyle(nav).position === "fixed" ? nav.getBoundingClientRect().top : innerHeight;
  const from = Math.max(0, bar ? bar.getBoundingClientRect().bottom : 0) + gap, to = low - gap;
  const full = rdPhone() ? wide - 2 * edge : Math.min(270, wide - 2 * edge), left = r.left - gap - edge, right = wide - edge - r.right - gap;
  const places = [{ w: full, y: Math.max(from, r.bottom + gap), end: to }, { w: full, y: from, end: Math.min(to, r.top - gap), up: true }];
  if (Math.max(left, right) >= 220) { const w = Math.min(full, Math.max(left, right)); places.push({ w, y: from, end: to, x: right >= left ? r.right + gap : r.left - gap - w, side: true }); }
  const was = m.scrollTop;
  m.style.maxHeight = "none";
  for (const p of places) { m.style.width = p.w + "px"; p.h = m.offsetHeight; p.room = Math.max(0, p.end - p.y); }
  const p = places.find((q) => q.h <= q.room) || places.reduce((a, q) => (q.room > a.room ? q : a)), h = Math.min(p.h, p.room);
  const y = p.up ? p.end - h : p.side ? Math.min(Math.max(r.top, p.y), p.end - h) : p.y;
  m.style.width = p.w + "px"; m.style.maxHeight = h + "px"; m.style.top = y + "px";
  m.style.left = (p.x ?? Math.min(Math.max(r.right - p.w, edge), wide - edge - p.w)) + "px";
  m.scrollTop = was;
}
// ⋯ the page and project actions; files: only its downloads, at the button Download
function rdMenu(open, focusBack = false, files = false) {
  if (open) RD.files = files;
  const m = $("#rd-menu"), b = rdMenuBtn();
  m.hidden = !open; m.classList.toggle("files", !!RD.files);
  [$("#rd-more"), $("#rd-save")].forEach((x) => x.setAttribute("aria-expanded", String(open && x === b)));
  popHear();
  if (open) { rdMenuLines(m); rdMenuPlace(); }
  if (open) rdMenuItems()[0]?.focus();
  else if (focusBack) b.focus({ preventScroll: true });   // (a click beside the menu goes on: nothing may move under it)
}
const rdMenuItems = () => [...$("#rd-menu").querySelectorAll(".rd-mi")].filter((x) => x.getClientRects().length && !x.disabled);
function rdWire() {
  $("#rd-more").onclick = () => rdMenu($("#rd-menu").hidden || !!RD.files);
  $("#rd-save").onclick = () => rdMenu($("#rd-menu").hidden || !RD.files, false, true);
  const menu = $("#rd-menu");
  menu.addEventListener("click", (e) => { if (e.target.closest(".rd-mi")) rdMenu(false); });
  menu.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); rdMenu(false, true); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = rdMenuItems(), i = items.indexOf(document.activeElement);
    items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
  });
  popShut({ open: () => !menu.hidden, inside: RD_MENU_IN, shut: () => rdMenu(false, true) });   // (web/app.js)
  document.addEventListener("click", (e) => { if (!menu.hidden && !e.target.closest(RD_MENU_IN)) rdMenu(false); });   // (a click without a press: a script, a screen reader)
  // it stays at its button while the page moves, and closes when the button leaves the screen
  let go = 0;
  const follow = (e) => {
    if (menu.hidden || go || (e?.target instanceof Node && menu.contains(e.target))) return;
    go = requestAnimationFrame(() => { go = 0; if (menu.hidden) return; const q = rdMenuBtn().getBoundingClientRect(); if (!q.height || q.bottom < 0 || q.top > innerHeight) rdMenu(false); else rdMenuPlace(); });
  };
  document.addEventListener("scroll", follow, { capture: true, passive: true }); window.addEventListener("resize", follow);
  if (typeof ResizeObserver === "function") new ResizeObserver(() => follow()).observe(menu);   // (an entry more or less)
  // Tab out of the menu closes it (only when the focus lands outside: a click on an item may leave no focused element)
  menu.closest(".rd-more-wrap")?.addEventListener("focusout", (e) => {
    if (!menu.hidden && e.relatedTarget && !e.relatedTarget.closest?.(RD_MENU_IN)) rdMenu(false);
  });
  $("#rd-m-source").onclick = () => { if (!MG.sourceOpen) mgSourceToggle(); $("#mg-source-toggle").focus(); };
  const st = $("#mg-stage");   // (its boxes, buttons in ✎ Edit mode only: edWire below)
  // a swipe across the page turns it (one finger, mostly sideways; not in ✎ Edit mode, where a touch chooses a line)
  st.addEventListener("touchstart", (e) => { const t = e.touches[0]; RD.touch = e.touches.length === 1 ? { x: t.clientX, y: t.clientY } : null; }, { passive: true });
  st.addEventListener("touchend", (e) => {
    const t0 = RD.touch, t = e.changedTouches[0]; RD.touch = null;
    if (!t0 || !t || MG.boxes || rdZoomed()) return;
    const dx = t.clientX - t0.x, dy = t.clientY - t0.y;
    if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) { RD.swiped = Date.now(); rdSide(dx < 0 ? 1 : -1); }
  });
  // the page size; the room and the bar's row measured again when the window, the top bar or anything above the page changes
  $$("#mg-fit button").forEach((b) => { b.onclick = () => rdFitSet(b.dataset.f); });
  const relayout = () => { if (!$("#mg-viewer").hidden) rdLayout(); };
  window.addEventListener("resize", relayout);
  if (typeof ResizeObserver === "function") {
    // laid out in the next frame: rdBarFold changes the observed bar's size, which inside the same delivery would end in a
    // "ResizeObserver loop completed with undelivered notifications" error event
    let raf = 0;
    const ro = new ResizeObserver(() => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; relayout(); }); });
    [$("body > header"), ...$$("#mg-viewer > :not(.rd-body):not(.mg-edit)")].forEach((el) => el && ro.observe(el));
  }
  document.fonts?.ready?.then(relayout);
  if (RD_GROW) ["input", "change"].forEach((k) => document.addEventListener(k, (e) => { if (e.target.closest?.("#rd-card, #mg-units")) requestAnimationFrame(rdGrowAll); }));
  // the card
  const body = $("#rd-card-body");
  const push = (e) => { if (e.target.matches?.("textarea, input[data-keep], input[data-scale], select")) rdPush(e.target); };
  body.addEventListener("input", push); body.addEventListener("change", push);
  body.addEventListener("click", (e) => {
    const se = e.target.closest("[data-src-edit]");
    // (showing or hiding the source field changes no line: the row's field follows, as the table's own ✎, with no "input")
    if (se) { const ta = body.querySelector("textarea[data-src]"), row = rdRowOf(ta); ta.hidden = !ta.hidden; if (row) row.hidden = ta.hidden; if (!ta.hidden) ta.focus(); return; }
    const rb = e.target.closest("[data-line-redo]");
    if (rb) { $(`#mg-units [data-line-redo="${rb.dataset.lineRedo}"]`)?.click(); rdPull(); }
  });
  $("#rd-card-close").onclick = () => rdCardClose();
  $("#rd-card-prev").onclick = () => rdCardStep(-1); $("#rd-card-next").onclick = () => rdCardStep(1);
  $("#rd-card").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); rdCardClose(); } });
  // a change in the lines table shows in the card at once
  const units = $("#mg-units");
  const pull = () => { if (RD.line != null) queueMicrotask(() => { rdPull(); rdMarkers(); }); };
  units.addEventListener("input", pull); units.addEventListener("change", pull); units.addEventListener("click", pull);
  // Alt+E: Edit mode open / closed (a modifier key, so typing never switches it; not inside a text field, where Alt+E may
  // type a letter)
  document.addEventListener("keydown", (e) => {
    if (!e.altKey || e.ctrlKey || e.metaKey || e.code !== "KeyE" || $("#manga").hidden || !MG.job || MGR.open || OV.open || mgHiddenBehind()) return;
    if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) return;
    e.preventDefault(); rdEditSet(!ED.open);
  });
  edWire();
}
// ---------------------------------------------------------------- ✎ Edit mode: the full window
// Outside Edit mode the project screen is calm: the page, its turning, the views and the buttons at the page (no
// boxes, tools or lines). Edit mode (the ✎ Edit mode button, Alt+E, "Show" on a spot, "Move the text") is a full window in
// the theme's colours: row 1 the page turning and, always at its right end, Apply · Undo · Redo · 🕘 | Close; row 2 the
// tools, Find and the views; then the page (left; a click on a box chooses its line) and the lines (right; a phone: a
// sheet, and the chosen line's card at the bottom). It has no parts of its own: the project screen's parts move into its
// places (the same elements, so every handler stays) and back when it closes. Closing with changes not applied asks
// once (Apply now · Keep for later · Throw away; Esc stays); a page turn asks Apply now · Throw away. One history entry:
// Back closes it. Esc steps out: a text field → its line → an open drawer, Find or the chosen box → Edit mode closes.
// ED: moved = [element, its place mark] in the order they moved; entry / skip = our history entry and the popstate events
// our own history.back() causes; kept = the changes kept for later ({job, page}); ask = the open question's answer
// function; sheet = the phone's lines sheet open; note = the "Text box added" note's timer.
// card: a new text box's card holds the lines column open (edCard); jump: the page number's open field ({box, f, of, page}).
const ED = { open: false, moved: [], entry: false, skip: 0, kept: null, ask: null, after: null, sheet: false, note: 0, raf: 0, fold: 0, bb: 0, still: 0, at: null, lhand: null, card: false, projView: null, view: null, fit: null, jump: null };
// The sizes, in one place ("page first": the page gets Reader mode's size, the lines column the width that is left).
// phone / short: under `phone` px wide, taller than wide, or so nearly square that the lines column beside it would leave
// an upright page less than `share` of its size = the one-column layout; under `short` px tall = Fit to width,
// no Side by side, the column `shortCol` wide. row(h, touch): row 1's height. rail: the tools' rail. padX: the page area's
// side padding; vpad: above the page; gap: between the pages of Side by side; cap: the caption under each of those;
// col: the column's wish (clamp of min, share × the window's width, max), at least colMin; keep: two pages keep at least this
// share of their width beside the lines, else the window is too narrow for both and the lines fold; strip: a strip's
// width; widthMax: Fit to width in one view at most; beside: from this width on a phone held sideways has the card beside the page
const ED_SIZE = {
  phone: 760, short: 560, share: 0.95, shortCol: 360, rail: 56, railMax: 68, padX: 8, vpad: 0, gap: 12, cap: 22,
  col: [360, 0.36, 520], colMin: 320, keep: 0.7, strip: 820, widthMax: 1400, beside: 560,
  row: (h, touch) => (touch ? Math.max(40, Math.min(48, Math.floor(h * 0.05))) : h >= 1000 ? 48 : h >= 800 ? 40 : 36),   // (a finger: its buttons keep 40)
};
const ED_KEY = "transapp_edit_view_v1";
/** the one-column layout: a phone, any window taller than wide, and a nearly square one (ED_SIZE.share) */
const edPhone = () => {
  const S = ED_SIZE, W = innerWidth, H = innerHeight;
  return W < S.phone || H > W || (H >= S.short && W - S.rail - S.colMin - 2 * S.padX < S.share * 0.7 * (H - S.row(H, edTouch())));
};
const edShort = () => !edPhone() && innerHeight < ED_SIZE.short;
const edTouch = () => matchMedia("(pointer: coarse)").matches;
// Edit mode's own view and page size (apart from the project view's and Reader mode's), kept in this browser; a sample
// keeps them for this visit only
function edStored() {
  if (ED.view == null) {
    let o = {};
    try { o = JSON.parse(localStorage.getItem(ED_KEY) || "{}") || {}; } catch (e) { /* storage off: defaults */ }
    ED.view = ["side", "src", "tr"].includes(o.view) ? o.view : "tr";
    ED.fit = o.fit === "width" ? "width" : "page";
  }
  return { view: ED.view, fit: ED.fit };
}
function edStore() {
  try { localStorage.setItem(ED_KEY, JSON.stringify({ view: ED.view, fit: ED.fit })); } catch (e) { /* storage off: this visit only */ }
}
/** The size rule on a desk for view v ("side" | other) and page size fit: {row, col (0 = folded), pw (a page's width), both
 * (the lines fit beside the pages and take nothing from them)}. */
function edSizes(v, fit, hand = ED.lhand) {
  const S = ED_SIZE, ed = $("#ed"), W = ed?.clientWidth || innerWidth, Ht = ed?.clientHeight || innerHeight;
  const row = S.row(Ht, edTouch()), p = mgCur(), ar = p?.w && p?.h ? p.w / p.h : 0.7, strip = rdStrip();
  const side = v === "side", n = side ? 2 : 1;
  const H = Ht - row - S.vpad - (side ? S.cap : 0);
  const full = strip ? S.strip : H * ar;
  const rail = ED.rail || S.rail, left = W - rail - (n * full + 2 * S.padX + (n - 1) * S.gap);
  const wish = Math.min(S.col[2], Math.max(S.col[0], W * S.col[1]));
  const both = left >= S.colMin && !(side && fit === "width" && !strip);
  const pwAt = (col) => {
    const room = (W - rail - col - 2 * S.padX - (n - 1) * S.gap) / n;
    return Math.max(60, strip ? Math.min(S.strip, room) : fit === "page" ? Math.min(full, room) : n === 1 ? Math.min(room, S.widthMax) : room);
  };
  let col;
  if (hand === "fold") col = 0;
  else if (edShort()) col = S.shortCol;
  else if (hand === "open") col = Math.max(S.colMin, Math.min(wish, left));
  else if (both) col = Math.min(wish, left);
  else col = !side || pwAt(S.colMin) >= S.keep * pwAt(0) ? S.colMin : 0;
  col = Math.floor(col);
  return { row, col, pw: pwAt(col), both };
}
/** The Edit window's sizes (rdFitSize calls it while it is open): row 1, the column (or folded), the page's width. */
function edLayout() {
  const ed = $("#ed"), pa = $("#ed-page"), v = $("#mg-viewer"); if (!ed || !pa || !v) return;
  const S = ED_SIZE, set = (el, k, val) => { if (el.style.getPropertyValue(k) !== val) el.style.setProperty(k, val); };
  edRailFit();
  set(ed, "--ed-rail", ED.rail + "px"); set(ed, "--ed-padx", S.padX + "px"); set(ed, "--ed-gap", S.gap + "px"); set(ed, "--ed-vpad", S.vpad + "px");
  let folded = false;
  if (edPhone()) {
    set(ed, "--ed-pw", Math.max(60, pa.clientWidth) + "px");
    set(document.documentElement, "--ed-row-px", "52px");
  } else {
    const z = edSizes(MG.view, rdFitNow(), ED.card ? "open" : ED.lhand);
    set(ed, "--ed-row", z.row + "px"); set(document.documentElement, "--ed-row-px", z.row + "px");
    set(ed, "--ed-col", z.col + "px"); set(ed, "--ed-pw", z.pw.toFixed(2) + "px");
    folded = z.col === 0;
  }
  ed.classList.toggle("ed-folded", folded);
  const lb = $("#ed-lines-btn");
  if (lb && !edPhone()) lb.setAttribute("aria-expanded", String(!folded));
  edLinesCount();
  edRowFold(); edHeadFold();
  window.msCardHome?.();   // (a text box's card: never in a column that is folded or a sheet that is closed)
  window.drPlace?.();   // (Draw: its stage lies on the page)
}
// the tools' names are never broken inside a word (German, Russian, …): the rail is as wide as the longest word needs, up
// to railMax; a word still too long (and a phone's five buttons) gets smaller letters. -> true when something changed
function edRailFit() {
  const S = ED_SIZE, ed = $("#ed"), bs = $$("#ed-tools :is(#ms-add, #dr-open, #fd-open, .ed-lines-btn)"); if (!ed || !bs.length) return false;
  if (OV.open === "dr-ed" && edPhone()) return false;   // (the row shows Draw's tools: nothing to measure)
  const c = (ED.cv ||= document.createElement("canvas").getContext("2d")); if (!c) return false;
  c.font = `600 11px ${getComputedStyle(bs[0]).fontFamily}`;
  let need = 0;
  const words = (s) => String(s || "").split(/[\s\u00ad\u200b/-]+/)
    .forEach((w) => { if (w && !/[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/.test(w)) need = Math.max(need, c.measureText(w).width); });
  bs.forEach((b) => [...b.childNodes].filter((x) => x.id !== "ed-lines-n").forEach((x) => words(x.textContent)));
  if (!edPhone()) (window.drRailWords?.() || []).forEach(words);   // (Draw's tools take the same place: no other width with them)
  need = Math.ceil(need) + 1;
  const ph = edPhone(), rail = ph ? S.rail : Math.min(S.railMax, Math.max(S.rail, need + 5));   // (5: the rail's own edges, 1 px of air on each side)
  const room = ph ? Math.min(...bs.map((b) => b.clientWidth || 999)) - 4 : rail - 5;
  const fs = need > room ? Math.max(9, Math.floor((110 * room) / need) / 10) : 11, was = ED.rail + "|" + ED.railFs;
  ED.rail = rail; ED.railFs = fs;
  ed.style.setProperty("--ed-rail-fs", fs + "px");
  return was !== rail + "|" + fs;
}
// the head of the lines keeps one row: where its name, the count, "next to check" and the fold do not fit beside each other, the
// count stands alone, or "next to check" while there is a line to check (reader.css .slim). "Unsaved changes on 1 page" is said whole:
// the count of lines makes room for it (.few), then a "next to check" that has none; else it is left to the number on Apply
function edHeadFold() {
  const h = $("#ed-lines .ln-dhead"), t = $("#ln-title"), pg = $("#ln-pages"); if (!h || !t || !h.getClientRects().length) return;
  h.classList.remove("slim", "few", "fewer");
  const foot = t.getBoundingClientRect().bottom;
  const two = () => [...h.children].some((x) => { const r = x.getBoundingClientRect(); return r.height > 0 && r.top >= foot; });
  const cut = () => two() || (!!pg && pg.scrollWidth > pg.clientWidth);
  if (!pg?.textContent) { h.classList.toggle("slim", two()); return; }
  for (const c of ["few", "fewer"]) { if (!cut()) return; h.classList.add(c); }
  if (cut()) { h.classList.remove("few", "fewer"); h.classList.add("slim"); }
}
// row 1 keeps one line: while it is too narrow, first the title goes, then the words of Undo / Redo, then the views take
// their language codes, then "Edit mode" its icon only, then the page size switch; Apply's word is cut last, Close never (a
// phone's row has no such steps: Apply takes the room that is left; Undo and Redo are 40 px wide where its word stays whole)
function edRowFold() {
  const top = $("#ed-top"); if (!top) return;
  const F = ["f1", "f2", "f3", "f4", "f5", "fy", "f6"];   // (fy: why Apply cannot be pressed goes under the row)
  top.classList.remove(...F, "wide");
  // (Close keeps to the row's right edge: a row a little too wide shows as Apply reaching into it, not in scrollWidth)
  const a = $("#mg-apply"), c = $("#ed-close");
  const over = () => top.scrollWidth > top.clientWidth || (!!a && !!c && a.getClientRects().length > 0 && a.getBoundingClientRect().right > c.getBoundingClientRect().left);
  if (edPhone()) {
    const w = $("#mg-apply > span");
    top.classList.add("wide");
    if (over() || (w && w.scrollWidth > w.clientWidth)) top.classList.remove("wide");
    return;
  }
  for (let i = 0; i < F.length && over(); i++) top.classList.add(F[i]);
}
// the folded column's count of ticked lines on the rail's Lines button
function edLinesCount() {
  const b = $("#ed-lines-n"); if (!b) return;
  const n = ED.open && $("#ed")?.classList.contains("ed-folded") && typeof mkCount === "function" && typeof MK !== "undefined" && MK.set && MK.id === MG.job?.id ? mkCount() : 0;
  b.hidden = !n; b.textContent = n ? String(n) : "";
}
/** The lines column shown or folded by hand (the Lines button, L, the head's fold button; a phone: the sheet). Folded they
 * stay so in every view until Edit mode closes; open they stay so too, except beside two pages in a window too narrow for
 * both (edSizes), where they are open for as long as the view stays. */
function edLines(open) {
  if (!ED.open) return;
  if (edPhone()) { edSheet(open ?? !ED.sheet, true); return; }
  const now = !$("#ed").classList.contains("ed-folded");
  ED.lhand = (open ?? !now) ? "open" : "fold"; ED.card = false;   // (the hand's choice counts, also over an open card)
  rdLayout(); edBar();
  if (ED.lhand === "open" && !now) $("#ed-lines")?.focus({ preventScroll: true });
}
/** The lines column is open while a new text box's card stands in it (web/missed.js): `on` opens it, false gives it back as
 * it was, `top` = its place in the list too (edCardBack). What the person chose for it (ED.lhand) stays untouched. The page
 * changes its size with the column: what is in the middle of the page area stays there (a page at its top: the top). Nobody
 * scrolled it meanwhile: it goes back to its very place (ED.pback; a page made smaller cannot stand as low). */
function edCard(on, top = null) {
  if (ED.card === !!on) return;
  ED.card = !!on;
  const pa = $("#ed-page"), col = $("#ed-lines"); if (!ED.open || !pa || !col) return;
  const at = pa.scrollTop, mid = (at + pa.clientHeight / 2) / Math.max(1, pa.scrollHeight), was = pa.scrollHeight, back = ED.pback;
  ED.ltop = on ? col.scrollTop : null;
  rdLayout(); edBar();
  if (pa.scrollHeight !== was) {
    if (!on && back && Math.abs(back.now - at) <= 1 && back.tall === pa.scrollHeight) pa.scrollTop = back.at;
    else if (at > 0) pa.scrollTop = mid * pa.scrollHeight - pa.clientHeight / 2;
  }
  ED.pback = on ? { at, tall: was, now: pa.scrollTop } : null;
  if (top != null) col.scrollTop = top;
}
window.edCard = edCard;
/** The list's place to go back to when the card `c` leaves it: none when the list was scrolled away from the card meanwhile. */
window.edCardBack = (c) => {
  const col = $("#ed-lines"), a = c.getBoundingClientRect(), b = col.getBoundingClientRect();
  return ED.ltop != null && col.contains(c) && (!a.height || (a.top < b.bottom && a.bottom > b.top + edHeadH())) ? ED.ltop : null;
};
/** Edit mode's view: "side" | "src" | "tr" (the lines not applied yet stay; the page area keeps its scroll). */
function edView(v, o = {}) {
  if (!ED.open) return;
  if (v === "side" && (edPhone() || edShort())) return;
  if (MG.view !== v && ED.lhand === "open") ED.lhand = null;
  ED.view = v; if (!o.noStore) edStore();
  if (MG.view !== v) {
    const pa = $("#ed-page"), top = pa?.scrollTop || 0, keep = mgUnitsKeep();
    MG.view = v; mgRender(); mgUnitsBack(keep);
    if (pa) pa.scrollTop = top;
  } else rdLayout();
  if (o.flash) edNote(o.flash, null, 1600);
}
window.edOn = () => ED.open;
/** rtn("selected", 3) = "3 selected": rt() with the form for n ("…one" when the language counts n as one). */
function rtn(key, n, vars) {
  const l = typeof rdLang === "function" ? rdLang() : "en";
  let one = false;
  try { one = new Intl.PluralRules(l).select(Number(n)) === "one" && Number(n) !== 0; } catch (e) { one = l === "en" && Number(n) === 1; }
  const has = (k) => (typeof i18nTableWord === "function" ? i18nTableWord("READER_I18N", READER_I18N, l, k) : READER_I18N[l]?.[k]) != null;
  return rdW(one && has(key + ".one") ? key + ".one" : key, { n, ...vars });
}
// [the part, its place in the window, the part it goes before]. Apply and the history go first (out of the tools' head,
// which then goes into the rail with the tools web/frames.js, missed.js and draw.js keep adding to it). The lines are
// not among them: they live in the lines column (index.html), shown nowhere else; nor are the marked lines' two buttons
// (web/marks.js makes them in the lines' foot).
const ED_PARTS = [
  ["#mg-viewer .mg-bar .rd-turn", "#ed-turn"],
  ["#mg-apply", "#ed-grp"],
  ["#hi-ctl", "#ed-grp"],
  ["#mg-viewer .mg-edit-head", "#ed-tl"],
  ["#mg-fit", "#ed-tr"],
  ["#mg-view", "#ed-tr"],
  ["#rd-body", "#ed-page"],
  ["#ms-hint", "#ed"],
];
function edMoveIn() {
  ED.moved = [];
  for (const [sel, to, before] of ED_PARTS) {
    const el = $(sel), slot = $(to); if (!el || !slot) continue;
    const mark = document.createComment("ed"); el.before(mark);
    const b = before && $(before);
    if (b && b.parentElement === slot) slot.insertBefore(el, b); else slot.append(el);
    ED.moved.push([el, mark]);
  }
}
function edMoveOut() {
  while (ED.moved.length) { const [el, mark] = ED.moved.pop(); if (mark.isConnected) mark.replaceWith(el); }
}
/** Open Edit mode on the page shown (false: it cannot open here: no page, the reader open, a dialog open). */
function edOpen(o = {}) {
  if (ED.open) return true;
  if (!MG.job || !mgCur() || $("#manga").hidden || MGR.open || OV.open) return false;
  ED.open = true; ED.kept = null;
  window.fdClose?.(false);   // (🔍 opens again inside the window, over the lines)
  ED.lhand = null; ED.projView = MG.view;
  const st = edStored(), want = st.view === "side" && !edPhone() && !edShort() && edSizes("side", rdFitNow()).both ? "side" : "tr";
  if (MG.view !== want) { const keep = mgUnitsKeep(); MG.view = want; mgRender(); mgUnitsBack(keep); }
  edMoveIn();
  const ed = $("#ed"); ed.hidden = false;
  document.documentElement.classList.add("ed-on"); $("#mg-viewer").classList.add("ed-open");
  edPhoneSet();
  rdBoxes(true);
  edEntry();
  // the chosen line: none on a desk; a phone opens the card on the next line to check, else line 1
  if (edPhone() && !o.line && !o.spot) {
    const c = lnCheckRows()[0] || lnRows()[0];
    if (c) rdCardOpen(Number(c.dataset.u));
  }
  if (o.line != null) edPick(o.line, { scroll: true, open: true });
  if (!o.keepFocus) (edPhone() && RD.line != null ? $("#rd-card-title") : $("#ed-label"))?.focus({ preventScroll: true });
  edSync(); rdFitRender();
  if (o.line == null) window.msCardSee?.(true);   // (a text box's card that waited with typed words: a browser may forget a hidden list's place)
  return true;
}
/** Close it: with changes not applied, the question first (resolves true once closed). */
async function edClose(o = {}) {
  if (!ED.open) return true;
  if (ED.ask) return false;   // (a question is open: its answer decides)
  // (Back, and it stays open for now: its history entry comes back at once, so the next Back is Edit mode's too)
  if (o.popped && !o.force && (MG.applyRun || kpAny())) { edEntry(); o = {}; }
  if (MG.applyRun && !o.force) return edAfterApply(() => edClose());
  if (kpAny() && !o.force) {
    const a = await edAsk("close");
    if (a === "stay") return false;
    if (a === "apply") { mgApply(); return edAfterApply(() => edClose()); }
    if (a === "keep") ED.kept = { job: MG.job.id, page: MG.page };
    else if (a === "throw") edThrow();
  }
  if (!ED.open) return true;
  edEnd(o.popped);
  return true;
}
/** While 💾 Apply is on its way nothing is asked: its changes are being applied already, and one edit is sent once (web/
 * lines.js mgApply). A way out (Close, Esc, Alt+E, Back; a page turn: projects.js mgLeave) waits for it, the last one asked for counts: applied,
 * it goes on (a change made meanwhile gets the question, with its price); not applied (its price said no to, a failure:
 * the toast says so), Edit mode stays as it is. */
async function edAfterApply(go) {
  if (!MG.applyRun) return false;   // (none was sent: a run took the project a moment ago, and the toast says so)
  const me = ED.after = {};
  edNote(rdW("waitApply"), null, 600000);
  const ok = await MG.applyRun.done.catch(() => false);
  if (ED.after !== me) return !ED.open;
  ED.after = null; edNoteHide();
  if (!ED.open) return true;
  return ok ? go() : false;
}
// (the page is turned while a way out waits for an Apply: the last wish counts, Edit mode stays open)
window.edStay = () => { if (ED.after) { ED.after = null; edNoteHide(); } };
function edEnd(popped = false) {
  ED.open = false;
  ED.after = null; edNoteHide();
  edSheet(false); edBarHide(); window.fdClose?.(false);
  if (OV.open === "dr-ed") ovClose("dr-ed", false);
  rdCardClose(false);
  RD.pick = null;
  rdBoxes(false);
  edJumpSet();
  edMoveOut();
  $("#ed").hidden = true;
  if (ED.projView && MG.view !== ED.projView) { const keep = mgUnitsKeep(); MG.view = ED.projView; mgRender(); mgUnitsBack(keep); }
  ED.projView = null; ED.lhand = null;
  document.documentElement.classList.remove("ed-on", "ed-phone"); $("#mg-viewer").classList.remove("ed-open");
  window.fdPlace?.();
  if (ED.entry) {
    ED.entry = false;
    if (!popped && history.state?.edMode) { ED.skip++; history.back(); }
  }
  edKeptRender();
  rdFitRender();
  $("#rd-edit")?.focus({ preventScroll: true });
}
// the session ends (web/projects.js mgWipe): Edit mode closes at once, without its question (an open one is dropped);
// nothing is kept for later, the account's page goes with everything else
function edWipe() {
  ED.ask?.("stay");
  ED.kept = null;
  if (ED.open) edEnd();
  const t = $("#ed-title"); if (t) { t.textContent = ""; t.title = ""; }   // (the project's name goes with the session)
  $("#ed-spots")?.remove();
}
window.edWipe = edWipe;
// the unsaved changes thrown away, of every page that has some (their lines, moved boxes and the drawing: the page is drawn
// from the project). The question counted the pages that are there: what is kept of a hidden one stays with it
function edThrow() { if (kpOn()) { MG.job.pages.forEach((p) => kpDrop(MG.job.id, p.name)); MG.dirty.clear(); } else MG.dirty.delete(MG.page); mgRender(); }
// one history entry while Edit mode is open: the browser's or the phone's Back closes it
function edEntry() {
  try {
    if (history.state?.edMode) { ED.entry = true; return; }
    history.pushState({ ...(history.state && typeof history.state === "object" ? history.state : {}), edMode: 1 }, "");
    ED.entry = true;
  } catch (e) { ED.entry = false; /* no history here: Close, Esc and Alt+E still close it */ }
}
/** The question's text: how long "Keep for later" lasts. */
function edAskP(kind) {
  return rdW(kind === "turn" ? "askTurn" : "askClose");
}
/** The question: "close" = Apply now · Keep for later · Throw away; "turn" = Apply now · Throw away. Esc, the ✕ or a click
 * beside it = stay. Resolves "apply" | "keep" | "throw" | "stay". Where the changes of several pages go with one Apply
 * (web/collect.js), a turn asks about the drawing alone, and closing about every page with changes. */
function edAsk(kind) {
  const box = $("#ed-ask"), draw = kind === "turn" && kpOn(), n = draw ? 1 : edCount(), p = MG.page + 1;
  $("#ed-ask-h").textContent = !draw && edMany() ? lnTn("pages", MG.dirty.size) : rtn("notApplied", n, { p });
  $("#ed-ask-p").textContent = edAskP(kind);
  btnText($("#ed-ask-apply"), rdW("askApply")); btnText($("#ed-ask-keep"), rdW("askKeep")); btnText($("#ed-ask-throw"), rdW("askThrow"));
  $("#ed-ask-x").setAttribute("aria-label", rdW("askStay")); $("#ed-ask-x").title = rdW("askStay");
  $("#ed-ask-keep").hidden = kind !== "close";
  return new Promise((res) => {
    let done = false;
    const fin = (a) => {
      if (done) return;
      done = true; ED.ask = null; OV.onClose["ed-ask"] = null;
      if (!box.hidden) ovClose("ed-ask");
      res(a);
    };
    ED.ask = fin; ED.askOf = kind; window.edAskWhy();
    OV.onClose["ed-ask"] = () => fin("stay");   // (Esc: web/app.js closes the box)
    ovOpen("ed-ask", true);
    ($("#ed-ask-apply").disabled ? $("#ed-ask-x") : $("#ed-ask-apply")).focus();
  });
}
/** A page turn inside Edit mode that cannot take its changes along (projects.js mgLeave): Apply now · Throw away, then go.
 * Where only a drawing cannot be (web/collect.js), its strokes are saved (free) or thrown away; the lines are kept. */
async function edTurnAsk(go) {
  if (ED.ask) return;
  if (MG.applyRun) { await edAfterApply(go); return; }
  const a = await edAsk("turn");
  if (kpOn()) {
    if (a === "apply") { if (!(await window.drBeforeApply())) return; window.drSaid(); }
    else if (a === "throw") { drDrop(true); lnDirtySet(); }
    else return;
    go(); return;
  }
  if (a === "apply") { mgApply(); await edAfterApply(go); return; }
  if (a === "throw") MG.dirty.delete(MG.page);
  else return;
  go();
}
window.edTurnAsk = edTurnAsk;
/** The question's Apply now follows 💾 Apply (web/lines.js lnApplySet): greyed while a run has the project, the reason in the
 * question's own text; it lights up when the run ends. */
window.edAskWhy = () => {
  const b = $("#ed-ask-apply"), p = $("#ed-ask-p"); if (!b || !ED.ask) return;
  const why = kpOn() && ED.askOf === "turn" ? "" : lnApplyWhy();   // (a page turn: it only saves the drawing, no run keeps it from that)
  b.disabled = !!why;
  p.textContent = edAskP(ED.askOf) + (why ? " " + why : "");
};
/** Are the changes not applied more than the open page's? */
const edMany = () => kpOn() && (MG.dirty.size > 1 || (MG.dirty.size === 1 && !MG.dirty.has(MG.page)));
/** The changes on the page not applied: the changed lines, the moved boxes of other lines, the drawing. */
function edCount() {
  if (!MG.job || !MG.dirty.has(MG.page)) return 0;
  const p = mgCur(), ids = new Set();
  lnRows().forEach((r) => { const u = lnUnitOf(r); if (u && lnRowChanged(r, u)) ids.add(String(u.id)); });
  let n = ids.size;
  const fx = window.frApplyFields?.();
  if (fx) { Object.keys(fx.units || {}).forEach((id) => { if (!ids.has(id)) n++; }); }
  if (typeof drDirty === "function" && drDirty()) n++;
  void p;
  return Math.max(1, n);
}
// the count on Apply (the window's own badge) and the kept line follow every change: soon after an edit, a drag, a key
function edSync() {
  if (ED.raf) return;
  ED.raf = requestAnimationFrame(() => {
    ED.raf = 0;
    const a = $("#mg-apply"); if (!a) return;
    if (ED.open) { const n = edCount() + kpCount(); if (n) a.dataset.c = String(n); else delete a.dataset.c; }
    else delete a.dataset.c;
    edKeptRender(); edFootRender();
    if (ED.open && edRailFit()) rdLayout();   // (the tools' names in another language)
  });
}
// "N changes on page P are not applied · Back to Edit mode" under the two buttons, while they are kept for later
function edKeptRender() {
  const box = $("#ed-kept"); if (!box) return;
  const k = ED.kept;
  if (k && (!MG.job || k.job !== MG.job.id || !(kpOn() ? kpAny() : MG.dirty.has(k.page)))) ED.kept = null;
  const show = !!ED.kept && !ED.open && (kpOn() || MG.page === ED.kept.page);
  box.hidden = !show;
  if (!show) return;
  const s = edMany() ? lnTn("pages", MG.dirty.size) : rtn("notApplied", Math.max(1, edCountKept()), { p: ED.kept.page + 1 });
  if ($("#ed-kept-w").textContent !== s) $("#ed-kept-w").textContent = s;
  $("#ed-kept-go").textContent = rdW("keptGo");
}
/** Back to Edit mode, on a page with changes. */
function edKeptGo() {
  const to = !ED.kept || MG.dirty.has(MG.page) ? null : MG.dirty.has(ED.kept.page) ? ED.kept.page : Math.min(...MG.dirty);
  if (Number.isFinite(to) && to !== MG.page) mgGo(to - MG.page);
  edOpen();
}
function edCountKept() { const was = ED.open; ED.open = true; try { return edCount(); } finally { ED.open = was; } }
// Esc in Edit mode, from a line, the page or the window: the open drawer, Find or the chosen box first, then the window
function edEsc() {
  if (FD_OPEN()) { window.fdClose?.(true); return; }
  if (ED.sheet) { edSheet(false, true); return; }
  if (RD.line != null && edPhone()) { rdCardClose(false); edPick(null); $("#ed-label")?.focus({ preventScroll: true }); return; }
  if (RD.pick != null || FR_SEL()) {
    const id = RD.pick; edPick(null);
    if (id != null) ($(`#mg-stage .mg-tr .mg-box[data-u="${id}"]`) || $(`#mg-stage .mg-box[data-u="${id}"]:not([tabindex="-1"])`))?.focus({ preventScroll: true });
    return;
  }
  edClose();
}
const FD_OPEN = () => typeof FD !== "undefined" && !!FD.open;
const FR_SEL = () => typeof FR !== "undefined" && !!FR.sel;
/** Choose a line in Edit mode (null: none): its box on the page and its row; scroll = bring both into sight (the row in
 * the lines column, the box in the page area; a phone: the card). */
function edPick(id, o = {}) {
  if (id == null) {
    RD.pick = null; rdMarkers();
    if (FR_SEL()) frSelect(null);
    lnRows().forEach((r) => { r.classList.remove("sel"); r.removeAttribute("aria-current"); });
    edBar(); return;
  }
  if (o.open && !edPhone() && $("#ed")?.classList.contains("ed-folded")) { ED.lhand = "open"; rdLayout(); }
  window.frChoose?.(id);
  rdPick(id);
  if (edPhone()) { if (RD.line !== id) rdCardOpen(id); }
  else if (o.scroll !== false) {
    const row = $(`#mg-units .mg-unit[data-u="${id}"]`);
    if (row && !o.fromRow) edInView(row, $("#ed-lines"));
    if (o.focusRow && row) { const ta = row.querySelector("textarea[data-tr]"); (ta && !row.classList.contains("skip") ? ta : row).focus({ preventScroll: true }); }
  }
  if (o.scroll !== false) edBoxInView(id);
  edBar();
}
// an element into sight inside its scrolling box (the page area or the lines column), not the window: one move, up / down
// and sideways together (a second scrollBy stops the first one's motion); the lines column never moves sideways
function edInView(el, box, pad = 16) {
  if (!el || !box) return;
  const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
  const top = b.top + (box === $("#ed-lines") ? edHeadH() : 0) + pad, bot = b.bottom - pad - (box === $("#ed-lines") ? edFootH() : 0);
  const left = b.left + pad, right = b.right - pad;
  const dy = r.top < top ? r.top - top : r.bottom > bot ? Math.min(r.bottom - bot, r.top - top) : 0;
  const dx = box === $("#ed-lines") ? 0 : r.left < left ? r.left - left : r.right > right ? Math.min(r.right - right, r.left - left) : 0;
  return dx || dy ? edMove(box, dy, dx) : null;
}
// the movement to what was chosen (-> where it ends). A browser that draws nothing for a moment can drop a smooth movement on its way: when the
// page stands still short of its place, it is put there without one, unless somebody has scrolled, pressed or typed since
const ED_MOVE = new WeakMap();   // (the scrolling box -> its newest movement)
function edMove(box, dy, dx = 0) {
  const me = {}, how = mgrMotion(), size = () => [box.scrollWidth, box.scrollHeight, box.clientWidth, box.clientHeight].join();
  const to = [Math.max(0, Math.min(box.scrollHeight - box.clientHeight, box.scrollTop + dy)), Math.max(0, Math.min(box.scrollWidth - box.clientWidth, box.scrollLeft + dx))];
  ED_MOVE.set(box, me);
  box.scrollBy({ top: dy, left: dx, behavior: how });
  if (how !== "smooth") return to[0];
  const was = size(), kinds = ["wheel", "pointerdown", "touchstart", "keydown"], stop = () => { if (ED_MOVE.get(box) === me) ED_MOVE.delete(box); };
  kinds.forEach((k) => addEventListener(k, stop, { capture: true, passive: true }));
  let last = null, looks = 0;
  const look = () => {
    const at = [box.scrollTop, box.scrollLeft], there = Math.abs(at[0] - to[0]) <= 2 && Math.abs(at[1] - to[1]) <= 2;
    const mine = ED_MOVE.get(box) === me && ED.open && box.isConnected && size() === was;
    if (mine && !there && ++looks < 40 && String(at) !== String(last)) { last = at; setTimeout(look, 150); return; }   // (still on its way)
    kinds.forEach((k) => removeEventListener(k, stop, { capture: true }));
    if (mine && !there) box.scrollTo({ top: to[0], left: to[1], behavior: "auto" });
  };
  setTimeout(look, 600);
  return to[0];
}
const edPinned = (e) => (e && !e.hidden && getComputedStyle(e).position === "sticky" ? e.offsetHeight : 0);   // (reader.css: not on a low screen with the keyboard up)
const edHeadH = () => edPinned($("#ed-lines .ln-dhead"));
const edFootH = () => edPinned($("#ed-foot"));
// what is free of the page area; a phone: under the Original | Translated switch at its top, over the docked card or left of it
const edBeside = () => !!$("#ed")?.classList.contains("ed-beside");
function edRoom() {
  const a = $("#ed-page").getBoundingClientRect(), sw = edPhone() ? $("#ed-tr")?.getBoundingClientRect() : null, c = edPhone() ? $("#ms-card") || $("#rd-card") : null;
  const card = c && !c.hidden ? c.getBoundingClientRect() : null, side = !!card && edBeside();
  return { left: a.left, right: side ? Math.min(a.right, card.left) : a.right, top: sw && sw.height ? Math.max(a.top, sw.bottom) : a.top,
    bottom: card && !side ? Math.min(a.bottom, card.top) : a.bottom };
}
// how far a chosen box's handles reach outside it (web/frames.css), for a finger with the room around them that is theirs;
// tight: the handles alone, where a small screen has no room for more and the box is too low to hold the bar itself
const edHands = (tight = false) => (matchMedia("(pointer: coarse)").matches ? (tight ? 22 : 30) : 14);
// the chosen box in the page area: a phone centres it with its bar and its handles, a desk scrolls it just into sight
function edBoxInView(id) {
  const b = $(`#mg-stage .mg-tr .mg-box[data-u="${id}"]`) || $(`#mg-stage .mg-box[data-u="${id}"]:not([tabindex="-1"])`) || $(`#mg-stage .mg-box[data-u="${id}"]`);
  const pa = $("#ed-page"); if (!b || !pa) return;
  if (!edPhone()) { edInView(b, pa, 24); return; }
  edCardH();   // (the room under the page for a card that opened just now: without it the last boxes cannot come up above it)
  const r = b.getBoundingClientRect(), a = edRoom(), free = a.bottom - a.top - r.height, bar = $("#ed-bb")?.offsetHeight || 50;
  const hg = edHands(r.height < 2 * bar && free < bar + 2 * edHands() + 8), over = bar + hg + 4;
  const want = a.top + (free >= over + hg + 4 ? over + (free - over - hg - 4) / 2 : free >= over ? Math.max(4, free - over) : Math.max(12, free / 2));   // (a low room: the bar under the box)
  // (the card beside the page: sideways too, as far as the box and its handles need)
  const l = r.left - hg - 4, e = r.right + hg + 4;
  edMove(pa, r.top - want, !edBeside() ? 0 : l < a.left ? l - a.left : e > a.right ? Math.min(e - a.right, l - a.left) : 0);
}
/** A new text box's outline into the free part of the page area; one that is in sight there stays where it is. */
window.edSee = (el) => {
  const pa = $("#ed-page"); if (!ED.open || !el || !pa) return;
  if (!edPhone()) {
    const back = ED.pback, still = back && Math.abs(back.now - pa.scrollTop) <= 1, to = edInView(el, pa, 8);
    if (still && to != null) back.now = to;   // (moved for the box, not by a hand)
    return;
  }
  edCardH();
  // (a movement still on its way ends here: what it was about to carry out of sight only looks as if it were in sight)
  ED_MOVE.delete(pa); pa.scrollTo({ top: pa.scrollTop, left: pa.scrollLeft, behavior: "auto" });
  const r = el.getBoundingClientRect(), a = edRoom(), h = a.bottom - a.top - r.height;
  const dy = r.top < a.top + 4 || r.bottom > a.bottom - 4 ? r.top - a.top - Math.max(4, h / 2) : 0;
  const dx = !edBeside() ? 0 : r.left < a.left + 4 ? r.left - a.left - 4 : r.right > a.right - 4 ? Math.min(r.right - a.right + 4, r.left - a.left - 4) : 0;
  if (dx || dy) edMove(pa, dy, dx);
};
// ---- the phone: rows of its own, the lines as a sheet, the card at the bottom; the window takes the height the keyboard
// leaves (visualViewport)
function edPhoneSet() {
  const ph = ED.open && edPhone();
  document.documentElement.classList.toggle("ed-phone", ph);
  if (!ph) edSheet(false); else $("#ed-lines-btn")?.setAttribute("aria-expanded", String(ED.sheet));
  edVv();
}
function edVv() {
  const ed = $("#ed"); if (!ed) return;
  const vv = window.visualViewport;
  if (!ED.open || !vv || !edPhone()) { ed.style.removeProperty("--ed-vh"); ed.style.removeProperty("--ed-vtop"); ed.classList.remove("ed-kb", "ed-beside"); return; }
  // the keyboard is up: much less height than the window. Zoomed in with two fingers the screen shows less of the window too,
  // but the window keeps its size and its place, and the fingers choose what is seen of it
  const all = Math.max(innerHeight, document.documentElement.clientHeight), h = vv.height * (vv.scale || 1), kb = h < all * 0.75, zoom = rdZoomed() && !kb;
  ed.style.setProperty("--ed-vh", Math.round(!zoom ? vv.height : Math.abs(h - all) < 4 ? all : h) + "px");
  ed.style.setProperty("--ed-vtop", (zoom ? 0 : Math.round(vv.offsetTop)) + "px");
  const was = ed.classList.contains("ed-kb"), grew = kb && h < ED.vvh - 1; ED.vvh = h;
  ed.classList.toggle("ed-kb", kb);
  // (typing in the lines sheet: the field stays in sight in the room that is left, also when the keyboard grows)
  if ((kb !== was || grew) && ED.sheet) requestAnimationFrame(() => { const f = document.activeElement; if (ED.sheet && f?.matches("#ed-lines :is(textarea, input, select)")) edInView(f, $("#ed-lines"), 8); });
  // a phone held sideways: the chosen line's card beside the page area (with the keyboard up at the bottom, as wide as the screen)
  ed.classList.toggle("ed-beside", !kb && innerWidth >= ED_SIZE.beside && innerWidth > innerHeight && innerHeight < ED_SIZE.short);
}
// the sheet's grey handle, in its pinned head: a tap closes the lines, and so does pulling the handle or the head down
function edGrabWire() {
  const col = $("#ed-lines"), head = col?.querySelector(".ln-dhead"); if (!head || $("#ed-grab")) return;
  const g = document.createElement("div"); g.id = "ed-grab"; g.className = "ed-grab"; g.setAttribute("aria-hidden", "true"); head.prepend(g);
  let d = null, moved = 0;
  head.addEventListener("pointerdown", (e) => { if (ED.sheet && e.isPrimary && !(e.button > 0) && !e.target.closest("button")) d = { id: e.pointerId, y: e.clientY, t: e.timeStamp, on: false, mouse: e.pointerType === "mouse", held: false }; });
  head.addEventListener("mousedown", (e) => { if (d?.mouse) e.preventDefault(); });   // (WebKit selects the words around the head all the same)
  head.addEventListener("pointermove", (e) => {
    if (!d || e.pointerId !== d.id) return;
    if (e.buttons) d.held = true;
    else if (d.held && e.pointerType !== "touch") { d = null; col.style.transition = col.style.transform = ""; return; }   // (let go where nobody heard it)
    const dy = e.clientY - d.y;
    if (!d.on) { if (dy < 6) return; d.on = true; try { head.setPointerCapture(d.id); } catch (err) { /* let go already */ } }
    col.style.transition = "none"; col.style.transform = `translateY(${Math.max(0, dy)}px)`;
  });
  const end = (e) => {
    if (!d || e.pointerId !== d.id) return;
    const { on, y, t } = d, dy = e.clientY - y; d = null;
    if (!on) return;
    moved = Date.now(); col.style.transition = col.style.transform = "";
    if (e.type === "pointerup" && (dy > 70 || (dy > 24 && e.timeStamp - t < 250))) edSheet(false, true);
  };
  window.addEventListener("pointerup", end); window.addEventListener("pointercancel", end);   // (a mouse is let go outside the head too)
  g.onclick = () => { if (ED.sheet && Date.now() - moved > 300) edSheet(false, true); };
}
function edSheet(open, focusBack = false) {
  const was = ED.sheet;
  ED.sheet = !!open && ED.open && edPhone();
  $("#ed")?.classList.toggle("ed-sheet", ED.sheet);
  if (edPhone()) $("#ed-lines-btn")?.setAttribute("aria-expanded", String(ED.sheet));   // (a desk's column: edLayout)
  if (ED.sheet && !was) $("#ed-lines")?.focus({ preventScroll: true });
  if (!ED.sheet && was && focusBack) $("#ed-lines-btn")?.focus({ preventScroll: true });
}
// ---- the bar over the chosen box: "Line n · ← ↑ ↓ → · A− 100 % A+ · ↺ Text box: automatic". It floats 8 px above the box
// (below it when there is no room), stays inside the page area, hides while a box is dragged and follows the page's scrolling
function edBar() {
  if (ED.bb) return;
  ED.bb = requestAnimationFrame(() => { ED.bb = 0; edBarDraw(); });
}
// a phone: the docked card's height (the line card's, a text box's or a spot's over it), so the page can scroll its last boxes
// up above it (reader.css --ed-card-h; a card beside the page takes no height)
function edCardH() {
  const ed = $("#ed"), c = $("#rd-card"); if (!ed) return;
  const ph = ED.open && edPhone() && OV.open !== "dr-ed", on = !!(ph && c && !c.hidden), k = ph && $("#ms-card");
  const h = (on || k) && !edBeside() ? Math.ceil(Math.max(on ? c.getBoundingClientRect().height : 0, k ? k.getBoundingClientRect().height : 0)) + "px" : "0px";
  if (ed.style.getPropertyValue("--ed-card-h") !== h) ed.style.setProperty("--ed-card-h", h);
  ed.classList.toggle("ed-carded", on);
  ed.classList.toggle("ed-tight", h !== "0px" && ed.classList.contains("ed-kb") && ed.clientHeight - 52 - parseFloat(h) < 100);
}
// a phone: a page arrow that would lie over the chosen box (its handles too), its bar or a text box's card steps aside
function edArrows(...rects) {
  rects.push($("#ms-card")?.getBoundingClientRect());
  for (const s of ["#mg-prev", "#mg-next"]) {
    const b = $(s); if (!b) continue;
    const a = b.getBoundingClientRect();
    b.classList.toggle("under", edPhone() && rects.some((r) => r && a.left < r.right && r.left < a.right && a.top < r.bottom && r.top < a.bottom));
  }
}
/** The bar stands still while its A− / A+ are being pressed: until the mouse leaves it, a finger rests or something else is pressed. */
function edStill(on, touch = false) {
  clearTimeout(ED.still); ED.still = on ? setTimeout(() => { ED.still = 0; edBar(); }, touch ? 1500 : 6e5) : 0;
}
function edBarHide() { const b = $("#ed-bb"); if (b) b.hidden = true; edArrows(); }
function edBarDraw() {
  edCardH();
  const bar = $("#ed-bb"), pa = $("#ed-page"); if (!bar || !pa) return;
  const k = ED.open && typeof FR !== "undefined" ? FR.sel || (RD.pick != null ? `u:${RD.pick}` : null) : null;
  const el = k && ($(`#mg-stage .mg-tr .fr-box[data-k="${k}"]`) || $(`#mg-stage .fr-box[data-k="${k}"]`)
    || $(`#mg-stage .mg-tr .mg-box[data-u="${k.slice(2)}"]`) || $(`#mg-stage .mg-box[data-u="${k.slice(2)}"]`));
  if (!el || MG.view === "src" || (typeof FR !== "undefined" && FR.drag) || OV.open === "dr-ed" || (typeof MS !== "undefined" && MS.adding)
    || (edPhone() && $("#ms-card"))) { bar.hidden = true; edArrows(); return; }
  const id = Number(k.slice(2)), sig = k + "|" + (typeof rdLang === "function" ? rdLang() : "");
  if (bar.dataset.k !== sig) {
    bar.dataset.k = sig;
    const arrows = [["ArrowLeft", "left", "←"], ["ArrowUp", "up", "↑"], ["ArrowDown", "down", "↓"], ["ArrowRight", "right", "→"]]
      .map(([key, w, a]) => `<button type="button" class="ed-bb-b" data-ed-nudge="${key}" aria-label="${esc(typeof ft === "function" ? ft("nudge." + w) : w)}" title="${esc(typeof ft === "function" ? ft("nudge." + w) : w)}">${a}</button>`).join("");
    bar.innerHTML = `<b class="ed-bb-n">${esc(rdW("bbLine", { n: id }))}</b><span class="ed-bb-d" aria-hidden="true"></span>`
      + `<span class="ed-bb-g" role="group" aria-label="${esc(rdW("bbMove"))}">${arrows}</span>`
      + `<span class="ed-bb-d" aria-hidden="true"></span><span class="ed-bb-g" role="group" aria-label="${esc(rdW("bbSize"))}">`
        + `<button type="button" class="ed-bb-b" data-ed-size="-1" aria-label="${esc(t("unit.sizeLess"))}" title="${esc(t("unit.sizeLess"))}">A−</button>`
        + `<output class="ed-bb-pc" id="ed-bb-pc"></output>`
        + `<button type="button" class="ed-bb-b" data-ed-size="1" aria-label="${esc(t("unit.sizeMore"))}" title="${esc(t("unit.sizeMore"))}">A+</button></span>`
        + `<span class="ed-bb-d ed-bb-autod" aria-hidden="true"></span><button type="button" class="ed-bb-b ed-bb-auto" data-ed-auto="${id}">↺ <span>${esc(rdW("bbAuto"))}</span></button>`;
    bar.setAttribute("aria-label", rdW("bbLine", { n: id }));
  }
  const f = $(`#mg-units input[data-scale="${id}"]`), pc = $("#ed-bb-pc");
  if (pc) pc.textContent = (f ? lnPct(f.value) : 100) + " %";
  const u = mgCur()?.units?.find((x) => x.id === id), hand = !!(u && typeof frUnitBox === "function" && frUnitBox(u, mgCur()).hand);
  bar.querySelectorAll(".ed-bb-auto, .ed-bb-autod").forEach((x) => { x.hidden = !hand; });
  bar.querySelectorAll("[data-ed-size]").forEach((x) => { x.disabled = !f || f.disabled; });
  const sent = el.classList.contains("sent");
  bar.querySelectorAll("[data-ed-nudge]").forEach((x) => { x.disabled = sent; });
  // the place: over the box, clamped to the page area (its scroll does not move the bar's frame: #ed is the frame)
  bar.hidden = false;
  const a = edRoom(), r = el.getBoundingClientRect(), w = bar.offsetWidth, h = bar.offsetHeight;
  if (r.bottom < a.top || r.top > a.bottom || r.right < a.left || r.left > a.right) { bar.hidden = true; edArrows(); return; }
  // (clear of the box's handles, which stand outside it; nearer to them where it would find no room else: neither over nor
  // under the box, nor beside it, nor in it)
  const far = edHands(), beside = (d) => (r.right + d + w <= a.right - 4 ? r.right + d : r.left - d - w >= a.left + 4 ? r.left - d - w : null);
  const hg = edHands(r.height < 2 * h && beside(far) == null && r.top - h - far < a.top + 4 && r.bottom + far + h > a.bottom - 4);
  let top = r.top - h - hg, left = Math.min(Math.max(a.left + 4, r.left + r.width / 2 - w / 2), Math.max(a.left + 4, a.right - w - 4));
  if (top < a.top + 4) top = r.bottom + hg;
  if (top + h > a.bottom - 4) {
    // (no room over a tall box nor under it: at the foot of the page area where that leaves its lower handles free, else beside
    // it at the middle of what is seen of it, else inside it above its lower handles while half of it stays in sight)
    top = Math.max(a.top + 4, a.bottom - h - 4);
    if (top < r.bottom + hg - 4) {
      const x = beside(hg);
      if (x != null) { left = x; top = Math.max(a.top + 4, Math.min(top, (Math.max(r.top, a.top) + Math.min(r.bottom, a.bottom) - h) / 2)); }
      else if (r.height >= 2 * h) top = Math.max(a.top + 4, Math.min(top, r.bottom - h - 4));
    }
  }
  const e = $("#ed").getBoundingClientRect(), mid = [k, Math.round((r.left + r.right) / 2), Math.round((r.top + r.bottom) / 2)];
  // (pressed again and again, A− / A+ stay under the pointer while the text about its middle grows or shrinks)
  const still = ED.still && ED.at && mid[0] === ED.at[0] && Math.abs(mid[1] - ED.at[1]) < 3 && Math.abs(mid[2] - ED.at[2]) < 3;
  if (still) [left, top] = [bar.getBoundingClientRect().left, bar.getBoundingClientRect().top]; else { ED.at = mid; edStill(false); }
  bar.style.transform = `translate(${Math.round(left - e.left)}px, ${Math.round(top - e.top)}px)`;
  edNoteClear();
  edArrows({ left: r.left - hg, right: r.right + hg, top: r.top - hg, bottom: r.bottom + hg }, { left, right: left + w, top, bottom: top + h });
}
// a note at the top centre of the page area ("Text box added as line n · Undo"), for a few seconds; of = the page and its
// steps it is about (edStep): it goes when another page is shown or the page has another step (being lettered is none)
const edStep = () => { const p = mgCur(); return JSON.stringify([MG.job?.id, p?.name, p?.hist?.n, !!p?.hist?.redo]); };
function edNoteHide() { clearTimeout(ED.note); ED.noteOf = ""; const n = $("#ed-note"); if (n) n.hidden = true; }
function edNote(text, undo, ms = 8000, of = "") {
  const n = $("#ed-note"); if (!n) return;
  clearTimeout(ED.note); ED.noteOf = of;
  $("#ed-note-w").textContent = text;
  const u = $("#ed-note-undo"); u.hidden = !undo; u.textContent = rdW("noteUndo"); u.onclick = () => { edNoteHide(); undo?.(); };
  n.hidden = false; n.style.top = ""; edNoteClear();
  ED.note = setTimeout(edNoteHide, ms);
}
/** The note stands clear of the bar over the chosen box: at the foot of the page area where the bar has its place. */
function edNoteClear() {
  const n = $("#ed-note"), bar = $("#ed-bb"); if (!n || n.hidden || n.style.top || !bar || bar.hidden) return;
  const r = n.getBoundingClientRect(), b = bar.getBoundingClientRect();
  if (r.left < b.right && b.left < r.right && r.top < b.bottom && b.top < r.bottom) n.style.top = Math.round(edRoom().bottom - r.height - 12 - $("#ed").getBoundingClientRect().top) + "px";
}
window.edNote = edNote;
// "N selected · Let my AI agent do these · Redo with this app · Clear" pinned at the foot of the lines, only while ticked
function edFootRender() {
  const f = $("#ed-foot"); if (!f) return;
  const n = ED.open && typeof mkCount === "function" && typeof MK !== "undefined" && MK.set && MK.id === MG.job?.id ? mkCount() : 0;
  const mk = $("#mk-top");   // (the marked lines' two buttons, web/marks.js: their home is this foot)
  f.hidden = !n && !(ED.open && mk && !mk.hidden);
  $("#ed-foot-n").hidden = !n; $("#ed-foot-clear").hidden = !n;
  const pill = $("#ed-sel-pill"); if (pill) { pill.hidden = !n || !edPhone() || ED.sheet; pill.textContent = n ? rtn("selected", n) : ""; }
  if (!n) return;
  const s = rtn("selected", n); if ($("#ed-foot-n").textContent !== s) $("#ed-foot-n").textContent = s;
  btnText($("#ed-foot-clear"), rdW("selClear"));
}
function edMarksClear() {
  if (typeof MK === "undefined" || !MK.set || typeof mkDo !== "function") return;
  const ops = [];
  Object.entries(MK.set.pages || {}).forEach(([pg, ps]) => Object.entries(ps.lines || {}).forEach(([id, m]) => { if (m.state === "waiting") ops.push({ op: "clear", page: pg, line: Number(id) }); }));
  if (ops.length) mkDo(ops);
}
// the window's own words (rdRender calls it after every drawing while it is open)
function edRender() {
  $("#ed-label-w").textContent = rdW("edit");
  $("#ed-title").textContent = MG.job?.title || MG.job?.name || "";
  $("#ed-title").title = $("#ed-title").textContent;
  btnText($("#ed-close"), rdW("close")); $("#ed-close").title = rdW("closeTitle");
  btnText($("#ed-lines-btn"), lnT("title")); $("#ed-lines-btn").title = rdW("linesTitle");
  $("#ed-page").setAttribute("aria-label", rdW("pageArea"));
  $("#ed-lines").setAttribute("aria-label", lnT("title"));
  const lf = $("#ed-lfold"); if (lf) { lf.setAttribute("aria-label", rdW("linesFold")); lf.title = rdW("linesFold"); }
  // (the views' short labels, as Reader mode's: the language codes, while their row is too narrow for the names)
  const code = (c) => String(c).split(/[-_]/)[0].toUpperCase(), src = code(mgSrc()), dst = code(mgDst());
  $$("#mg-view button").forEach((b) => { b.dataset.short = b.dataset.v === "tr" ? dst : b.dataset.v === "src" ? src : `${src}|${dst}`; });
  if (ED.noteOf && ED.noteOf !== edStep()) edNoteHide();
  edJumpSet();
  edPhoneSet(); edSync(); edBar(); edSpots(); edAddedPaint(); edHeadFold();
}
// ---- the page number in row 1: a press (Enter, Space) makes its first number a field to go to that page. Enter goes there the
// way the arrows go (web/projects.js mgGo), to the last page when the number is too big and to the first when it is too
// small; Esc or a press elsewhere: back, nothing happens
function edJumpSet() {
  const b = $("#mg-pageno"), n = MG.job?.pages.length || 0, on = ED.open && n > 1, j = ED.jump; if (!b) return;
  if (on) { b.setAttribute("role", "button"); b.tabIndex = 0; b.title = rdW("goPage"); } else ["role", "tabindex", "title"].forEach((a) => b.removeAttribute(a));
  $("#ed-turn")?.style.setProperty("--ed-pd", String(n).length);
  if (!j) return;
  if (!on || j.page !== MG.page) edJumpEnd();   // (the page was turned another way)
  else { j.f.setAttribute("aria-label", rdW("goPage")); j.of.textContent = ` / ${n}`; }
}
function edJump() {
  const b = $("#mg-pageno"); if (ED.jump || !b?.hasAttribute("role")) return;
  const box = document.createElement("span"), f = document.createElement("input"), of = document.createElement("span");
  box.className = "ed-jump"; f.id = "ed-jump"; f.type = "text"; f.inputMode = "numeric"; f.autocomplete = "off"; f.enterKeyHint = "go";
  f.value = String(MG.page + 1);
  // (digits only; a Japanese or Korean keyboard's wide ones count, once they are chosen)
  const clean = () => { const v = f.value.normalize("NFKC").replace(/[^0-9]/g, ""); if (v !== f.value) f.value = v; };
  f.addEventListener("input", (e) => { if (!e.isComposing) clean(); });
  f.addEventListener("compositionend", clean);
  // (an iPhone's number keyboard has no Enter: its Done only takes the keyboard away, and that goes to the page)
  f.addEventListener("blur", (e) => { if (ED.jump && document.activeElement !== f) { if (edTouch() && !e.relatedTarget) edJumpGo(); else edJumpEnd(); } });
  box.append(f, of); ED.jump = { box, f, of, page: MG.page };
  b.hidden = true; b.after(box);
  edJumpSet(); f.focus({ preventScroll: true }); f.select();
}
function edJumpEnd(back = false) {
  const j = ED.jump; if (!j) return;
  ED.jump = null; j.box.remove();
  const b = $("#mg-pageno"); b.hidden = false; if (back) b.focus({ preventScroll: true });
}
function edJumpGo() {
  const to = parseInt(ED.jump.f.value, 10); edJumpEnd(true);
  if (!Number.isFinite(to)) return;
  const i = Math.max(1, Math.min(MG.job.pages.length, to)) - 1; if (i !== MG.page) mgGo(i - MG.page);
}
// the page's spots (web/missed.js: letters that may still be in the source language) as amber rows after the last line;
// a row shows its spot (its outline on the page and its card), a click on an outline marks its row
const edSpotList = (p) => (ED.open && p && typeof msPageSpots === "function" && typeof msOn === "function" && msOn() ? msPageSpots(p) : []);
function edSpotShow(p, f, fix = false) {
  const k = f ? msSpotAt(msSpots(), { page: p.name, box: msBoxOf(f) }) : -1; if (k < 0) return;
  edSheet(false);
  msShow(k);
  if (fix) $("#ms-card.ms-spot #ms-fix")?.click();   // (as the button in the spot's card)
}
function edSpots() {
  const col = $("#ed-lines"), foot = $("#ed-foot"); if (!col || !foot) return;
  let box = $("#ed-spots");
  const p = mgCur(), list = edSpotList(p);
  if (!list.length) { box?.remove(); return; }
  if (!box) { box = document.createElement("div"); box.id = "ed-spots"; box.className = "ed-spots"; }
  if (box.nextElementSibling !== foot) col.insertBefore(box, foot);
  const lang = msSrcName(), all = msSpots(), cur = MS.cur && MS.cur.page === p.name ? MS.cur : null;
  const sig = JSON.stringify([p.name, list.map((f) => [msBoxOf(f), f.text]), cur && cur.box, lang, msLang()]);
  if (box.dataset.sig === sig) return;
  const was = box.dataset.cur || "";
  box.dataset.sig = sig;
  box.innerHTML = `<p class="ed-spots-h">${esc(msn("left.page", list.length))}</p>` + list.map((f, i) => {
    const b = msBoxOf(f), k = msSpotAt(all, { page: p.name, box: b }), on = !!(cur && msSameBox(cur.box, b));
    const label = ms("spot.title", { lang, text: String(f.text || "").trim() || ms("spot.noText") });
    return `<div class="ed-spot-r"><button type="button" class="ed-spot${on ? " cur" : ""}" data-ms-k="${k}"${on ? ' aria-current="true"' : ""}>`
      + `<b class="ed-spot-n" aria-hidden="true">${i + 1}</b><span>${esc(label)}</span></button>`
      + `<button type="button" class="ghost sm ed-spot-fix" title="${esc(ms("spot.fixTitle"))}" aria-label="${esc(ms("spot.fix"))} (${i + 1})">${esc(ms("spot.fix"))}</button></div>`;
  }).join("");
  box.querySelectorAll(".ed-spot").forEach((b, i) => { b.onclick = () => edSpotShow(p, list[i]); });
  box.querySelectorAll(".ed-spot-fix").forEach((b, i) => { b.onclick = () => edSpotShow(p, list[i], true); });
  const c = box.querySelector(".ed-spot.cur"); box.dataset.cur = c ? c.dataset.msK : "";
  if (c && box.dataset.cur !== was) edInView(c, col);
}
window.edSpots = edSpots;
// a text box just added (web/missed.js msCardAdd): its row and its box in green for a minute, and a note with Undo
// (the history's own Undo: the addition is one step of the page)
function edAdded(had) {
  const p = mgCur(); if (!ED.open || !p || !had) return false;
  const u = (p.units || []).filter((x) => !had.has(x.id)).sort((a, b) => a.id - b.id)[0]; if (!u) return false;
  ED.added = { job: MG.job.id, page: p.name, id: u.id, t: Date.now() };
  edAddedPaint();
  // (somebody types in another line meanwhile, on a phone in its card: that one stays chosen)
  if (!document.activeElement?.matches?.("#mg-units textarea, #rd-card-body textarea")) edPick(u.id);
  edNote(rdW("added", { n: u.id }), $("#hi-undo") && !$("#hi-undo").disabled ? () => edAddedUndo(MG.job.id, p.name) : null, 8000, edStep());
  return true;
}
// the note's Undo takes back the added box and nothing else: only while that is still the page's newest step (a drawing
// saved, an agent's step since: the page's list of steps opens instead)
async function edAddedUndo(job, page) {
  let s = null;
  try { const h = await window.historySource.get(job, page); s = h?.steps?.[h.cursor - 1]; } catch (e) { /* (not told: nothing is undone) */ }
  if (!ED.open || MG.job?.id !== job || mgCur()?.name !== page) return;
  if (s?.what === "addbox" && s.who === "user") $("#hi-undo").click();
  else if ($("#hi-pop")?.hidden) $("#hi-list-btn").click();
}
window.edAdded = edAdded;
function edAddedPaint() {
  const a = ED.added, p = mgCur();
  const on = !!(a && ED.open && p && MG.job?.id === a.job && p.name === a.page && Date.now() - a.t < 60000);
  if (!on && a && Date.now() - a.t >= 60000) ED.added = null;
  $$("#mg-units .mg-unit.ed-added, #mg-stage .mg-box.ed-added").forEach((x) => { if (!on || Number(x.dataset.u) !== a.id) { x.classList.remove("ed-added"); x.querySelector(".ed-added-w")?.remove(); } });
  if (!on) return;
  const row = $(`#mg-units .mg-unit[data-u="${a.id}"]`);
  if (row) {
    row.classList.add("ed-added");
    let w = row.querySelector(".ed-added-w");
    if (!w) { w = document.createElement("b"); w.className = "ed-added-w"; row.querySelector(".ln-grid")?.after(w); }
    w.textContent = rdW("addedRow");
  }
  $$(`#mg-stage .mg-box[data-u="${a.id}"]`).forEach((x) => x.classList.add("ed-added"));
}
function edWire() {
  // (Apply grew or shrank: its count, a price, "Lettering…": row 1 is folded for it)
  if (typeof ResizeObserver === "function") new ResizeObserver(() => { if (!ED.fold) ED.fold = requestAnimationFrame(() => { ED.fold = 0; if (ED.open) edRowFold(); }); }).observe($("#mg-apply"));
  $("#rd-edit").onclick = () => edOpen();
  $("#ed-close").onclick = () => edClose();
  $("#ed-kept-go").onclick = edKeptGo;
  // the page number (edJump); its field's Enter and Esc are its own, before Draw's, a card's and the window's
  $("#mg-pageno").onclick = edJump;
  $("#mg-pageno").onkeydown = (e) => { if (ED.open && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); if (!e.repeat) edJump(); } };
  addEventListener("keydown", (e) => {
    if (!ED.jump || e.target !== ED.jump.f || e.isComposing || e.keyCode === 229 || (e.key !== "Enter" && e.key !== "Escape")) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (e.key === "Escape") edJumpEnd(true); else if (!e.repeat) edJumpGo();
  }, true);
  document.addEventListener("pointerdown", (e) => { if (ED.jump && !ED.jump.box.contains(e.target)) edJumpEnd(); }, true);
  $("#ed-lines-btn").onclick = () => edLines(); edGrabWire();
  $("#ed-lfold").onclick = () => { edLines(false); $("#ed-lines-btn")?.focus({ preventScroll: true }); };
  // the views and the page size in Edit mode are its own (kept apart from the project view's); Draw, the box bar and a
  // box's move need the translated page: from Original they switch to it first
  $("#mg-view").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-v]"); if (!ED.open || !b) return;
    e.stopImmediatePropagation(); edView(b.dataset.v);
  }, true);
  $("#ed-tools").addEventListener("click", (e) => {
    if (ED.open && MG.view === "src" && e.target.closest("#dr-open")) edView("tr", { flash: langName(mgDst()) });
  }, true);
  $("#ed-foot-clear").onclick = edMarksClear;
  $("#ed-sel-pill").onclick = () => { edSheet(true); requestAnimationFrame(() => { const l = $("#ed-lines"); if (l) l.scrollTop = l.scrollHeight; }); };
  $("#ed-ask-apply").onclick = () => ED.ask?.("apply");
  $("#ed-ask-keep").onclick = () => ED.ask?.("keep");
  $("#ed-ask-throw").onclick = () => ED.ask?.("throw");
  $("#ed-ask-x").onclick = () => ED.ask?.("stay");
  $("#ed-ask").addEventListener("click", (e) => { if (e.target === $("#ed-ask")) ED.ask?.("stay"); });
  // Back: the entry went. A box open over the window (Draw, the question) closes first, as with Esc, and Edit mode stays,
  // with its entry again; else Edit mode closes (with changes not applied its question comes first)
  addEventListener("popstate", (e) => {
    const over = MGR.open && MGR.entry && !e.state?.reading;   // (Reader mode is open and its entry went)
    if (ED.skip > 0) { ED.skip--; if (over) mgrEntry(); return; }   // (closed and opened again before the browser was back)
    if (over) {
      if (OV.open) { mgrEntry(); ovClose(OV.open); } else if (!$("#mgr-keys").hidden) { mgrEntry(); $("#mgr-keys").hidden = true; } else mgrClose(true);
      return;
    }
    if (!ED.open || !ED.entry || e.state?.edMode) return;
    ED.entry = false;
    if (OV.open) { edEntry(); ovClose(OV.open); return; }
    edClose({ popped: true });
  });
  // the box bar's buttons
  $("#ed").addEventListener("click", (e) => {
    const nb = e.target.closest?.("[data-ed-nudge]"); if (nb) { edNudge(nb.dataset.edNudge, true); return; }
    const sb = e.target.closest?.("[data-ed-size]");
    if (sb) {
      const f = $(`#mg-units input[data-scale="${RD.pick ?? FR.sel?.slice(2)}"]`); if (e.detail) edStill(true, e.pointerType !== "mouse");
      if (f && !f.disabled) lnSizeStep(f, Number(sb.dataset.edSize) * LN_SIZE.step); edBar(); return;
    }
    const ab = e.target.closest?.("[data-ed-auto]"); if (ab && typeof frAuto === "function") { frAuto(Number(ab.dataset.edAuto)); edBar(); }
  });
  $("#ed-bb")?.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && ED.still) { edStill(false); edBar(); } });
  // the page: a box chooses its line (its row comes into sight in the lines column; a phone: its card)
  const st = $("#mg-stage");
  st.addEventListener("click", (e) => {
    if (!ED.open) return;
    const b = e.target.closest(".mg-box");
    if (!b) { if (e.target.tagName === "IMG" && e.target.closest(".mg-imgwrap")) edPick(null); return; }   // (beside the boxes: none)
    if (e.target.closest("button")) return;
    e.stopPropagation(); edPick(Number(b.dataset.u));
  }, true);
  st.addEventListener("keydown", (e) => {
    if (!ED.open) return;
    const b = e.target.closest?.(".mg-box"); if (!b || e.target !== b || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault(); e.stopPropagation(); edPick(Number(b.dataset.u), { focusRow: !edPhone(), open: true });
  }, true);
  // a double click on a box: the same (a single click only chooses it)
  st.addEventListener("dblclick", (e) => {
    if (!ED.open) return;
    const b = e.target.closest(".mg-box"); if (!b || e.target.closest("button")) return;
    e.stopPropagation(); edPick(Number(b.dataset.u), { focusRow: !edPhone(), open: true });
  }, true);
  // a row chosen (a click, the focus): its box comes into sight in the page area. A press waits for its release: the
  // chosen row shows its tools and the one before hides them, and that shift under a held button would carry the
  // release elsewhere (a tick on another line would not tick)
  let held = false, heldPick = null, heldRow = null;
  window.edHeld = () => held;
  $("#mg-units").addEventListener("pointerdown", (e) => { if (e.isPrimary && ED.open && e.pointerType === "mouse") held = true; }, true);
  const letGo = () => {
    if (!held) return;
    held = false; const id = heldPick, row = heldRow; heldPick = heldRow = null;
    if (!row) return;
    setTimeout(() => {   // (after the click)
      if (!row.isConnected) return;
      window.lnRowMark?.(row);
      if (id != null && ED.open && RD.pick !== id) edPick(id, { fromRow: true });
    });
  };
  document.addEventListener("pointerup", letGo, true); document.addEventListener("pointercancel", letGo, true);
  addEventListener("blur", letGo);
  $("#mg-units").addEventListener("focusin", (e) => {
    if (!ED.open) return;
    const row = e.target.closest?.(".mg-unit"); if (!row) return;
    if (held) { heldRow = row; heldPick = Number(row.dataset.u); return; }
    const id = Number(row.dataset.u); if (RD.pick === id) return;
    edPick(id, { fromRow: true });
  });
  // the window's keys: Esc steps out; arrow keys move the chosen box (Shift: 10 px); Tab stays inside the window
  document.addEventListener("keydown", (e) => {
    if (!ED.open || OV.open || MGR.open) return;
    if (e.key === "Escape") {
      // (their own Esc first: the history list, the marked lines panel and its ⚙ dialog, a new text box or a spot's card,
      // the Find bar, the last move of the focused box)
      const a = document.activeElement, fb = a?.closest?.(".fr-box");
      if (e.defaultPrevented || !$("#hi-pop")?.hidden || $("#mk-pop:not([hidden])") || $("#mk-dlg:not([hidden])") || (typeof MS !== "undefined" && MS.adding) || $("#ms-card")
        || a?.closest?.("#fd") || (fb && typeof FR !== "undefined" && FR.undo?.k === fb.dataset.k)) return;
      if (a?.closest?.("#mg-units .mg-unit")) return;   // (inside a line's row: web/lines.js lnKey, a field → its row → its box)
      if (/INPUT|TEXTAREA|SELECT/.test(a?.tagName || "")) {
        // (a field's Esc goes to its line: web/lines.js; any other field gives the keyboard back to the window)
        if (!a.closest?.("#mg-units, #rd-card")) { e.preventDefault(); a.blur(); $("#ed-label")?.focus({ preventScroll: true }); }
        return;
      }
      e.preventDefault(); e.stopPropagation(); edEsc(); return;
    }
    if (FR_ARROWS_OK(e) && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "") && !document.activeElement?.closest?.(".fr-box, #mg-units, #rd-card, #fd, .rd-menu, " + ED_OVER)) {
      if (edNudge(e.key, e.shiftKey)) { e.preventDefault(); e.stopPropagation(); }
    }
  }, true);
  // Ctrl + Z / Ctrl + Y on the project screen with Edit mode closed: nothing (the page's history is Edit mode's;
  // web/history.js takes no key already handled)
  document.addEventListener("keydown", (e) => {
    if (ED.open || e.altKey || !(e.ctrlKey || e.metaKey) || !/^[zy]$/i.test(e.key || "")) return;
    const a = document.activeElement;
    if (a && (a.isContentEditable || a.tagName === "TEXTAREA" || a.tagName === "SELECT"
      || (a.tagName === "INPUT" && !/^(checkbox|radio|button|submit|reset|range|color|file|image)$/i.test(a.type || "")))) return;
    if (!$("#manga")?.hidden && MG.job && !MGR.open && !OV.open) e.preventDefault();
  }, true);
  document.addEventListener("keydown", (e) => {
    if (!ED.open || (OV.open && OV.open !== "dr-ed") || e.key !== "Tab" || e.defaultPrevented) return;   // (a card's own Tab cycle took it: web/missed.js msTrapTab, its toast's Undo)
    const list = (box) => [...box.querySelectorAll('button, select, input, textarea, a[href], [tabindex]:not([tabindex="-1"])')]
      .filter((x) => !x.disabled && x.getClientRects().length && !x.closest("[hidden]"));
    // (the marked lines' ⚙ dialog keeps the keyboard while it is open; their panel has its own order and gives the
    // keyboard back to the window at its ends: web/marks.js, both over the window)
    const dlg = $("#mk-dlg:not([hidden])"), ed = dlg || $("#ed"), f = list(ed);
    if (!f.length) return;
    const pop = !dlg && $("#mk-pop:not([hidden])");
    if (pop && pop.contains(document.activeElement)) {
      const g = list(pop), j = g.indexOf(document.activeElement);
      if (e.shiftKey ? j === 0 : j === g.length - 1) { e.preventDefault(); (e.shiftKey ? f[f.length - 1] : f[0]).focus(); }
      return;
    }
    const i = f.indexOf(document.activeElement);
    if (e.shiftKey && (i === 0 || !ed.contains(document.activeElement))) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && (i === f.length - 1 || !ed.contains(document.activeElement))) { e.preventDefault(); f[0].focus(); }
  });
  // R / Alt + R (Reader mode) waits while Edit mode is open
  addEventListener("keydown", (e) => {
    if (!ED.open || OV.open || e.ctrlKey || e.metaKey) return;
    const r = e.code === "KeyR" || e.key === "r" || e.key === "R";
    if (r && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) e.stopPropagation();
  }, true);
  // Reader mode's one-key setting (never while typing): 1 Side by side · 2 Original · 3 Translated · W page size · L lines
  document.addEventListener("keydown", (e) => {
    if (!ED.open || OV.open || MGR.open || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
    const a = document.activeElement;
    if (/INPUT|TEXTAREA|SELECT/.test(a?.tagName || "") || a?.isContentEditable || a?.closest?.(ED_OVER) || (typeof mgrSingleKeys === "function" && !mgrSingleKeys())) return;
    const v = { 1: "side", 2: "src", 3: "tr" }[e.key], k = e.key.toLowerCase();
    if (v) { if (v !== "side" || !(edPhone() || edShort())) { e.preventDefault(); edView(v); } return; }
    if (k === "w") {
      if (!edPhone() && !edShort() && !rdStrip() && innerWidth >= 1000) { e.preventDefault(); rdFitSet(rdFitNow() === "page" ? "width" : "page"); }
      return;
    }
    if (k === "l") { e.preventDefault(); edLines(); }
  });
  // the count, the kept line, the box bar follow the edits
  const ed = $("#ed");
  ["input", "change", "pointerup", "keyup"].forEach((k) => ed.addEventListener(k, () => { edSync(); edBar(); }, true));
  ["add", "delete", "clear"].forEach((m) => {
    const f = MG.dirty[m].bind(MG.dirty);
    MG.dirty[m] = (...a) => { const r = f(...a); edSync(); return r; };
  });
  $("#ed-page").addEventListener("scroll", edBar, { passive: true });
  if (typeof MutationObserver === "function") new MutationObserver(edBar).observe($("#mg-stage"), { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style"] });
  addEventListener("resize", () => {
    if (!ED.open) return;
    edPhoneSet();
    if (MG.view === "side" && (edPhone() || edShort())) edView("tr", { noStore: true });   // (no Side by side there)
    rdFitRender(); edBar();
  });
  window.visualViewport?.addEventListener("resize", () => {
    if (!ED.open) return;
    const kb = () => !!$("#ed")?.classList.contains("ed-kb"), was = kb();
    edVv(); edBar();
    if (kb() !== was && $("#ms-card") && typeof msBoxSee === "function") msBoxSee();   // (the keyboard came or went: less or more room over the text box's card)
  });
  window.visualViewport?.addEventListener("scroll", () => { if (ED.open) edVv(); });
}
// the marked lines' panel and its ⚙ dialog (web/marks.js): over ✎ Edit mode's window, with their own keys
const ED_OVER = "#mk-pop, #mk-dlg";
const FR_ARROWS_OK = (e) => ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey;
// the chosen box moves (1 px, Shift: 10 px; a step button: 10): web/frames.js's own moves, so Esc and Apply see them
function edNudge(key, big) {
  if (typeof FR === "undefined" || typeof frSet !== "function") return false;
  if (ED.open && MG.view === "src" && (FR.sel || RD.pick != null)) {   // (the original is a reference: the translation first)
    const id = RD.pick; edView("tr", { flash: langName(mgDst()) }); if (id != null) edPick(id, { scroll: false });
  }
  const k = FR.sel, p = mgCur(), d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key];
  if (!k || !p || !d || FR.drag) return false;
  const b = frBoxOf(k, p); if (!b || $(`#mg-stage .fr-box.sent[data-k="${k}"]`)) return false;
  const s = big ? 10 : 1, before = FR.undo?.k === k && FR.undo.nudge ? FR.undo : { ...frSnap(k), nudge: true };
  frSet(k, frShift(b, "move", d[0] * s, d[1] * s, p.w, p.h), before);
  edSync(); edBar();
  return true;
}
window.rdRender = rdRender;
window.rdEditSet = rdEditSet;
window.edOpen = edOpen;
window.edClose = edClose;
window.edPick = edPick;

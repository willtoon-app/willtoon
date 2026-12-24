// SPDX-License-Identifier: AGPL-3.0-only
// 🖌 The second round (the app on your own PC, transapp/signs_later.py): a run letters every page with this app's plain letters,
// then the signs and sound effects get better ones, page by page. The project is finished meanwhile: it is read, edited and
// exported. Its detail says what is to come (`signs`: {left, of}). Here:
//   - a page that gets its better signs while it is on the screen (the viewer, Edit mode, the reader, the drawing editor)
//     changes its picture in place: nothing is drawn anew, so the scroll, the zoom, the chosen line, the focus and a
//     half-typed line stay as they are; the picture is loaded and decoded first, so nothing flickers;
//   - a download says once that the signs are still being improved (Export: web/exports.js).
// Loaded after projects.js, whose sgWorks / sgQuiet ask here. The hosted service has no second round.
"use strict";
window.signsLater = (() => {
  const works = (j) => !!j && !inCloud() && !!j.signs && (j.state === "done" || j.state === "awaiting");
  // what a page's new picture changes in its detail, and a line's of it; everything else means the page itself changed
  const PAGE = new Set(["v", "left", "left_rev", "left_pending", "hist", "units"]), LINE = new Set(["fit", "area", "look", "lettering", "facts"]);
  const rest = (o, skip) => JSON.stringify(Object.entries(o || {}).filter(([k]) => !skip.has(k)));
  /** The page as it is drawn (MG.drawn) and as it is now: the same but for its picture? */
  const same = (d, p) => !inCloud() && !!d?.p?.done && !!p.done && d.units.length === p.units.length
    && rest(d.p, PAGE) === rest(p, PAGE) && d.units.every((u, i) => rest(u, LINE) === rest(p.units[i], LINE));
  /** A refresh of the open project (projects.js mgRefresh; `was` = its detail before) that draws nothing anew by itself: only
   * the second round is, or was, at work, and the page in sight is the one drawn. mgShowNew then looks at that page. */
  const quiet = (was) => {
    const j = MG.job, p = mgCur();
    return !!was && !!j && was.id === j.id && was.state === j.state && (works(was) || works(j)) && !!p && MG.drawn?.job === j.id && MG.drawn.page === p.name
      && was.pages.length === j.pages.length && was.pages.every((q, i) => q.name === j.pages[i].name && !!q.done === !!j.pages[i].done)
      && JSON.stringify([was.reader, was.options]) === JSON.stringify([j.reader, j.options]);
  };
  /** Every picture of the page on the screen gets the new one, once that is loaded. */
  async function picture(p) {
    const id = MG.job.id, path = mgPath("out", p), here = () => $$("img[data-dr]").filter((im) => im.dataset.dr === p.name);
    if (!here().length) return;
    let url = mgUrl("out", p);
    try {
      if (accessOn()) url = await accessPicLoad(path);
      const im = new Image(); im.src = url; await im.decode();
    } catch (e) { /* the page's own <img> asks for it then */ }
    // (another project, or a newer picture meanwhile: that one is on its way by itself)
    const now = MG.job?.id === id && MG.job.pages.find((q) => q.name === p.name);
    if (!now || now.v !== p.v) return;
    for (const im of here()) {
      if (im.getAttribute("src") === url) continue;
      if (accessOn()) im.dataset.apic = path;   // (the picture kept in memory is in use: web/access.js)
      im.src = url;
    }
  }
  // what a line's row and its box on the page show of its lettering
  const shown = (u) => JSON.stringify([mgFlagged(u), !!u.fit?.overflow, u.fit?.dir, u.lettering, u.look, lnPctOf(u.scale) === 100 ? 0 : u.fit?.size]);
  /** The viewer's page `d` as drawn, `p` as it is now (same() is true): its picture in place. -> true: nothing else to do. */
  function show(d, p) {
    if (d.p.v !== p.v) { picture(p); window.drPicNew?.(); }
    if (p.units.some((u, i) => shown(u) !== shown(d.units[i]))) return false;   // (its rows once nothing is under the hand: rows)
    MG.drawn.p = p; MG.drawn.units = p.units;
    marks(p);
    return true;
  }
  /** The rows of the lines whose chips changed, with what is typed in them kept (web/lines.js mgRenderUnits). */
  function rows() {
    mgRenderUnits();
    marks(mgCur());
    window.rdRender?.();
  }
  // the boxes and the letter size's hover text follow the new lettering; no box is made anew
  function marks(p) {
    const by = new Map(p.units.map((u) => [String(u.id), u]));
    $$("#mg-stage .mg-box[data-u]").forEach((b) => { const u = by.get(b.dataset.u); if (u) b.classList.toggle("over", mgFlagged(u)); });
    $$("#mg-units .mg-unit").forEach((r) => {
      const u = by.get(r.dataset.u), el = r.querySelector(".ln-size"), px = u?.fit?.size;
      if (el) el.title = t("unit.sizeTitle") + (px ? "\n" + t("unit.nowPx", { px }) : "");
    });
    window.frRender?.();   // (Edit mode: a sign's text box stands where its letters are now)
    window.msSync?.();     // 🔎 what is still in the source language, checked again for the new picture
  }
  /** The reader (web/reader.js): `was` / `key` = what it shows and what it should show. Only the pictures of `pages` are other
   * ones: they change in place. -> false: it draws the page itself. */
  function reader(was, key, pages) {
    if (inCloud() || !was) return false;
    const strip = key.startsWith("strip|"), a = was.split("|"), b = key.split("|"), n = strip ? 2 : 3;
    if (a.length !== b.length || a.some((x, i) => i !== n && x !== b[i])) return false;
    if (!strip) { if (!pages[0].done) return false; if (b[1] !== "src") picture(pages[0]); return true; }
    const from = a[2].split(","), to = b[2].split(",");
    if (from.length !== to.length || from.some((x, i) => x.slice(-1) !== to[i].slice(-1))) return false;   // (a page more is lettered)
    if (b[1] !== "src") pages.forEach((p, i) => { if (from[i] !== to[i] && p.done) picture(p); });
    return true;
  }
  document.addEventListener("DOMContentLoaded", () => {
    $("#mg-download")?.addEventListener("click", () => { if (works(MG.job)) toast(tLater(t, "prog.signs"), false, 7000); });
  });
  return { works, same, quiet, show, rows, reader };
})();

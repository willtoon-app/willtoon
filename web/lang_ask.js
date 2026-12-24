// SPDX-License-Identifier: AGPL-3.0-only
// 🈯 The question on the page language. The first pages clearly speak another language than the one chosen: the run stopped
// before anything was erased or translated, and the project waits (state "awaiting") with other_lang {found, src} in its
// detail. Two buttons in the project's head: change to the language found (its pages are read again from the first), or keep the one chosen. Nothing runs
// or costs anything while it waits. Asked once a project; the answer is ▶ Continue with the language: {src}.
// Loaded after projects.js, which works without it (such a project then waits).
"use strict";
const LANGQ = { busy: "" };   // the project whose answer is on its way
/** Does this project wait for the answer? */
window.langqWaits = (j) => !!j && j.state === "awaiting" && !!j.other_lang;
/** The two languages, {found, src}, or null. */
window.langqOf = (j) => {
  const q = window.langqWaits(j) ? j.other_lang : null;
  return q && typeof q.found === "string" && typeof q.src === "string" && q.found && q.src && q.found !== q.src ? q : null;
};
// projects.js mgRenderHead
window.langqRender = () => {
  const box = $("#langq"), j = MG.job, q = langqOf(j);
  if (!box) return;
  const busy = !!q && LANGQ.busy === j.id, names = q ? { found: langName(q.found), chosen: langName(q.src) } : null;
  const html = q ? `<p id="langq-ask"><b>${esc(t("langq.ask", names))}</b></p>
    <div class="langq-acts"><button type="button" class="primary sm" data-langq="found">${esc(t("langq.change", names))}</button><button
      type="button" class="ghost sm" data-langq="src">${esc(t("langq.keep", names))}</button></div>` : "";
  if (box.dataset.html !== html) {   // (drawn again only when it changed: a poll never takes the focus from a button)
    const had = box.contains(document.activeElement) ? document.activeElement.dataset.langq : "";
    box.dataset.html = html;
    box.innerHTML = html;
    box.querySelectorAll("[data-langq]").forEach((b) => { b.onclick = () => langqAnswer(b.dataset.langq); });
    if (had) box.querySelector(`[data-langq="${had}"]`)?.focus({ preventScroll: true });
  }
  box.querySelectorAll("[data-langq]").forEach((b) => { b.disabled = busy; });
  box.hidden = !q;
};
async function langqAnswer(which) {
  const j = MG.job, q = langqOf(j);
  if (!q || LANGQ.busy) return;   // (pressed twice: one answer)
  LANGQ.busy = j.id;
  window.langqRender();
  const src = which === "found" ? q.found : q.src;
  try {
    await postJSON(`/api/projects/${encodeURIComponent(j.id)}/resume`, { src });
    toast(tLater(t, "toast.resumed"), false, 5000);
  } catch (e) {
    // (answered in another tab or by the person's agent: the project as it is now says so)
    const there = e.status === 409 && ["no_question", "lang_answered", "busy"].includes(e.body?.code);
    if (e.stale) return;
    if (!there && !e.cancelled) toast(() => e.message, true);
  } finally {
    LANGQ.busy = "";
    window.langqRender();
  }
  await mgLoad();
  if (MG.job?.id === j.id) await mgOpen(j.id, true);
}

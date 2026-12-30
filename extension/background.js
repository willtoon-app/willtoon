// SPDX-License-Identifier: AGPL-3.0-only
// A right-click on a comic picture, "Translate this picture into English": the picked picture, and only that, goes into the field of our
// free page in a new tab; the page does the rest, as if the visitor had chosen a file. The English page can go back into the comic.
//
// A job is one such click: { id, tab, frame, src, reach, site, state, hidden (a private window) }. It is kept under the tab that works for
// it (our small page note.html, then our site's page), in the browser's memory only (storage.session), until that tab is closed; the
// picture itself only in `held`, for two minutes at most.
//   state: "first" (the first use: one line says what happens) | "ask" (the picture's address must be allowed) | "sorry" | "big" | "ready" | "given"
"use strict";
if (typeof importScripts === "function") importScripts("picture.js");
const api = globalThis.browser ?? chrome, menus = api.menus || api.contextMenus;
const SITE = "https://willtoon.com", TOOL = "/tools/translate-comic-page", HOLD = 120000;
const held = new Map();
let opening = Promise.resolve();   // (a new tab can ask for its job before the job is written down)

const key = (tab) => "job" + tab;
const jobOf = async (tab) => { await opening; return (await api.storage.session.get(key(tab)))[key(tab)] || null; };
const keep = (tab, job) => api.storage.session.set({ [key(tab)]: job });
api.tabs.onRemoved.addListener((tab) => void api.storage.session.remove(key(tab)));
const lang = () => ({ ko: "ko", ja: "ja" })[api.i18n.getUILanguage().slice(0, 2)] || "en";
const toolPage = () => `${SITE}/${lang()}${TOOL}`;

api.runtime.onInstalled.addListener(() => {
  menus.create({ id: "translate", title: api.i18n.getMessage("menu"), contexts: ["image"], documentUrlPatterns: ["http://*/*", "https://*/*"] }, () => void api.runtime.lastError);
});

menus.onClicked.addListener((info, tab) => { if (info.menuItemId === "translate" && tab?.id >= 0) picked(info, tab); });

async function picked(info, tab) {
  const job = { id: crypto.randomUUID(), tab: tab.id, frame: info.frameId || 0, src: wtPicture.place(info.srcUrl) ? info.srcUrl : "",   // (a picture made by the page itself has no address, or none any more)
    reach: false, site: "", state: "ready", hidden: !!tab.incognito };
  // the picture is remembered in its page (nothing is read yet): it may move, and it is where the English page goes back to
  try {
    await api.scripting.executeScript({ target: { tabId: job.tab, frameIds: [job.frame] }, files: ["picture.js", "comic.js"] });
    job.reach = !!(await toComic(job, { do: "mark", src: info.srcUrl || "", el: info.targetElementId }))?.found;
  } catch (e) { /* a page no extension may enter */ }
  const { seen } = await api.storage.local.get("seen");
  if (seen) await fetchInto(job); else job.state = "first";
  if (await again(job)) return;
  const url = job.state === "ready" ? toolPage() : api.runtime.getURL("note.html");
  opening = api.tabs.create({ url, active: true, windowId: tab.windowId, index: tab.index + 1, openerTabId: tab.id }).then((t) => keep(t.id, job)).catch(() => {});
  await opening;
}

const toComic = (job, m) => api.tabs.sendMessage(job.tab, { ...m, id: job.id }, { frameId: job.frame });

const front = async (tab) => { const t = await api.tabs.update(tab, { active: true }); await api.windows.update(t.windowId, { focused: true }).catch(() => {}); };

/** The same picture once more, because the comic was loaded anew: a tab of ours that still has its English page gives it back into the comic,
 *  and no second free page is used. True when that is done (or the page is still being made there: then that tab is shown). */
async function again(job) {
  const print = wtPicture.print(held.get(job.id));
  if (job.state !== "ready" || !job.reach || !print) return false;
  for (const [k, old] of Object.entries(await api.storage.session.get(null))) {
    if (old.state !== "given" || old.hidden !== job.hidden) continue;
    const tab = Number(k.slice(3)), tell = (m) => api.tabs.sendMessage(tab, m, { frameId: 0 }).catch(() => null), r = await tell({ do: "again", print });
    if (!r || (r.data && !(await toComic(job, { do: "show", data: r.data }).catch(() => null))?.ok)) continue;
    held.delete(job.id); await keep(tab, { ...job, src: "", site: "", state: "given" });
    if (r.data) await tell({ do: "shown" });
    await front(r.data ? job.tab : tab).catch(() => {}); return true;
  }
  return false;
}

/** Gets the picture and writes down how that went. */
async function fetchInto(job) {
  let got = { why: "none" };
  const asked = job.state === "ask" || job.state === "no";   // (the comic's page has had its try: not a second request there)
  if (!asked && (job.reach || job.src)) try { got = (await toComic(job, { do: "take", src: job.src })) || got; } catch (e) { /* its page is gone, or no extension may enter it */ }
  const from = wtPicture.place(job.src);
  if (got.why === "none" && from) {
    if (await api.permissions.contains({ origins: [from.at] })) got = await fromAddress(job.src);
    else { if (job.state !== "no") { job.state = "ask"; job.site = from.host; } return; }   // (after a "no" it stays one, until the visitor allows it)
  }
  job.state = got.data ? "ready" : got.why === "big" ? "big" : "sorry";
  if (got.data) { held.set(job.id, got.data); setTimeout(() => held.delete(job.id), HOLD); }
}

/** A picture from an address the visitor has allowed: nothing of the visitor goes with the request (no cookies, no page address). */
async function fromAddress(src) {
  try {
    return await wtPicture.get(src, { credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store" }, 60000);
  } catch (e) { return { why: "none" }; }
}

// ---------------------------------------------------------------- what our two pages may ask for (nobody else is answered)
api.runtime.onMessage.addListener((m, sender, answer) => {
  const tab = sender.tab?.id, url = sender.url || "";
  if (sender.id !== api.runtime.id || sender.frameId !== 0 || !(tab >= 0)) return false;
  const work = url.split(/[?#]/)[0] === api.runtime.getURL("note.html") ? NOTE[m?.want]
    : new URL(url).origin === SITE && new URL(url).pathname.includes(TOOL) ? PAGE[m?.want] : null;
  if (!work) return false;
  jobOf(tab).then((job) => job && work(job, tab, m)).then((a) => answer(a || null), () => answer(null));
  return true;
});

const told = (job) => ({ state: job.state, site: job.site, at: wtPicture.place(job.src)?.at || "" });
const NOTE = {
  state: (job) => told(job),
  /** The button on note.html. `no`: the visitor did not allow the address. */
  async go(job, tab, m) {
    if (!job.hidden) await api.storage.local.set({ seen: true });   // (nothing of a private window is kept)
    if (m.no) job.state = "no";
    await fetchInto(job); await keep(tab, job);
    if (await again(job)) await api.tabs.remove(tab); else if (job.state === "ready") await api.tabs.update(tab, { url: toolPage() });
    return told(job);
  },
};
const PAGE = {
  /** The picture for the field of our page: once, and only for the tab opened for it. */
  async picture(job, tab) {
    if (job.state !== "ready") return null;
    if (!held.has(job.id)) await fetchInto(job);   // (the browser may have put this script to sleep meanwhile)
    const data = held.get(job.id); held.delete(job.id);
    await keep(tab, { ...job, src: "", site: "", state: "given" });
    return data ? { data, back: job.reach } : { lost: true };
  },
  /** The finished page goes over the picture it came from. */
  async show(job, tab, m) {
    if (job.state !== "given" || !job.reach || !wtPicture.unpack(m.data)) return { ok: false };
    let r = null; try { r = await toComic(job, { do: "show", data: m.data }); } catch (e) { /* the comic's page is closed */ }
    if (!r?.ok) return { ok: false };
    await front(job.tab);
    return { ok: true };
  },
};

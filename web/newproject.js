// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: the new-project form (languages, fonts, choices, files and their limits, ▶ Start) and the
// ⏳ Now box at the bottom of the left bar. Loaded after projects.js.

// The form: From / To language, then what depends on them (fonts of the target language, its direction and style choices).
// Defaults: the last choice in this browser, else ⚙ Settings, else the language's own defaults. The target's own fields (font,
// size, direction, caps, honorifics) are remembered per target only when the user changes one of them; ⚙ Settings saved for a
// target clear that memory, so the new defaults show.
function mgFormSaved() { try { return JSON.parse(localStorage.getItem(MG_FORM) || "{}"); } catch (e) { return {}; } }
// first visit (nothing remembered in this browser): Into = the page's language, From = Japanese (Korean for a Japanese page)
// Two options share one form row and must not hide each other. ALL CAPS belongs to the TARGET alone (its profile's `caps`);
// the honorifics select needs the TARGET to have the option AND the SOURCE to print such suffixes — a Spanish, Portuguese,
// German, Russian or Chinese project has titles of address but no -san / -ssi, so the select would do nothing there.
// No new page key: the flags are the profiles' own.
const mgCapsTarget = (c) => (c === "en" || APP.info?.langs?.[c]?.target?.caps === true);
const mgHonorificsTarget = (c) => (c === "en" || APP.info?.langs?.[c]?.target?.honorifics === true);
const mgHonorificsSource = (c) => { const s = APP.info?.langs?.[c]?.source; return s ? s.honorifics !== false : true; };
const mgHonorificsOffered = (src, dst) => mgHonorificsTarget(dst) && mgHonorificsSource(src);
// the languages a project is read in (its source profile in /api/info); every language has one, so this is all fifteen
const mgSrcCodes = (L) => langCodes(L).filter((c) => L[c] && L[c].source);
function mgFirstPair(L) {
  const srcs = mgSrcCodes(L);
  const dst = L[uiLang()] ? uiLang() : APP.info?.default?.dst || "ko";
  const src = srcs.includes(dst === "ja" ? "ko" : "ja") ? (dst === "ja" ? "ko" : "ja") : srcs[0];
  return { src: L[src] ? src : srcs[0], dst: L[dst] ? dst : APP.info?.default?.dst || "ko" };
}
// does this server fetch pages from a link (GET /api/info features.links; the hosted service takes files only)?
const mgLinks = () => !!APP.info?.features?.links;
function mgFillOptions() {
  $("#mg-links-part").hidden = !mgLinks();
  const src = $("#mg-src"), dst = $("#mg-dst"), mdl = $("#mg-model");
  if (src.options.length) return;
  $(".mg-wrap")?.classList.add("nc-ready");   // the "Add a project" screen may show now (newproject.css)
  const L = APP.info?.langs || {}, f = mgFormSaved(), sf = APP.settings?.form || {};
  const opts = langCodes(L).map((c) => `<option value="${esc(c)}">${esc(mgLangOption(c))}</option>`).join("");
  src.innerHTML = mgSrcCodes(L).map((c) => `<option value="${esc(c)}">${esc(mgLangOption(c))}</option>`).join("");
  dst.innerHTML = opts;
  const first = mgFirstPair(L);
  // a remembered From must be a language this app can read: a code in `L` with no source profile is no page reader, so it
  // would leave the select empty and the project with `src: ""`
  src.value = mgSrcCodes(L).includes(f.src) ? f.src : first.src;
  dst.value = L[f.dst] ? f.dst : first.dst;
  if (dst.value === src.value) dst.value = langCodes(L).find((c) => c !== src.value);
  const ms = Object.entries(APP.info?.models || {});
  mdl.innerHTML = ms.map(([k]) => `<option value="${esc(k)}">${esc(mgModelLabel(k))}</option>`).join("");
  if (f.model && ms.some(([k]) => k === f.model)) mdl.value = f.model;
  $("#mg-model-row").hidden = ms.length < 2;
  $("#mg-sfx").checked = f.sfx ?? !!sf.sfx; $("#mg-picture").checked = (f.picture ?? sf.picture) !== false;
  $("#mg-skip").checked = !!(f.skip_plain ?? sf.skip_plain);   // 👀 off unless chosen
  $("#mg-finder").checked = sf.finder !== false;   // 🔍 on unless ⚙ Settings turned it off (not remembered per browser)
  $("#mg-finder-missing").hidden = APP.info?.installed?.finder !== false;   // this machine has not its model files
  $$('input[name="mg-atx"]').forEach((r) => { r.onchange = mgAtxSync; });
  mgAtxFill();
  mgFormLangs();
  window.pfPlaces?.();
}
// 🖼 text on the artwork (transapp/art_text.py): "all" = translate everything, "narration" = speech bubbles and narration
// only. The choice starts from ⚙ Settings › New projects (not remembered per browser, like the finder). With "narration" the
// sound-effects switch has nothing to do (every sound word stays as drawn), so it is off and greyed with a reason.
const mgAtxValue = () => ($('input[name="mg-atx"]:checked')?.value === "narration" ? "narration" : "all");
function mgAtxFill() {
  const v = APP.settings?.form?.art_text === "narration" ? "narration" : "all", r = $(`input[name="mg-atx"][value="${v}"]`);
  if (r) r.checked = true;
  mgAtxSync();
}
function mgAtxSync() {
  const v = mgAtxValue();
  $$("#mg-atx .atx-opt").forEach((l) => l.classList.toggle("on", l.dataset.atx === v));
  const hint = $("#mg-atx-hint"); if (hint) hint.textContent = t(v === "narration" ? "form.artTextNarrationHint" : "form.artTextAllHint");
  const sfx = $("#mg-sfx"), row = sfx?.closest("label"); if (!sfx) return;
  sfx.disabled = v === "narration";
  row?.classList.toggle("atx-dim", sfx.disabled);
  if (row) row.title = sfx.disabled ? t("form.sfxNarration") : "";
}
// after From / To change (and after ⚙ Settings were saved): the target's fonts and style choices, the reader's missing parts
function mgFormLangs(changed) {
  const src = $("#mg-src"), dst = $("#mg-dst"), L = APP.info?.langs || {};
  if (src.value === dst.value) {   // never the same language twice: move the other picker
    const other = (changed === "dst" ? mgSrcCodes(L) : langCodes(L)).find((c) => c !== (changed === "dst" ? dst.value : src.value));
    if (changed === "dst") src.value = other; else dst.value = other;
  }
  const tg = targetOf(dst.value), ts = setTarget(dst.value), f = mgFormSaved(), mine = (f.per || {})[dst.value] || {};
  $("#mg-font").innerHTML = Object.keys(tg.fonts).map((k) => `<option value="${esc(k)}">${esc(fontText(dst.value, k))}</option>`).join("");
  $("#mg-font").value = tg.fonts[mine.font] ? mine.font : tg.fonts[ts.font] ? ts.font : tg.default_font;
  const dirs = tg.directions || ["horizontal"];
  $("#mg-direction-row").hidden = dirs.length < 2;
  $("#mg-direction").innerHTML = dirs.map((d) => `<option value="${esc(d)}">${esc(mgDirLabel(d))}</option>`).join("");
  $("#mg-direction").value = dirs.includes(mine.direction) ? mine.direction : dirs.includes(ts.direction) ? ts.direction : dirs[0];
  const srcSaved = (f.order || {})[src.value];
  $("#mg-order").value = (srcSaved ?? setSource(src.value).rtl ?? sourceOf(src.value).page_rtl) ? "rtl" : "ltr";
  // the row shows when either option does; each option's own label hides alone (a target with honorifics but no caps, or a
  // source with no honorific suffixes, must not take the other option down with it)
  $("#mg-caps-group").hidden = !mgCapsTarget(dst.value);
  $("#mg-hon-group").hidden = !mgHonorificsOffered(src.value, dst.value);
  $("#mg-en-row").hidden = $("#mg-caps-group").hidden && $("#mg-hon-group").hidden;
  $("#mg-caps").checked = mine.caps ?? ts.caps ?? !!tg.caps;
  $("#mg-honorifics").value = mine.honorifics || ts.honorifics || "drop";

  mgSizeSteps(tg.size_factor, mine.size ?? ts.size);
  $("#mg-size").value = String(mine.size ?? ts.size ?? tg.size_factor ?? 1);
  if (!$("#mg-size").value) $("#mg-size").value = "1";
  mgFormTexts();
}
// the letter-size list holds fixed steps; the target's usual size (de 0.85, fr 0.88 …) and a stored size that is not a
// step get their own option in order, else the list falls back to 100 % and the project is lettered too big
function mgSizeSteps(usual, cur) {
  const sel = $("#mg-size");
  sel.querySelectorAll("option.mg-size-x").forEach((o) => o.remove());
  [...new Set([usual, cur].map(Number).filter((v) => v > 0))].forEach((v) => {
    if ([...sel.options].some((o) => +o.value === v)) return;
    const o = document.createElement("option");
    o.value = String(v); o.className = "mg-size-x"; o.dataset.usual = v === Number(usual) ? "1" : "";
    sel.insertBefore(o, [...sel.options].find((x) => +x.value > v) || null);
  });
  mgSizeTexts();
}
function mgSizeTexts() {
  $$("#mg-size option.mg-size-x").forEach((o) => {
    const pct = Math.round(+o.value * 100);
    o.textContent = o.dataset.usual ? t("set.sizeUsual", { pct }) : `${pct} %`;
  });
}
// the form's built words (language and model names, directions, the reader note, the button); also after a language switch,
// which must not touch the choices themselves
const mgLangOption = (c) => { const n = langNative(c), w = langName(c); return n !== w ? `${n} · ${w}` : n; };
const mgModelLabel = (k) => { const m = APP.info?.models?.[k] || {}; return m.default ? t("form.modelDefault", { label: m.label }) : String(m.label ?? k); };
const mgDirLabel = (d) => dirLabel(targetOf($("#mg-dst").value), d);   // (web/app.js: Automatic as the Into language letters it)
function mgFormTexts() {
  const src = $("#mg-src"), dst = $("#mg-dst");
  [...src.options, ...dst.options].forEach((o) => { o.textContent = mgLangOption(o.value); });
  [...$("#mg-model").options].forEach((o) => { o.textContent = mgModelLabel(o.value); });
  [...$("#mg-direction").options].forEach((o) => { o.textContent = mgDirLabel(o.value); });
  [...$("#mg-font").options].forEach((o) => { o.textContent = fontText(dst.value, o.value); });
  mgSizeTexts();
  const ocr = APP.info?.installed?.ocr || {}, engines = sourceOf(src.value).ocr || [], real = engines.find((e) => e !== "vlm" && ocr[e]);
  $("#mg-ocr-note").hidden = !!real;
  $("#mg-ocr-note").textContent = real ? "" : t("form.ocrNote", { lang: langName(src.value) });
  ncTexts();
  mgPagesLine();
  mgAtxSync();   // 🖼 its hint and the sound-effects switch's reason, in the page's language
  window.whoFormTexts?.();   // 🤖 / ✍ who translates (web/who.js): its choice decides the button's words below
  mgGoText();
}
function mgGoText() {
  if (MG.shrinking || !$("#mg-src").options.length) return;   // (bigpics.js: pictures being made smaller say so on the button)
  $("#mg-go").textContent = MG.uploading != null ? t(MG.uploading < 100 ? "form.uploading" : "form.checking", { pct: MG.uploading })
    : window.whoGoLabel?.() || t("form.goPair", { src: langNative($("#mg-src").value), dst: langNative($("#mg-dst").value) });
}
window.mgGoText = mgGoText;
// how many pages one project can have, said under the drop field before files are chosen; no number known, no line
function mgPagesLine() {
  const el = $("#nc-limit"); if (!el) return;
  let n = +(APP.info?.limits?.max_pages) || 0;
  el.textContent = n ? t("form.perProject", { n: n.toLocaleString(uiLang()) }) : "";
  el.hidden = !n;
}
window.mgPagesLine = mgPagesLine;
window.mgFormDefaults = () => { if ($("#mg-src").options.length) { mgAtxFill(); mgFormLangs(); } };
function mgFormOptions() {
  const dst = $("#mg-dst").value, o = { src: $("#mg-src").value, dst, font: $("#mg-font").value, size: +$("#mg-size").value || 1,
    model: $("#mg-model").value, sfx: $("#mg-sfx").checked, picture: $("#mg-picture").checked, rtl: $("#mg-order").value === "rtl" };
  if (!$("#mg-direction-row").hidden) o.direction = $("#mg-direction").value;
  if ($("#mg-strip").value) o.strip = $("#mg-strip").value === "strip";   // left out = decided from the pictures
  if (mgCapsTarget(dst)) o.caps = $("#mg-caps").checked;            // the target's own option: sent on its own
  if (mgHonorificsOffered(o.src, dst)) o.honorifics = $("#mg-honorifics").value;
  // 👀 leave blank and text-only pages out (transapp/looks.py): the local app only (the hosted service does not take it,
  // so the switch is not shown there)
  if (!inCloud()) o.skip_plain = $("#mg-skip").checked;
  o.finder = $("#mg-finder").checked;   // 🔍 the text finder: every build
  o.art_text = mgAtxValue();            // 🖼 text on the artwork: every build
  Object.assign(o, window.whoFormOptions?.() || {});   // 🤖 / ✍ who translates + the style note (web/who.js)
  return o;
}
// own = true: one of the target's own fields changed (font, size, direction, caps, honorifics): remember them for that target
function mgSaveForm(own = false) {
  const o = mgFormOptions(), f = mgFormSaved(), per = { ...(f.per || {}) };
  if (own) {
    // an option the form does not show for this pair keeps what was remembered for the target: the source's own suffixes
    // decide the honorifics select, so switching From to Spanish would otherwise forget a "keep" chosen for a Japanese
    // project, and it would not come back on the way back to Japanese
    const was = per[o.dst] || {};
    per[o.dst] = { font: o.font, size: o.size, direction: o.direction,
                   caps: o.caps !== undefined ? o.caps : was.caps,
                   honorifics: o.honorifics !== undefined ? o.honorifics : was.honorifics };
    if (per[o.dst].caps === undefined) delete per[o.dst].caps;
    if (per[o.dst].honorifics === undefined) delete per[o.dst].honorifics;
  }
  // the reading order is kept per source language, and only when it differs from that language's usual one
  const order = { ...(f.order || {}) }, usual = setSource(o.src).rtl ?? sourceOf(o.src).page_rtl;
  if (o.rtl === !!usual) delete order[o.src]; else order[o.src] = o.rtl;
  // 👀 skip_plain is not in the options on the hosted page (the switch is not shown there): keep what was remembered, as
  // for caps / honorifics above, or a hosted visit would store the key away and lose the choice made in the local app
  try { localStorage.setItem(MG_FORM, JSON.stringify({ src: o.src, dst: o.dst, model: o.model, sfx: o.sfx, picture: o.picture,
    skip_plain: o.skip_plain !== undefined ? o.skip_plain : f.skip_plain, per, order })); }
  catch (e) { /* storage blocked: this visit only */ }
}
// ⚙ Settings were saved (app.js settingsSave): the browser's remembered choices for the targets / sources they changed are
// dropped, then the form shows the new defaults
window.mgFormForget = (targets, sources) => {
  const f = mgFormSaved(), per = { ...(f.per || {}) }, order = { ...(f.order || {}) };
  targets.forEach((c) => delete per[c]); sources.forEach((c) => delete order[c]);
  try { localStorage.setItem(MG_FORM, JSON.stringify({ ...f, per, order })); } catch (e) { /* storage blocked */ }
};

// ---------------------------------------------------------------- new project
function mgRenderFiles() {
  const n = MG.files.length;
  // every file's whole name (the list wraps; a long list scrolls in its own box, style.css .mg-files)
  $("#mg-files").textContent = n ? t(n > 1 ? "files.many" : "files.one", { n, names: MG.files.map((f) => f.name).join(", ") }) : "";
  $("#mg-clear-files").hidden = !n;
  mgFieldSay();
  mgNameRoom($("#mg-title"), $("#mg-new-room"));   // (the form is emptied through here after a start)
}
// The field's own words: the files in the form, their first names, and that more can be added. With none, where one taps and
// has nothing to drop: what to choose, the kinds of files in small print; everywhere else the whole sentence
const NC_TOUCH = matchMedia("(pointer: coarse)"), NC_NAMES = 3;   // (the pointer alone: some phones say that they can hover)
function mgFieldSay() {
  const dz = $("#mg-drop"), n = MG.files.length, pf = typeof pfOn === "function" && pfOn(), two = n > 0 || NC_TOUCH.matches;
  dz.classList.toggle("nc-two", two);
  if (!two) { dz.dataset.i18n = pf ? "pf.drop" : "form.drop"; dz.textContent = t(dz.dataset.i18n); return; }
  delete dz.dataset.i18n;   // (a language pass would write one sentence over the two lines; tSay words them again)
  const big = document.createElement("span"), small = document.createElement("small");
  big.className = "nc-two-big";
  if (n) {
    const names = MG.files.slice(0, NC_NAMES).map((f) => f.name).join(", ") + (n > NC_NAMES ? ", …" : "");
    tSay(big, tLater(t, n > 1 ? "files.many" : "files.one", { n, names })); tSay(small, tLater(t, "form.dropMore"));
  } else {
    // (the picker's own list, so the two never differ: index.html #mg-file)
    const kinds = $("#mg-file").accept.split(",").filter((x) => x[0] === "." && x !== ".tif" && x !== ".willtoon").map((x) => x.slice(1).toUpperCase());
    tSay(big, tLater(t, "form.dropTouch")); small.textContent = ["JPG, PNG, WEBP, GIF, BMP, AVIF", ...kinds, ...(pf ? [".willtoon"] : [])].join(", ");
  }
  dz.replaceChildren(big, small);
}
NC_TOUCH.addEventListener?.("change", mgFieldSay);
document.addEventListener("DOMContentLoaded", mgFieldSay);
// Files came in: the line with their names comes into sight, the languages under it (only when they are not there already),
// and the focus with it: a screen reader says the names, and Tab goes on to Clear, From, Into
function mgToFiles() {
  const el = $("#mg-files");
  if (!el.getClientRects().length) return;   // (the form is not open)
  let from = el.parentElement;
  const px = (k) => parseFloat(getComputedStyle(document.documentElement)[k]) || 0;
  if (from.getBoundingClientRect().top < px("scrollPaddingTop") || $("#mg-dst").getBoundingClientRect().bottom > innerHeight - px("scrollPaddingBottom"))
    from.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  el.focus({ preventScroll: true });
}
// the server's limits (GET /api/info limits): checked here first as a courtesy, so nothing is uploaded in vain; the server
// checks again and is the authority (it also counts the pages inside a zip / PDF)
const MG_PIC = /\.(png|jpe?g|webp|bmp|gif|avif)$/i;
// every kind the server reads: the pictures and transapp/download.py UPLOAD_EXT (archives, PDF, master files); the file
// picker's accept (index.html #mg-file) names the same, the tests compare them. No HEIC / HEIF / JPEG XL: no reader for them
const MG_FILE_KINDS = /\.(png|jpe?g|webp|bmp|gif|avif|zip|cbz|rar|cbr|7z|cb7|epub|pdf|tiff?|psd|psb)$/i;
const mgMB = (b) => (b / 1048576 >= 10 ? Math.round(b / 1048576) : Math.round(b / 104857.6) / 10);
const mgLimitMB = () => +(APP.info?.limits?.max_upload_mb) || 0;
function mgAddFiles(list, seen = false) {   // seen: web/projfile.js took the project files (.willtoon) out already
  if (!seen && window.pfTake?.([...list])) return;
  const all = [...list], ok = all.filter((f) => MG_FILE_KINDS.test(f.name));
  if (ok.length < all.length) toast(tLater(t, "toast.badFiles"), true);
  let big = ok.filter((f) => mgMaxOf(f) && f.size > mgMaxOf(f) * 1048576);
  mgTooBig(big);
  const more = ok.filter((f) => !big.includes(f));
  MG.files.push(...more); mgRenderFiles();
  if (more.length) mgToFiles();
}
const mgMaxOf = (f) => (inCloud() ? cloudMaxMB(f.name) : mgLimitMB());
// files left out for their size: a note each; more than three at once are one note, the first two and how many more (in turns
// they stood for a minute)
function mgTooBig(big) {
  const said = big.map((f) => tLater(t, "toast.tooBig", { name: f.name, size: mgMB(f.size), max: mgMaxOf(f) }));
  if (said.length > 3) toast(() => [...said.slice(0, 2).map((s) => s()), t("ex.backMore", { n: said.length - 2 })].join("\n"), true, 7000);
  else said.forEach((s) => toast(s, true, 7000));
}
// null = fine to upload, else the reason (the form and the files stay as they are). limits.max_upload_mb holds per file (aiohttp
// applies client_max_size to each part of the upload), so the files' sizes were checked one by one in mgAddFiles.
function mgCheckFiles() {
  if (inCloud()) return cloudCheckFiles(MG.files);
  const pics = MG.files.filter((f) => MG_PIC.test(f.name)).length, maxPages = +(APP.info?.limits?.max_pages) || 0;
  if (maxPages && pics > maxPages) return t("srv.tooMany", { n: pics, max: maxPages });
  return null;
}
// true = the form cannot start as it is, and the person was told why
function mgRefused() {
  const long = mgNameTooLong($("#mg-title").value);   // a typed name past the cap: refused here, the box keeps it
  if (long) { toast(long, true, 7000); $("#mg-title").focus(); return true; }
  const why = mgCheckFiles();
  if (why && why !== true) toast(why, true, 8000);
  return !!why;
}
// One press, one project: until this sending has ended a second press starts nothing (a double tap, Enter and a tap, the button
// pressed again during a slow upload). The button is off as long; what decides is this, not the button
async function mgStart() {
  if (MG.starting) return;
  MG.starting = true;
  try { await mgStartOnce(); }
  // (nothing known yet, GET /api/info not answered: the button stays on)
  finally { MG.starting = false; const ins = APP.info?.installed; $("#mg-go").disabled = !!ins && !(ins.layout && ins.lama && ins.llm); }
}
async function mgStartOnce() {
  const urls = $("#mg-urls").value.trim();
  if (!urls && !MG.files.length) { toast(tLater(t, mgLinks() ? "toast.noInput" : "toast.noFiles"), true); return; }
  if (mgRefused()) return;
  // what this sending takes. The form can be filled on while it runs: pages, links and a name that come meanwhile are the next
  // project's
  const files = [...MG.files], title = $("#mg-title").value.trim();
  const fd = new FormData();
  fd.append("urls", urls); fd.append("title", title);
  fd.append("options", JSON.stringify(mgFormOptions()));
  for (const f of files) fd.append("pages", f, f.name);
  const go = $("#mg-go");
  go.disabled = true; MG.uploading = files.length ? 0 : null;
  const show = () => { if (MG.uploading != null) go.textContent = t(MG.uploading < 100 ? "form.uploading" : "form.checking", { pct: MG.uploading }); };
  show();
  try {
    // the cloud: a JSON request, each file PUT to its own presigned link, then …/start (cloud.js), `first` = how many of the
    // pages are taken (web/firstpages.js); locally one form upload
    const r = inCloud() ? await cloudUpload(title, { ...mgFormOptions(), ...window.firstOptions?.(files, mgFormOptions()) }, files, (pct) => { MG.uploading = pct; show(); })
      : await apiUpload("/api/projects", fd, (pct) => { MG.uploading = pct; show(); });
    // only what was sent leaves the form
    const links = urls.split("\n").map((l) => l.trim());
    $("#mg-urls").value = $("#mg-urls").value.split("\n").filter((l) => l.trim() && !links.includes(l.trim())).join("\n");
    if ($("#mg-title").value.trim() === title) $("#mg-title").value = "";
    MG.files = MG.files.filter((f) => !files.includes(f)); mgRenderFiles();
    window.whoFormReset?.();   // (the next project starts from the default choice, without this note)
    mgAtxFill();               // (… and from the default 🖼 text on the artwork)
    toast(tLater(t, "toast.started"));
    MG.uploading = null; mgFormTexts();
    await mgLoad(); await mgOpen(r.id);
    if (MG.job?.id === r.id) $(".mg-main")?.scrollIntoView({ block: "start" });   // (a phone stood at the button's height, far down the new project)
  } catch (e) {
    if (e.stale) return;
    // the files and the name stay; the files line is drawn again (the cloud's upload wrote "⏳ 001.png: 100 %" there)
    mgRenderFiles();
    if (!(inCloud() && cloudStartFailed(e))) toast(tLater(t, "toast.startFail", { msg: e.message }), true, 9000);
  }
  finally {
    MG.uploading = null; mgFormTexts();
  }
}

window.mgAddFiles = mgAddFiles;
// ---------------------------------------------------------------- ⏳ Now: what runs and what waits, with a progress bar,
// at the bottom of the left bar. Built from MG.info.current / .queue + MG.jobs; live from the server's events, with a full sync (the list
// API) at most every 1.5 s and a 5 s fallback while busy; the elapsed time ticks every second.
const mgPageName = (p) => (/^\d+$/.test(p) ? t("now.page", { n: +p }) : t("now.pageNamed", { name: p }));
// its bar: the number of prOf; without one, or before the first percent, it only moves. One page or one sign can take a
// minute, the number stands still that long: a light passes through the filled part, so it never looks stuck. (prTurn lets the
// movement of a bar that is drawn anew go on where it was)
const prTurn = (ms, more = "") => ` data-css="${more}animation-delay:-${Date.now() % ms}ms"`;
const prBar = (j) => { const n = prOf(j).pct;
  return `<div class="progress thin"><div class="mg-now-bar ${n ? `run"${prTurn(2600, `width:${n}%;`)}` : `ind"${prTurn(1400)}`}></div></div>`; };
function mgNowWhat(j) {
  const r = j.redo || [];
  if (r.length) {
    const of = (w) => r.filter((x) => x.what === w).map((x) => mgPageName(x.page));
    const tr = of("translate"), rd = of("read"), ln = of("line");
    // (each kind names its own action: "Redo" means only the page history's redo)
    const say = (kind, l) => (l.length > 4 ? t(`now.${kind}Many`, { n: l.length, list: l.slice(0, 3).join(", ") }) : t(`now.${kind}Few`, { list: l.join(", ") }));
    return [tr.length ? say("redo", tr) : "", rd.length ? say("reread", rd) : "", ln.length ? say("lines", ln) : ""].filter(Boolean).join(" · ");
  }
  return "";   // a normal run of the whole project: nothing to add
}
function mgNowLists() {
  const by = new Map(MG.jobs.map((j) => [j.id, j])), cur = MG.info?.current, q = MG.info?.queue || [];
  let run = cur && mgJobActive(by.get(cur)) ? by.get(cur) : null;
  // the cloud names no current project (each runs on its own): the first one at work is shown as running
  if (!run && inCloud()) run = MG.jobs.find((j) => mgJobActive(j) && j.state !== "queued") || MG.jobs.find(mgJobActive) || null;
  // every page is there, its signs still get better letters: at work until they have them, after what else runs
  const later = MG.jobs.filter(prLater);
  if (!run && later.length) run = later.find((j) => j.id === MG.job?.id) || later[0];
  const wait = q.map((id) => by.get(id)).filter((j) => j && j !== run && mgJobActive(j));
  // active ones the last sync did not list yet (started from another tab a moment ago)
  MG.jobs.forEach((j) => { if (mgJobActive(j) && j !== run && !wait.includes(j)) wait.push(j); });
  wait.push(...later.filter((j) => j !== run));
  const now = Date.now() / 1000;
  // one that waits for its person (its price, a question) has not ended: it stands in the place of "Idle", however long it waits
  const ask = MG.jobs.filter((j) => j.state === "awaiting" && !mgJobActive(j)).sort((a, b) => mgNowEnded(b) - mgNowEnded(a)).slice(0, 3);
  const fin = MG.jobs.filter((j) => !mgActive(j.state) && !prLater(j) && !ask.includes(j) && j.run_started && now - mgNowEnded(j) < 1800)
    .sort((a, b) => mgNowEnded(b) - mgNowEnded(a)).slice(0, 3);
  return { run, wait, ask, fin };
}
// when its work began. Hosted: the Worker's `since`, the same in every tab and known the moment a task is sent (the sealed
// detail still names the run before it then); the time a project waited for an answer (its price) is left out, so the clock
// goes on after it. Your own PC: the run's start
const mgNowSince = (j) => j.since || j.run_started || 0;
// how long a finished project's work took; 0: not told (a step after its end, ↶, began later than that end; a project opened
// from its file was finished somewhere else)
const mgNowTook = (j) => (j.state === "done" && j.finished > Math.max(j.run_started || 0, mgNowSince(j)) ? j.finished - mgNowSince(j) : 0);
// when a run ended: "finished" for a done project (a later rename changes "updated"), else the last change
const mgNowEnded = (j) => (j.state === "done" && j.finished ? j.finished : j.updated || 0);
// While anything runs or waits the box sticks to the bottom of the window: folded it shows the running project
// (on a phone one line: name · stage · bar) and the waiting ones (not on a phone); the recently ended ones only unfolded.
function mgNowRender() {
  const box = $("#mg-now"); if (!box) return;
  box.hidden = !MG.jobs.length;   // (no project yet: nothing to say)
  if (!MG.info) return;
  const { run, wait, ask, fin } = mgNowLists();
  const busy = !!run || wait.length > 0, folded = busy && !MGN.open;
  box.classList.toggle("busy", busy); box.classList.toggle("folded", folded);
  $("#mg-now-count").textContent = busy ? [run ? t("now.running") : "", wait.length ? t("now.waiting", { n: wait.length }) : ""].filter(Boolean).join(" · ") : "";
  const fold = $("#mg-now-fold");
  if (fold) {
    fold.hidden = !busy;
    btnText(fold, t(MGN.open ? "now.less" : "now.more"));
    fold.setAttribute("aria-expanded", MGN.open ? "true" : "false");
  }
  const item = (j, how, i) => {
    const what = mgNowWhat(j), now = Date.now() / 1000;
    let mid = "", s = "";
    if (how === "run") {
      mid = prBar(j);
      // the open project's pages: finished, or not; the one being worked on is a small turning circle
      const pg = MG.job?.id === j.id ? MG.job.pages || [] : [], { at, left } = prPages(pg.length ? MG.job : j);
      if (pg.length) mid += `<div class="now-pages">${pg.map((x, k) => `<span class="now-pg${x.name === at ? " on" : left.has(x.name) ? "" : " done"}"${x.name === at ? prTurn(1000) : ""} title="${esc(mgPageName(String(k + 1)))}"></span>`).join("")}</div>`;
      s = `${mgStatusLine(j)}${prNote(j) && j.state !== "downloading" ? t("view.noteParen", { note: prNote(j) }) : ""}${mgNowSince(j) ? ` · ${fmtTook(Math.max(0, now - mgNowSince(j)))}` : ""}`;
    } else if (how === "wait") s = prLater(j) ? prWord(j) : t(i === 0 && run ? "now.inLineNext" : "now.inLine", { i: i + 1 });
    else s = `${mgNowTook(j) ? t("now.finIn", { state: mgStateName(j.state), took: fmtTook(mgNowTook(j)) }) : mgStateWord(j)} · ${t("now.ago", { took: fmtTook(Math.max(0, now - mgNowEnded(j))) })}`;
    const btn = mgNoStop() && how !== "fin" ? "<span></span>" : how === "run" ? `<button class="ghost sm mg-now-x" data-now-stop="${esc(j.id)}" title="${esc(t("now.stopTitle"))}" aria-label="${esc(t("now.stopTitle"))}">${icoSvg("stop")}</button>`
      : how === "wait" ? `<button class="ghost sm mg-now-x" data-now-stop="${esc(j.id)}" title="${esc(t("now.outTitle"))}" aria-label="${esc(t("now.outTitle"))}">${icoSvg("close")}</button>` : "<span></span>";
    return `<div class="mg-now-it st-${esc(j.state)} is-${how}" data-now-open="${esc(j.id)}" tabindex="0"><div class="mg-now-t" title="${esc(mgName(j))}">${esc(mgName(j))}</div>${btn}
      ${what ? `<div class="mg-now-what">${esc(what)}</div>` : ""}${mid}<div class="mg-now-s">${esc(s)}</div>${j.error && how === "fin" ? `<div class="mg-j-err">${esc(mgErrText(j))}</div>` : ""}</div>`;
  };
  let askPrice = () => "";
  const asks = (j) => `<div class="mg-now-it st-awaiting is-ask" data-now-open="${esc(j.id)}" tabindex="0"><div class="mg-now-t" title="${esc(mgName(j))}">${esc(mgName(j))}</div><span></span>
      <div class="mg-now-s">${esc(mgStateWord(j))}</div>${askPrice(j)}</div>`;
  drawKeep($("#mg-now-body"), (busy || ask.length ? "" : `<div class="mg-now-idle">${esc(t("now.idle"))}</div>`)
    + (run ? item(run, "run") : "") + ask.map(asks).join("")
    + (wait.length ? `<div class="mg-now-wait"><div class="mg-now-sec">${esc(t("now.waitSec"))}</div>` + wait.map((j, i) => item(j, "wait", i)).join("") + "</div>" : "")
    + (fin.length ? `<div class="mg-now-fin"><div class="mg-now-sec">${esc(t("now.finSec"))}</div>` + fin.map((j) => item(j, "fin")).join("") + "</div>" : ""));
  const show = (id) => mgOpen(id, MG.job?.id === id && "press");
  $$("#mg-now-body [data-now-open]").forEach((el) => {
    // (one that waits for its person comes into sight, as from the list)
    const open = () => { const id = el.dataset.nowOpen; show(id).then(() => { if (el.classList.contains("is-ask") && MG.job?.id === id) mgToViewer(); }); };
    el.onclick = (e) => { if (!e.target.closest("button")) open(); };
    el.onkeydown = (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); open(); } };
  });
  $$("#mg-now-body [data-now-stop]").forEach((b) => b.onclick = async (e) => {
    e.stopPropagation();
    const j = MG.jobs.find((x) => x.id === b.dataset.nowStop); if (!j) return;
    const running = MG.info?.current === j.id || prLater(j);
    if (!confirm(t(running ? "confirm.stop" : "confirm.out", { title: mgName(j) }))) return;
    try { await postJSON(`/api/projects/${encodeURIComponent(j.id)}/stop`, {}); } catch (err) { toast(err.message, true); }
    mgNowSyncSoon(0);
    if (MG.job?.id === j.id) mgRefresh();
  });
  ncPillRender(run, wait, fin, ask);
  prTitle();
  // the clock: tick while busy and the tab is shown
  if (busy && !$("#manga").hidden) { if (!MGN.tick) MGN.tick = setInterval(mgNowTick, 1000); }
  else if (MGN.tick) { clearInterval(MGN.tick); MGN.tick = null; }
}
function mgNowTick() {
  if ($("#manga").hidden) { clearInterval(MGN.tick); MGN.tick = null; return; }
  if (++MGN.ticks % 5 === 0) { if (!(inCloud() && document.hidden)) mgNowSyncSoon(0); } else afterPress(mgNowRender);
}
async function mgNowSync() {
  const t0 = MGN.lastSync = Date.now();
  let info; try { info = await api("/api/projects"); if (inCloud()) await cloudRows(info.jobs); } catch (e) { return; }
  const list = MG.jobs;
  await pressEnd();   // (web/app.js)
  if (!MG.info) return;
  if (MG.jobs !== list) { mgNowSyncSoon(0); return; }   // (a newer list came while this one waited, a project deleted or added: asked again)
  MG.info = { ...MG.info, ...info };
  // an event that came while this list was on its way is newer than the list: keep its numbers
  MG.jobs = info.jobs.map((j) => { const e = MGN.ev[j.id]; return e && e.at > t0 ? { ...j, ...e.d } : j; }).map(mgRowKeep);
  // the cloud has no events: the open project's head follows the list's row at once, so the head and ⏳ Now agree (the
  // head's own poll is 2 s apart; locally mgOnEvent does this)
  const row = inCloud() && MG.job && MG.jobs.find((j) => j.id === MG.job.id);
  if (row && Number(row.updated || 0) >= Number(MG.job.updated || 0)) {
    ["state", "progress", "note", "error", "updated", "work"].forEach((k) => { if (k in row) MG.job[k] = row[k]; });
    mgRenderHead();
  }
  // your own PC: the list is read more often than the open project; its number goes to the head, so the two are one
  const own = !inCloud() && MG.job && MG.jobs.find((j) => j.id === MG.job.id);
  if (own && own.state === MG.job.state && prOf(own).on) { MG.job.work = own.work; MG.job.signs = own.signs; mgRenderHead(); }
  mgRenderJobs();
}
function mgNowSyncSoon(wait = 1500) {   // wait 0 = now (after ⏹ / ✕, a start or an end); an earlier slower one is replaced
  const d = Math.max(0, wait - (Date.now() - MGN.lastSync)), at = Date.now() + d;
  if (MGN.syncT && MGN.syncAt <= at) return;
  clearTimeout(MGN.syncT); MGN.syncAt = at;
  MGN.syncT = setTimeout(() => { MGN.syncT = null; mgNowSync(); }, d);
}

window.mgNowSyncSoon = mgNowSyncSoon;

// ---------------------------------------------------------------- the Now button in the top bar and its popover
// The button shows a ring with the running project's percentage (projects.js prOf: the one number every place shows) and
// the count of waiting projects; the popover lists the running project (state, bar, Stop, Open), the waiting ones and
// the recently ended ones. Built from the same lists as the Now panel (mgNowLists), drawn again on every mgNowRender.
const ncT = (k, v) => (typeof nowT === "function" ? nowT(k, v) : k);
const NC = { pill: null, pop: null };
function ncPillMake() {
  const tab = document.querySelector('header .topnav a[href="#mg-now"]'), bar = document.querySelector("header .actions");
  if (!tab && !bar) return null;
  const b = document.createElement("button");
  b.type = "button"; b.id = "now-pill"; b.className = "now-pill";
  b.setAttribute("aria-expanded", "false"); b.setAttribute("aria-controls", "now-pop");
  b.innerHTML = '<span class="now-ring" aria-hidden="true"></span><span class="now-lbl"></span><span class="now-num"></span>';
  if (tab) tab.after(b); else bar.prepend(b);
  const pop = document.createElement("div");
  pop.id = "now-pop"; pop.className = "now-pop"; pop.setAttribute("role", "dialog"); pop.hidden = true;
  document.body.append(pop);
  b.onclick = () => ncPopShow(pop.hidden);
  popShut({ open: () => !pop.hidden, inside: "#now-pop, #now-pill", shut: () => { ncPopShow(false); b.focus(); } });   // (web/app.js)
  document.addEventListener("click", (e) => { if (!pop.hidden && !e.target.closest("#now-pop, #now-pill")) ncPopShow(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !pop.hidden) { ncPopShow(false); b.focus(); } });
  NC.pill = b; NC.pop = pop;
  return b;
}
function ncPopShow(on) {
  NC.pop.hidden = !on; NC.pill.setAttribute("aria-expanded", on ? "true" : "false"); popHear();
  if (on) { ncPopPlace(); mgNowRender(); NC.pop.querySelector("button")?.focus(); }
}
window.ncWipe = () => {
  if (!NC.pop) return;
  if (!NC.pop.hidden) ncPopShow(false);
  NC.pop.replaceChildren(); ncPillRender(null, [], []);
};
// the list opens under its button (kept inside the window); narrow screens place it with CSS alone
function ncPopPlace() {
  const r = NC.pill.getBoundingClientRect(), w = Math.min(360, window.innerWidth - 20);
  const left = Math.max(10, Math.min(r.left, window.innerWidth - w - 10));
  NC.pop.style.setProperty("left", Math.round(left) + "px"); NC.pop.style.setProperty("right", "auto");
}
// the screen reader hears the running project's state when it changes, and its number every ten percent
function ncLive(run) {
  let el = $("#now-live");
  if (!el) { el = document.createElement("div"); el.id = "now-live"; el.className = "nc-sr"; el.setAttribute("role", "status"); el.setAttribute("aria-live", "polite"); document.body.append(el); }
  const s = run ? `${mgName(run)}: ${prWord(run, { by: 10 })}` : "";
  if (el.textContent !== s) el.textContent = s;
}

// ---------------------------------------------------------------- the "Add a project" screen
// The form is a screen of its own in the right part of the page: shown while no project is open (CSS) and after "New project"
// in the top bar (class nc-on on .mg-wrap); opening a project (mgOpen, also after ▶ Start) closes it.
function ncTexts() {
  $("#nc-title").textContent = ncT("newTitle");
  $("#nc-lede").textContent = ncT(mgLinks() ? "newLede" : "newLedeFiles");
  $("#nc-close").textContent = ncT("close");
  $("#nc-pick").textContent = ncT("pick");
}
function ncShow(on) {
  const wrap = $(".mg-wrap"); if (!wrap) return;
  wrap.classList.toggle("nc-on", on);
  $("#nc-close").hidden = !(on && MG.job);
  $$('header a[href="#manga"]').forEach((a) => { if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  if (on) { $("#nc-screen").scrollIntoView({ block: "start" }); $("#nc-title").focus({ preventScroll: true }); }
}
window.ncShow = ncShow;
// the logo in the top bar: the start of the app ("Add a project" beside the library), from the top of the page. Nothing is
// loaded anew: an upload, a run and unsaved edits go on behind it, and "Close" there leads back to the open project. A click
// with a key or the middle button opens the app in a tab of its own, as with every link.
function homeGo(e) {
  if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  while (OV.open) ovClose(OV.open, false);
  if (typeof fdClose === "function" && FD.open) fdClose(false);
  if (typeof rdCardClose === "function") rdCardClose(false);
  ncShow(true, true);
  window.scrollTo(0, 0);
}
(() => {
  const open = mgOpen;
  mgOpen = function (...a) { MG.begun = false; if ($(".mg-wrap")?.classList.contains("nc-on")) ncShow(false); return open.apply(this, a); };
  for (const e of ["pointerdown", "focusin"]) $("#nc-screen").addEventListener(e, () => { MG.begun = true; });   // (web/projects.js mgShow)
  $$('header a[href="#manga"]').forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); ncShow(true); }));
  $("#mg-new")?.addEventListener("click", () => ncShow(true));
  $("#logo-home")?.addEventListener("click", homeGo);
  $("#nc-pick").onclick = () => $("#mg-file").click();
  $("#nc-close").onclick = () => { ncShow(false); $(".mg-main")?.scrollIntoView({ block: "start" }); };
  $("#nc-title").tabIndex = -1;
  ncTexts();
})();
function ncPillRender(run, wait, fin, ask = []) {
  const b = NC.pill || ncPillMake(); if (!b) return;
  const pct = run ? prOf(run).pct : null;
  ncLive(run);
  b.classList.toggle("busy", !!run || wait.length > 0);
  b.querySelector(".now-ring").style.setProperty("--p", String(pct || 0));
  // (written only when they change: Safari sends no click when the words under the finger were replaced)
  const say = (sel, x) => { const e = b.querySelector(sel); if (e.textContent !== x) e.textContent = x; };
  say(".now-lbl", ncT("pill"));
  const num = run ? [pct === null ? "" : prPct(pct), wait.length ? `+${wait.length}` : ""].filter(Boolean).join(" ") : wait.length ? `${wait.length}` : "";
  say(".now-num", num);
  // the spoken name starts with the visible word and holds the visible count (WCAG 2.5.3); the long text is the tooltip
  b.title = ncT("pillTitle"); b.setAttribute("aria-label", `${ncT("pill")} ${num}`.trim());
  NC.pop.setAttribute("aria-label", ncT("panel"));
  if (NC.pop.hidden) return;
  const pair = (j) => (j.src && j.dst ? ` · ${langNative(j.src)} → ${langNative(j.dst)}` : "");
  let h = `<div class="now-pop-head"><b>${esc(ncT("panel"))}</b><button class="ghost sm" type="button" data-nc-close>${esc(ncT("close"))}</button></div>`;
  if (run) {
    h += `<div class="now-pop-run" data-nc-run="${esc(run.id)}"><div class="now-pop-lab">${esc(ncT("running"))}</div>`
      + `<div class="now-pop-t">${esc(mgName(run))}<span class="hint">${esc(pair(run))}</span></div>`
      + `<div class="now-pop-s">${esc(mgStatusLine(run))}</div>`
      + prBar(run)
      + `<div class="now-pop-acts"><button class="ghost sm" type="button" data-nc-open="${esc(run.id)}">${esc(ncT("open"))}</button>`
      + (mgNoStop() ? "" : `<button class="ghost sm now-pop-stop" type="button" data-nc-stop="${esc(run.id)}">${esc(ncT("stop"))}</button>`) + "</div></div>";
  } else if (!ask.length) h += `<div class="now-pop-idle">${esc(ncT("idle"))}</div>`;
  const list = (title, js) => (js.length ? `${title ? `<div class="now-pop-lab">${esc(title)}</div>` : ""}<ul class="now-pop-list">`
    + js.map((j) => `<li><button class="link" type="button" data-nc-open="${esc(j.id)}">${esc(mgName(j))}</button><span class="hint">${esc(prWord(j))}</span></li>`).join("") + "</ul>" : "");
  h += list("", ask) + list(ncT("waiting", { n: wait.length }), wait) + list(ncT("ended"), fin);
  drawKeep(NC.pop, h);
  NC.pop.querySelector("[data-nc-close]").onclick = () => { ncPopShow(false); NC.pill.focus(); };
  NC.pop.querySelectorAll("[data-nc-open]").forEach((x) => x.onclick = () => { ncPopShow(false); mgOpen(x.dataset.ncOpen, MG.job?.id === x.dataset.ncOpen && "press").then(() => window.mgToViewer?.()); });
  NC.pop.querySelectorAll("[data-nc-stop]").forEach((x) => x.onclick = async () => {
    const j = MG.jobs.find((y) => y.id === x.dataset.ncStop); if (!j) return;
    if (!confirm(t("confirm.stop", { title: mgName(j) }))) return;
    try { await postJSON(`/api/projects/${encodeURIComponent(j.id)}/stop`, {}); } catch (err) { toast(err.message, true); }
    mgNowSyncSoon(0);
    if (MG.job?.id === j.id) mgRefresh();
  });
}

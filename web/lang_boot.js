// SPDX-License-Identifier: AGPL-3.0-only
// Runs in <head>, before the page is drawn: sets <html lang> to the page's language (the same order as i18nDetect() in
// web/i18n.js: ?lang= in the address, else the saved choice, else the browser's languages, else English). For every
// language but English the page stays hidden until its words are in place (a language pack is fetched then, so no English
// shows first); it shows anyway after 2.5 s (a slow or blocked web/i18n.js or pack). It only reads: web/i18n.js saves the
// choice and tidies the address.
"use strict";
(function () {
  // the languages of web/i18n.js itself and the packs named by <script data-lang-pack> in the page (compared with
  // the tags' own values, as i18nPackCodes() does: a value from the address never becomes part of a selector)
  const has = (c) => typeof c === "string" && c === c.toLowerCase() &&
    (c === "en" || c === "ja" || c === "ko" || [...document.querySelectorAll("script[data-lang-pack]")].some((s) => s.dataset.langPack === c));
  // a browser language tag -> the page's language (the same mapping as i18nCodeOf() in web/i18n.js)
  const codeOf = (tag) => {
    const c = String(tag || "").toLowerCase();
    if (!c) return "";
    if (c === "zh-hant" || c.startsWith("zh-hant-") || /^zh-(tw|hk|mo)(-|$)/.test(c)) return "zh-hant";
    if (c.startsWith("zh")) return "zh-hans";
    if (c === "in" || c.startsWith("in-")) return "id";   // Indonesian: the old ISO code some browsers still send
    for (const x of ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) if (c === x || c.startsWith(x + "-")) return x;
    return "";
  };
  let code = "";
  try { const q = new URL(location.href).searchParams.get("lang"); if (has(q)) code = q; } catch (e) { /* no address */ }
  if (!code) { try { const s = localStorage.getItem("transapp_ui_lang"); if (has(s)) code = s; } catch (e) { /* storage blocked */ } }
  if (!code) {
    for (const l of navigator.languages || [navigator.language || ""]) {
      const c = codeOf(l);
      if (c && has(c)) { code = c; break; }
    }
  }
  code = code || "en";
  const root = document.documentElement;
  root.lang = code;
  if (code !== "en") {
    root.style.visibility = "hidden";
    setTimeout(() => { root.style.visibility = ""; }, 2500);
  }
})();

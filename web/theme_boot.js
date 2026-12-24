// SPDX-License-Identifier: AGPL-3.0-only
// Runs in <head>, before the page is drawn: the page's light or dark look. The choice is kept in this browser
// (localStorage transapp_ui_theme = "light" | "dark"; nothing saved = match the system). A choice sets <html data-theme>;
// without one the page follows the system's setting (style.css: @media (prefers-color-scheme: dark)), also when it
// changes. web/app.js draws the top bar's toggle and Settings > Interface from these functions and changes the look
// with themeSet().
"use strict";
const THEME_KEY = "transapp_ui_theme";
const THEME_MQ = typeof matchMedia === "function" ? matchMedia("(prefers-color-scheme: dark)") : null;
// the choice: "system" (nothing saved), "light" or "dark"; kept for this visit too when the storage is blocked
let THEME_CHOICE = (() => { try { const v = localStorage.getItem(THEME_KEY); return v === "light" || v === "dark" ? v : "system"; } catch (e) { return "system"; } })();
const themeChoice = () => THEME_CHOICE;
// what the system asks for now, and what the page shows now ("light" | "dark")
const themeSystem = () => (THEME_MQ && THEME_MQ.matches ? "dark" : "light");
const themeShown = () => (THEME_CHOICE === "system" ? themeSystem() : THEME_CHOICE);
function themeApply() {
  const root = document.documentElement;
  if (THEME_CHOICE === "system") root.removeAttribute("data-theme"); else root.setAttribute("data-theme", THEME_CHOICE);
}
// a new choice: kept in this browser ("system" forgets the saved one), shown at once
function themeSet(v) {
  if (v !== "system" && v !== "light" && v !== "dark") return;
  THEME_CHOICE = v;
  try { if (v === "system") localStorage.removeItem(THEME_KEY); else localStorage.setItem(THEME_KEY, v); } catch (e) { /* storage blocked: this visit only */ }
  themeApply();
}
// f() whenever what the page shows may have changed without a click here: the system's setting, a choice in another tab
function themeWatch(f) {
  if (THEME_MQ) { if (THEME_MQ.addEventListener) THEME_MQ.addEventListener("change", f); else if (THEME_MQ.addListener) THEME_MQ.addListener(f); }
  window.addEventListener("storage", (e) => {
    if (e.key !== THEME_KEY && e.key !== null) return;
    THEME_CHOICE = e.newValue === "light" || e.newValue === "dark" ? e.newValue : "system";
    themeApply(); f();
  });
}
themeApply();

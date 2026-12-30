// SPDX-License-Identifier: AGPL-3.0-only
// The tiny window of the icon: how it works in one sentence, what to do where the entry is missing, and the way to our page.
"use strict";
const api = globalThis.browser ?? chrome, ui = api.i18n.getUILanguage();
document.documentElement.lang = ui; document.documentElement.dir = api.i18n.getMessage("@@bidi_dir");
document.getElementById("how").textContent = api.i18n.getMessage("how", [api.i18n.getMessage("menu")]);
document.getElementById("none").textContent = api.i18n.getMessage("noEntry");
const a = document.getElementById("page"); a.textContent = api.i18n.getMessage("openPage"); a.href = `https://willtoon.com/${{ ko: "ko", ja: "ja" }[ui.slice(0, 2)] || "en"}/tools/translate-comic-page`;
a.addEventListener("click", () => setTimeout(() => close(), 100));

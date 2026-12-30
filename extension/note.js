// SPDX-License-Identifier: AGPL-3.0-only
// Our one small page between the comic and the translator, only when it is needed: the first use (one line on what happens), a picture
// from another address (the browser asks for that one address; only a click may start this; after a "no" it can be asked once more),
// and the friendly way out.
"use strict";
const api = globalThis.browser ?? chrome, $ = (id) => document.getElementById(id), say = (k, ...v) => api.i18n.getMessage(k, v), ask = (m) => api.runtime.sendMessage(m).catch(() => null);
document.documentElement.lang = api.i18n.getUILanguage(); document.documentElement.dir = say("@@bidi_dir");
let now = null;

function show(s) {
  now = s || { state: "sorry" }; const st = { first: "first", ask: "ask", no: "no", big: "big" }[now.state] || "sorry", way = st === "sorry" || st === "big";
  $("title").textContent = say(st + "Title"); $("text").textContent = say(way ? "sorryText" : st + "Text", now.site || "");
  $("go").hidden = way; $("go").textContent = way ? "" : say(st + "Button"); $("go").disabled = false;
  $("page").hidden = !way && st !== "no"; $("page").textContent = say("openPage"); $("page").href = `https://willtoon.com/${{ ko: "ko", ja: "ja" }[api.i18n.getUILanguage().slice(0, 2)] || "en"}/tools/translate-comic-page`;
  document.querySelector("main").hidden = false; (way ? $("page") : $("go")).focus();
}

$("go").addEventListener("click", async () => {
  if ($("go").disabled) return;
  $("go").disabled = true;
  const one = /^https?:\/\/[^/*]+\/\*$/.test(now.at || "") && now.at.split("/")[2] === now.site;   // (one website, the one that is named here, or no question at all)
  const asks = now.state === "ask" || now.state === "no", wants = asks && one && api.permissions.request({ origins: [now.at] }).catch(() => false);   // (first of all in the click: later the browser would not ask)
  const no = asks && !(await wants);
  $("title").textContent = say("getting"); $("text").textContent = "";
  const s = await ask({ want: "go", no }); if (s?.state !== "ready") show(s);
});
ask({ want: "state" }).then(show);

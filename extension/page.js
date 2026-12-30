// SPDX-License-Identifier: AGPL-3.0-only
// On our own free page (willtoon.com, "Translate one page") and nowhere else: puts the picked picture into the page's own field, as if the
// visitor had chosen a file; the page's checks, limits and words stay as they are. When the English page is there, one more button
// brings it into the comic. A visit without a picked picture is left alone.
"use strict";
const WORDS = {   // (in the language of the page they stand on, not of the browser)
  en: { show: "Show it in the comic", gone: "The comic is no longer open at this page. You can save the picture here instead.", lost: "The picture did not come over. Please go back to the comic and pick it once more." },
  ko: { show: "만화에서 보기", gone: "만화 페이지가 닫혔거나 다른 페이지로 바뀌었어요. 대신 여기서 이미지를 저장할 수 있어요.", lost: "이미지가 넘어오지 않았어요. 만화로 돌아가서 한 번 더 선택해 주세요." },
  ja: { show: "漫画の中で表示", gone: "この漫画のページはもう開かれていません。代わりにこちらで画像を保存できます。", lost: "画像が届きませんでした。漫画のページに戻って、もう一度選んでください。" },
};
(async () => {
  const api = globalThis.browser ?? chrome, $ = (id) => document.getElementById(id), box = $("tl"), field = $("tl-file");
  if (!box || !field) return;
  const words = WORDS[document.documentElement.lang.slice(0, 2)] || WORDS.en;
  const when = (test, target, what) => new Promise((ok) => { if (test()) return ok(); const o = new MutationObserver(() => { if (test()) { o.disconnect(); ok(); } }); o.observe(target, what); });
  await when(() => box.dataset.ready === "1", box, { attributes: true });
  if (document.visibilityState !== "visible") await new Promise((ok) => document.addEventListener("visibilitychange", ok, { once: true }));   // (nothing starts out of sight)
  if (box.dataset.state !== "start") return;
  const got = await api.runtime.sendMessage({ want: "picture" }).catch(() => null);
  if (!got) return;
  const line = (text) => { const p = document.createElement("p"); p.className = "tl-sorry"; p.id = "wx-line"; p.setAttribute("role", "status"); p.textContent = text; $("wx-line")?.remove(); return p; };
  const blob = got.data && wtPicture.unpack(got.data);
  if (!blob) return void box.prepend(line(words.lost));

  // whose picture is on the page now? The button is there for the picked one only
  let last = "picked", now = "";
  const other = (e) => { if (e.isTrusted) last = "other"; };
  field.addEventListener("change", other, true); addEventListener("drop", other, true); addEventListener("paste", other, true); $("tl-example")?.addEventListener("click", other, true);
  const button = document.createElement("button"); button.type = "button"; button.className = "btn"; button.id = "wx-show"; button.textContent = words.show; button.hidden = true;
  if (got.back) $("tl-save")?.before(button);
  new MutationObserver(() => {
    if (box.dataset.state === "work") now = last;
    button.hidden = !(box.dataset.state === "done" && now === "picked"); if (box.dataset.state !== "done") $("wx-line")?.remove();
  }).observe(box, { attributes: true, attributeFilter: ["data-state"] });

  button.addEventListener("click", async () => {
    if (button.disabled) return;
    button.disabled = true;
    try {
      if ($("tt-look")?.getAttribute("aria-pressed") === "true") $("tt-look").click();   // (the page shows the original just now: back to the English one first, as its own saving does)
      const b = await new Promise((ok) => $("tl-pic").toBlob(ok, "image/jpeg", 0.93)), p = b ? await wtPicture.pack(b) : {};
      const r = p.data && await api.runtime.sendMessage({ want: "show", data: p.data }).catch(() => null);
      $("wx-line")?.remove(); if (!r?.ok) button.parentElement.after(line(words.gone));
    } finally { button.disabled = false; }
  });

  const file = new File([blob], "page." + blob.type.slice(6).replace("jpeg", "jpg"), { type: blob.type }), d = new DataTransfer(); d.items.add(file);
  field.files = d.files; field.dispatchEvent(new Event("change", { bubbles: true }));
})();

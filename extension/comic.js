// SPDX-License-Identifier: AGPL-3.0-only
// In the comic's page, only after a click on our menu entry there: remembers the picked picture, reads that one, and later shows its English
// page in its place. The site's own picture is never changed: the browser is only told to show another one there (CSS `content`), so one
// click has the original back. It answers the extension alone and says nothing by itself.
"use strict";
(() => {
  if (globalThis.wtComic) return;
  globalThis.wtComic = true;
  const api = globalThis.browser ?? chrome, picked = new Map(), shown = new Map();

  api.runtime.onMessage.addListener((m, sender, answer) => {
    const work = sender.id === api.runtime.id && !sender.tab && { mark, take, show }[m?.do];
    if (!work) return false;
    Promise.resolve().then(() => work(m)).then(answer, () => answer(null));
    return true;
  });

  const inSight = (e) => { const r = e.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; };
  const like = (src) => { const all = [...document.images].filter((i) => i.currentSrc === src); return all.find(inSight) || all[0]; };
  function mark({ id, src, el }) {
    let img = null;
    try { img = el && api.menus?.getTargetElement ? api.menus.getTargetElement(el) : null; } catch (e) { /* looked for by its address */ }
    if (!(img instanceof HTMLImageElement)) { if (!src) return { found: false }; img = like(src); }
    if (img) picked.set(id, { img, src: img.currentSrc });
    return { found: !!img };
  }

  /** The picture's bytes: from its address if that is this site's own, else from the picture as it is shown here (that asks nobody). Another
   *  address hears nothing from here, also not when this site sends the request on to it: the browser asks the visitor first (background.js). */
  async function take({ id, src }) {
    const p = picked.get(id), at = p?.src || src; let got = { why: "none" };
    if (at) try {
      got = /^data:/.test(at) ? await wtPicture.pack(wtPicture.unpack(at)) : await wtPicture.get(at, /^blob:/.test(at) ? {} : { mode: "same-origin", cache: "force-cache" }, 20000);
    } catch (e) { /* another address, or the site does not hand it out this way, or its page's own rules forbid to ask */ }
    if (got.why === "none" && p && p.img.currentSrc === p.src && p.img.naturalWidth && p.img.naturalHeight) try {   // (never a picture that came there later, nor one without a size of its own)
      const w = p.img.naturalWidth, h = p.img.naturalHeight, k = wtPicture.fit(w, h), c = document.createElement("canvas"); c.width = Math.max(1, Math.floor(w * k)); c.height = Math.max(1, Math.floor(h * k));   // (a few letters of SVG can say they are a giant)
      c.getContext("2d").drawImage(p.img, 0, 0, c.width, c.height);
      got = await wtPicture.pack(await new Promise((ok) => c.toBlob(ok, "image/png")));
    } catch (e) { /* the browser says no: a picture of another address */ }
    return got;
  }

  // ---------------------------------------------------------------- the English page in the picture's place
  async function show({ id, data }) {
    const p = picked.get(id), blob = wtPicture.unpack(data);
    if (p && !(p.img.isConnected && p.img.currentSrc === p.src)) p.img = like(p.src) || p.img;   // (the site has put the same picture there anew)
    if (!p || !blob || !p.img.isConnected || (p.img.currentSrc !== p.src)) return { ok: false };   // (the comic went on to another page)
    const url = URL.createObjectURL(blob), test = new Image(); test.src = url;
    try { await test.decode(); } catch (e) { URL.revokeObjectURL(url); return { ok: false }; }
    if (Math.abs(test.naturalWidth / test.naturalHeight / (p.img.naturalWidth / p.img.naturalHeight) - 1) > 0.02) { URL.revokeObjectURL(url); return { ok: false }; }
    shown.get(p.img)?.end(); shown.set(p.img, over(p.img, url));
    if (!inSight(p.img)) p.img.scrollIntoView({ block: "start" });
    return { ok: true };
  }

  function over(img, url) {
    const had = ["content", "width", "height"].map((k) => [k, img.style.getPropertyValue(k), img.style.getPropertyPriority(k)]), src = img.currentSrc, r0 = img.getBoundingClientRect();
    const put = (k, v, how) => (v ? img.style.setProperty(k, v, how) : img.style.removeProperty(k));
    const host = document.createElement("div"), root = host.attachShadow({ mode: "closed" }), b = document.createElement("button"), look = document.createElement("style");
    look.textContent = `button { position: fixed; z-index: 2147483647; margin: 0; padding: 9px 14px; min-height: 40px; border: 1px solid #0002; border-radius: 20px; background: #fffffff2; color: #16161a;
      font: 600 14px/1.3 system-ui, sans-serif; box-shadow: 0 2px 10px #0004; cursor: pointer; } button:hover { background: #fff; } button:focus-visible { outline: 3px solid #c2381f; outline-offset: 2px; }`;
    b.type = "button"; b.lang = api.i18n.getUILanguage(); root.append(look, b); document.documentElement.append(host);
    let on = false, done = false;
    /** One click: the original, one more: the English page again. */
    function turn(want) {
      on = want; b.textContent = api.i18n.getMessage(on ? "original" : "english");
      if (!on) { for (const h of had) put(...h); return; }
      put("content", `url("${url}")`, "important");
      const r = img.getBoundingClientRect(); if (Math.abs(r.width - r0.width) > 1 || Math.abs(r.height - r0.height) > 1) { put("width", r0.width + "px", "important"); put("height", r0.height + "px", "important"); }   // (a page that was made smaller takes the same room)
    }
    /** The button stays at the picture's upper left corner, or at the window's while the picture reaches beyond it. */
    function follow() {
      if (done) return;
      if (!img.isConnected || img.currentSrc !== src) return end();   // (the site shows another picture there now: that one stays as it is)
      const r = img.getBoundingClientRect(), sees = r.bottom > 60 && r.top < innerHeight - 20 && r.right > 60 && r.left < innerWidth - 20 && r.width > 0;
      b.hidden = !sees; b.style.display = sees ? "" : "none"; b.style.left = Math.max(r.left, 0) + 10 + "px"; b.style.top = Math.max(r.top, 0) + 10 + "px";
    }
    function end() { done = true; turn(false); host.remove(); URL.revokeObjectURL(url); if (shown.get(img)?.end === end) shown.delete(img); size.disconnect(); seen.disconnect(); other.disconnect(); removeEventListener("scroll", follow, true); removeEventListener("resize", follow); }
    b.addEventListener("click", (e) => { e.stopPropagation(); turn(!on); follow(); });
    const size = new ResizeObserver(follow), seen = new IntersectionObserver(follow, { threshold: [0, 0.01, 1] }), other = new MutationObserver(() => setTimeout(follow));
    turn(true); follow(); size.observe(img); size.observe(document.documentElement); seen.observe(img);
    other.observe(img, { attributes: true, attributeFilter: ["src", "srcset"] }); if (img.parentElement) other.observe(img.parentElement, { childList: true, attributes: true, attributeFilter: ["srcset"], subtree: img.parentElement.localName === "picture" });
    img.addEventListener("load", follow); addEventListener("scroll", follow, { capture: true, passive: true }); addEventListener("resize", follow);
    return { end };
  }
})();

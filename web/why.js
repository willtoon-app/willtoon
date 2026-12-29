// SPDX-License-Identifier: AGPL-3.0-only
// The "Why Willtoon?" window: what the app does, in six points, each beside a small picture of the app itself. It opens from
// the bottom bar's "Why Willtoon?" (web/about.js)
// This file, its words (web/why_i18n.js) and its styles (web/why.css) are inert tags in web/index.html: about.js whyLoad
// fetches them when the window first opens, so they cost the page's start nothing. It opens and closes as every box of the
// app (app.js ovOpen / ovClose: Esc, Tab stays inside, the focus goes back).
// The pictures (web/why/) are our own comic, translated by the app; the big one is finished in the app's own editor, the
// small ones show one edit each (a line at 120 %; what an agent did when it was asked in these words); the frames,
// buttons and labels over them are drawn here with the app's own words, in the page's language.
(() => {
  "use strict";
  const DIR = "/static/why/";
  // The video at the end of the window: nothing shows until it is filled in here.
  //   video: { src: "/static/why/….mp4", still: "/static/why/….webp" }   (and the policy's media-src: web/_headers)
  const SHOW = { video: null };
  const ROUND = 3600;   // a small picture's movement starts again after this many ms (the longest one, the mosaic, takes 2400)
  const REST = 46;   // where the line between the two languages rests, in % of the picture
  const S = { first: false, show: SHOW, drawn: false, run: 0, wired: false, watch: null };
  const $id = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const img = (name, cls = "") => `<img${cls ? ` class="${cls}"` : ""} src="${DIR}${name}.webp" alt="" decoding="async" draggable="false">`;
  const line = (n) => (typeof fdT === "function" ? fdT("find.line", { n }) : String(n));

  // ---------------------------------------------------------------- the small pictures
  const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map((h) => `<i class="ww-h" data-h="${h}"></i>`).join("");
  const CURSOR = '<svg class="ww-cur" viewBox="0 0 24 24"><path d="M5 2.5v17l4.6-4.3 2.9 6.6 3-1.3-2.9-6.5 6.2-.3z"/></svg>';
  const TICK = '<svg viewBox="0 0 24 24"><path d="M4 12.5 9.5 18 20 6.5"/></svg>';
  const url = (host) => `<span class="ww-url"><img src="/static/favicon.svg" alt="">${esc(host)}</span>`;
  // code: [the number of its first line, its lines]; em = the language's words, b = a call, q = a text
  const code = (n, lines) => `<pre>${lines.map((l, i) => `<i>${n + i}</i>${l}`).join("\n")}</pre>`;
  const PIC = {
    // a line of the page made larger: its frame, and the bar the editor shows over it
    ed: () => `<div class="ww-world">${img("edit")}${img("edit_big", "ww-big")}<div class="ww-fr">${HANDLES}${CURSOR}</div></div>`
      + `<div class="ww-bb"><b>${esc(line(1))}</b><i></i><span>A−</span><output><u>100 %</u><u>120 %</u></output><span>A+</span></div>`,
    // what was asked of the agent, and the line it changed
    ag: () => `<div class="ww-world">${img("panel_en")}${img("agent", "ww-new")}</div><div class="ww-ask">${esc(whyT("why.ask"))}</div>`,
    // the app on your own computer: the page stays readable, at this computer's own address
    pvOwn: () => img("cat") + url(location.host),
    // transapp/llm.py: where the pages are sent to be translated
    osOwn: () => code(80, ['<em>@property</em>', '<em>def</em> <b>url</b>(self):',
      '    <em>return</em> (self.cfg.get(<q>"url"</q>) <em>or</em> <q>"http://127.0.0.1:8197"</q>).rstrip(<q>"/"</q>)', '',
      '<em>def</em> <b>endpoint</b>(self):', '    u = self.url']) + url(location.host),
    pg: () => `<div class="ww-pgs">${[1, 2, 3, 4, 5].map((i) => `<span>${img("page" + i)}${TICK}</span>`).join("")}</div>`,
  };
  // the points: [picture, its class, heading, line]
  const OWN = [["ed", "ed", "why.p2.h", "why.p2.t"], ["ag", "ag", "why.p3.h", "why.p3.t"],
    ["pvOwn", "pv", "why.own4.h", "why.own4.t"], ["osOwn", "os", "why.p5.h", "why.own5.t"], ["pg", "pg", "why.own6.h", "why.own6.t"]];
  const points = () => {
    return OWN;
  };

  // ---------------------------------------------------------------- the window
  const words = (h, p) => `<h3>${esc(whyT(h)).replace(" (MCP)", "\u00a0(MCP)")}</h3><p>${esc(whyT(p))}</p>`;
  const LOGO = '<img class="ww-logo logo-l" src="/static/logo.svg" alt="Willtoon"><img class="ww-logo logo-d" src="/static/logo-dark.svg" alt="Willtoon">';
  const videoHtml = (v) => `<section class="ww-video" id="ww-video"><img src="${esc(v.still)}" alt="" loading="lazy">`
    + '<button type="button" class="ww-play" id="ww-play"><i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7.5 4.2v15.6L20 12z"/></svg></i>'
    + `<b>${esc(whyT("why.video"))}</b></button></section>`;
  function html() {
    const from = esc(t("lang.ko")), to = esc(t("lang.en")), close = esc(t("set.close").replace(/^✕\s*/, "")), { video } = S.show;
    let foot = "";
    const more = video ? videoHtml(video) : "";
    return `<div class="ww-body" id="ww-body"><div class="ww-first"><div class="ww-lead"><div class="ww-top"><a class="ww-brand" id="ww-home" href="/">${LOGO}</a>`
      + `<h2 id="ww-h">${esc(whyT("why.head"))}</h2></div><div class="ww-hero ww-pic" id="ww-hero"><div class="ww-in">`
      + `<div class="ww-world">${img("panel_en")}</div><div class="ww-from"><div class="ww-world">${img("panel_ko")}</div></div>`
      + `<span class="ww-lab ww-l" aria-hidden="true">${from}</span><span class="ww-lab ww-r" aria-hidden="true">${to}</span>`
      + '<span class="ww-cut" aria-hidden="true"><i><svg viewBox="0 0 24 24"><path d="M9 7 4 12l5 5M15 7l5 5-5 5"/></svg></i></span>'
      + `<input type="range" id="ww-range" min="0" max="100" step="1" value="${REST}" aria-label="${from} / ${to}"></div></div>`
      + `<div class="ww-one">${words("why.p1.h", "why.p1.t")}</div></div><ul class="ww-rest">`
      + points().map(([pic, cls, h, p]) => `<li><div class="ww-pic ww-p-${cls}" aria-hidden="true"><div class="ww-in">${PIC[pic]()}</div></div><div>${words(h, p)}</div></li>`).join("")
      + `</ul></div>${more ? `<div class="ww-more">${more}</div>` : ""}</div>`
      + `<button type="button" class="ww-x" id="ww-x" aria-label="${close}" title="${close}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>${foot}`;
  }

  // the line between the two languages: it wipes over the picture by itself, again and again, until the visitor takes it; then
  // it stays where they leave it. The range input under it is for the keyboard and a screen reader; a mouse and a finger are
  // read here from the whole picture (an iPhone moves a range only by its own knob, which nobody sees)
  function hero() {
    const h = $id("ww-hero"), r = $id("ww-range"), my = S.run, from = t("lang.ko");
    let pulled = false, at = null;   // at: the press on the picture {id, x, y, on: it moves the line}
    const orig = h.querySelector(".ww-from"), cut = h.querySelector(".ww-cut");
    const set = (v) => { orig.style.clipPath = `inset(0 ${100 - v}% 0 0)`; cut.style.left = v + "%"; };   // (these two only: light on a phone)
    const say = () => r.setAttribute("aria-valuetext", `${from} ${r.value} %`);
    r.oninput = () => { pulled = true; set(r.value); say(); };
    const to = (x) => { const b = h.getBoundingClientRect(), v = Math.min(100, Math.max(0, (x - b.left) / b.width * 100));
      pulled = true; r.value = Math.round(v); set(v.toFixed(2)); say(); };
    // a mouse takes the line at once; a finger when it goes sideways or taps: up and down it scrolls the window (touch-action)
    h.onpointerdown = (e) => {
      if (!e.isPrimary || e.button) return;
      at = { id: e.pointerId, x: e.clientX, y: e.clientY, on: e.pointerType === "mouse" };
      if (!at.on) return;
      try { h.setPointerCapture(e.pointerId); } catch (err) { /* let go already */ }
      to(e.clientX); r.focus({ preventScroll: true });
    };
    h.onpointermove = (e) => {
      if (at?.id !== e.pointerId) return;
      if (e.pointerType === "mouse" && !e.buttons) { at = null; return; }   // (its release went to a context menu)
      if (!at.on) {
        const dx = Math.abs(e.clientX - at.x), dy = Math.abs(e.clientY - at.y);
        if (dx < 4 || dx <= dy) return;
        at.on = true;
        try { h.setPointerCapture(e.pointerId); } catch (err) { /* let go already */ }
      }
      to(e.clientX);
    };
    h.onpointerup = (e) => {
      if (at?.id !== e.pointerId) return;
      if (!at.on && Math.hypot(e.clientX - at.x, e.clientY - at.y) < 10) to(e.clientX);
      at = null;
    };
    h.onpointercancel = () => { at = null; };
    h.onmousedown = (e) => e.preventDefault();   // (the focus stays on the range, no picture is dragged)
    h.ontouchmove = (e) => { if (at?.on && e.cancelable) e.preventDefault(); };   // the line is held: the window does not scroll with it
    set(REST); say();
    if (calm()) return;
    const ease = (x) => (x < 0.5 ? 4 * x * x * x : 1 - (-2 * x + 2) ** 3 / 2);
    let t0 = performance.now() + 500;
    const step = (now) => {   // to the original, then the line wipes to the translation, then back to the middle
      if (my !== S.run || pulled) return;
      const s = now - t0;
      if (s >= 3500) { set(REST); setTimeout(round, 3000); return; }
      set(s < -700 ? REST + (100 - REST) * ease((s + 1500) / 800) : s < 0 ? 100 : s < 1700 ? 100 - 100 * ease(s / 1700) : s < 2700 ? 0 : REST * ease((s - 2700) / 800));
      requestAnimationFrame(step);
    };
    const round = () => {
      if (my !== S.run || pulled || calm()) return;
      if (document.hidden || h.getBoundingClientRect().bottom < 60) { setTimeout(round, 800); return; }   // not seen: it waits
      t0 = performance.now() + 1500;
      requestAnimationFrame(step);
    };
    set(100);
    requestAnimationFrame(step);
  }
  // the small pictures that move (the editor, the agent, the privacy mosaic) do it again and again while the window is open:
  // each only while it is in view, none in a hidden tab, none any more once the device asks for less motion
  function motion() {
    const my = S.run, timers = new Map();
    const rows = [...$id("ww-body").querySelectorAll(".ww-rest > li")].filter((e) => e.querySelector(".ww-p-ed, .ww-p-ag, .ww-mo"));
    const turn = (e) => {
      if (my !== S.run) return;
      if (calm()) { e.classList.remove("ww-mv", "ww-pre"); return; }
      if (!document.hidden) { e.classList.remove("ww-mv", "ww-pre"); void e.offsetWidth; e.classList.add("ww-mv"); }
      timers.set(e, setTimeout(turn, ROUND, e));
    };
    rows.find((e) => e.querySelector(".ww-mo"))?.classList.add("ww-pre");   // the privacy picture waits clear for its first turn
    S.watch = new IntersectionObserver((es) => {
      es.forEach((x) => clearTimeout(timers.get(x.target.closest("li"))));
      // those that come into view together start one after the other
      es.filter((x) => x.isIntersecting).forEach((x, n) => { const e = x.target.closest("li"); timers.set(e, setTimeout(turn, 300 + n * 900, e)); });
    }, { root: $id("ww-body"), threshold: 0.6 });
    rows.forEach((e) => S.watch.observe(e.querySelector(".ww-pic")));
  }
  // the words over a picture never leave it: a language with longer ones gets them smaller, never cut
  function fit() {
    $id("why-box").querySelectorAll(".ww-rest .ww-in").forEach((box) => {
      box.querySelectorAll(".ww-q, .ww-bb, .ww-tag, .ww-ask, .ww-url").forEach((e) => {
        e.style.removeProperty("font-size");
        const room = box.clientWidth - 12, w = e.offsetWidth;
        if (room > 0 && w > room) e.style.setProperty("font-size", (parseFloat(getComputedStyle(e).fontSize) * room / w).toFixed(2) + "px");
      });
    });
    edge();
  }
  // more below: a soft shadow over the foot
  function edge() {
    const b = $id("ww-body");
    if (b) b.closest(".ww").classList.toggle("ww-under", b.scrollTop + b.clientHeight < b.scrollHeight - 4);
  }
  const close = () => ovClose("why-box");
  function still() { S.run++; S.watch?.disconnect(); S.watch = null; }
  function fill() {
    const box = $id("why-box").firstElementChild, at = $id("ww-body")?.scrollTop || 0;
    still();
    box.className = "overlay-box ww" + (calm() ? " ww-calm" : "") + (whyT("why.head").length > 48 ? " ww-lg" : "");
    box.innerHTML = html();
    box.classList.toggle("ww-own", !box.querySelector(".ww-foot"));
    $id("ww-body").scrollTop = at;
    $id("ww-body").onscroll = edge;
    $id("ww-x").onclick = close;
    $id("ww-home").onclick = homeGo;   // (web/newproject.js: this window closes, the start of the app)
    const v = $id("ww-play");
    if (v) v.onclick = () => {
      const film = document.createElement("video");
      film.controls = true; film.playsInline = true; film.poster = S.show.video.still; film.src = S.show.video.src;
      $id("ww-video").replaceChildren(film); film.focus(); film.play().catch(() => {});
    };
  }
  function start() {
    hero();
    if (!calm()) motion();
    fit();
    document.fonts?.ready.then(fit);
  }
  /** Opens the window; first = it came by itself (with "Do not show this again"). show: another SHOW (tests). */
  window.whyOpen = (first = false, show = SHOW) => {
    const ov = $id("why-box"), over = !!OV.open && OV.open !== "why-box";
    S.first = first; S.show = show;
    if (!S.wired) {
      S.wired = true;
      ov.onclick = (e) => { if (e.target === ov) close(); };
      OV.onClose["why-box"] = still;
      addEventListener("resize", () => { if (!ov.hidden) fit(); });
    }
    ov.hidden = false;
    if (!(S.drawn && first && show === SHOW)) fill();   // (whyReady has written it already)
    S.drawn = false;
    start();
    ovOpen("why-box", over);
    // by itself: the focus on the window, so nothing in it looks pressed; from the bar: on ✕, as in the app's other boxes
    (first ? ov.firstElementChild : $id("ww-x")).focus({ preventScroll: true });
    $id("ww-body").scrollTop = 0;   // (ovOpen's focus can scroll a low window)
  };
  /** The page's language changed (about.js barRelang). */
  window.whyRelang = () => {
    S.drawn = false;
    if ($id("why-box").hidden) return;
    const had = document.activeElement?.id;
    fill(); start();
    (had && $id(had) || $id("ww-x")).focus({ preventScroll: true });
  };
})();

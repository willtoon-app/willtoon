// SPDX-License-Identifier: AGPL-3.0-only
// The open-source build's "My AI Agent" button: shown once the page has started (web/app.js APP.started), as the hosted
// build's agent box module shows it on your own PC. Its click (web/agent_status.js) opens Settings at the agent section.
"use strict";
(() => {
  function tick() {
    const btn = document.getElementById("agent-btn");
    if (!btn || typeof APP === "undefined" || !APP.started) return false;
    if (btn.hidden) {
      btn.hidden = false;
      try { window.agentStatusPaint?.(); } catch (e) { /* the button stays; its state is drawn at the next status */ }
    }
    return true;
  }
  function start() {
    if (tick()) return;
    const id = setInterval(() => { if (tick()) clearInterval(id); }, 500);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

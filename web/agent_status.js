// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: the "My AI Agent" button of the top bar (#agent-btn), one button in both versions.
//   the name, then a round pill that says the state: "● Connected" (green) / "Not connected" (grey)
// No red. Its hover text and its name for screen readers say the same words ("My AI Agent: Connected" / "My AI Agent: Not
// connected"), so the visible words are part of the name. On a narrow bar only the 🤖 and a round mark show (a check on green /
// a dash on grey: the shape differs as well as the colour); in the list behind ⋯ the 🤖, the name and the pill (agent_status.css).
// Click: the hosted page opens its agent box (web/agent.js); the local app opens Settings at "Agent connection".
// State: AgentPresence.state("") === "connected" (an agent was seen in the last 10 minutes; web/agent_presence.js), or, in the
// cloud, this tab holds a live, unpaused address and its relay socket is working or watching (web/agent.js window.agentState).
// Loaded as a classic script after agent_presence.js and before agent.js; the page works without it (the button stays plain).
"use strict";
(() => {
  const btn = () => document.getElementById("agent-btn");
  const word = (k, fb) => { try { const s = typeof t === "function" ? t(k) : k; return s && s !== k ? s : fb; } catch (e) { return fb; } };
  function connected() {
    // (before the page has started it is not known whether this is the local app or the hosted page, and the local app's
    // question to its server must not go out before the access key is in: nothing is asked yet)
    if (typeof APP === "undefined" || !APP.started) return false;
    let st = "off";
    try { st = window.AgentPresence?.state("") || "off"; } catch (e) { st = "off"; }
    if (st === "connected") return true;
    // the cloud: this tab is the agent's hands (exec) or ear (watch) for a live, unpaused address
    try {
      const a = typeof inCloud === "function" && inCloud() ? window.agentState?.() : null;
      if (a && !a.paused && a.links > 0 && (a.state === "exec" || a.state === "watch")) return true;
    } catch (e) { /* agent.js not loaded */ }
    return false;
  }
  function paint() {
    const b = btn(); if (!b) return;
    const on = connected();
    const name = word("top.agent", "My AI Agent");
    const state = on ? word("top.agentOn", "Connected") : word("top.agentOff", "Not connected");
    // French puts a space before the colon ("Mon agent d'IA : Connecté")
    const sep = /^fr\b/i.test(document.documentElement.lang || "") ? " : " : ": ";
    const text = name + sep + state;
    const sig = [on, text].join("|");
    if (b.dataset.sig === sig) return;
    b.dataset.sig = sig;
    b.classList.toggle("on", on);
    b.title = text; b.setAttribute("aria-label", text);
    const lab = b.querySelector(".as-lab"); if (lab) lab.textContent = name;
    const dot = b.querySelector(".as-dot"); if (dot) dot.classList.toggle("on", on);
    const st = b.querySelector(".as-st"); if (st) st.textContent = state;
  }
  function click() {
    if (typeof inCloud === "function" && inCloud()) return;
    try { settingsOpen(); settingsJump("set-sec-agent"); } catch (e) { /* the page's Settings are not there */ }
  }
  function start() {
    const b = btn(); if (!b) return;
    b.addEventListener("click", click);
    paint();
    try { window.AgentPresence?.on(paint); } catch (e) { /* no presence: the button stays grey */ }
    new MutationObserver(() => { delete b.dataset.sig; paint(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
  }
  window.agentStatusPaint = paint;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

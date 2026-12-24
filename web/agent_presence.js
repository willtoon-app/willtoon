// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: is the person's own AI agent connected? One small answer for the parts of the page that depend
// on it (marked lines: the "Let my AI agent do these" button and its dot).
//
//   AgentPresence.get(projectId) -> { connected, lastSeen }
//       connected: an agent that may work on this project was seen at least once (and, in the cloud, an address that
//                  covers the project still exists and is not paused)
//       lastSeen:  when it was last seen, in ms since 1970 (0 = never); the page calls it "live" for 10 minutes after
//   AgentPresence.state(projectId) -> "off" | "ready" | "connected"   (never seen / seen, not in the last 10 min / seen in the last 10 min)
//   AgentPresence.on(fn) -> off()      fn() whenever the answer may have changed (also every 30 s, so a dot can go grey)
//   AgentPresence.seen(scope, at)      an agent was seen: scope "*" (every project) or a project id; at = ms, default now
//   AgentPresence.setCover(fn)         the cloud: fn(projectId) -> does a live, unpaused address cover this project?
//   AgentPresence.wipe()               forget everything
//
// Where "seen" comes from:
//   the local app: the server notes every request of the agent bridge (GET /api/agent/presence, the "agent" event of
//                  the page's event stream -> seen("*", at)); the bridge reaches every project;
//   the cloud:     this tab runs the agent's requests itself (web/agent.js run -> seen(the address's scope)); the times
//                  are kept in this browser only (localStorage, times and project ids, nothing else).
// Loaded as a classic script before marks.js; the page works without it (the dot stays grey).
"use strict";
(() => {
  const KEY = "wt.agent.seen.v1", TICK = 30000, MOST = 200, LIVE = 10 * 60 * 1000;   // LIVE: "connected" for 10 minutes after the last sighting
  const fns = new Set();
  let seen = {}, cover = null, asked = false, timer = null;
  const cloud = () => typeof inCloud === "function" && inCloud();
  const load = () => {
    try {
      const o = JSON.parse(localStorage.getItem(KEY) || "{}"), out = {};
      if (o && typeof o === "object" && !Array.isArray(o)) for (const [k, v] of Object.entries(o).slice(0, MOST)) if (Number.isFinite(v) && v > 0 && k.length <= 80) out[k] = v;
      return out;
    } catch (e) { return {}; }
  };
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(seen)); } catch (e) { /* (kept for this visit only) */ } };
  const fire = () => { for (const fn of [...fns]) { try { fn(); } catch (e) { /* a listener's own trouble */ } } };
  // the local app: what the server knows, asked once (later news comes with the event stream). Not before GET /api/info
  // has answered: until then nobody knows whether this page is the local app or the hosted one, cloud() says no in both,
  // and the question would be refused (401) and open a key or sign-in box that nobody asked for
  function ask() {
    if (asked || cloud() || typeof api !== "function" || typeof APP === "undefined" || !APP.info) return;
    asked = true;
    api("/api/agent/presence").then((r) => { const at = Number(r?.last_seen) || 0; if (at > (seen["*"] || 0)) { seen["*"] = at; fire(); } })
      .catch(() => { asked = false; });
  }
  const P = {
    get(projectId) {
      ask();
      const id = projectId == null ? "" : String(projectId);
      // "" = a project not made yet (the new-project form) or the top bar's button: any project's agent counts. The cloud
      // reads every scope that was seen and still has a live, unpaused address; the local bridge reaches every project.
      if (!id && cloud()) {
        let best = 0;
        for (const [k, v] of Object.entries(seen)) {
          if (!(v > best)) continue;
          let ok = true;
          if (cover) { try { ok = !!cover(k); } catch (e) { ok = false; } }
          if (ok) best = v;
        }
        return { connected: best > 0, lastSeen: best };
      }
      const lastSeen = Math.max(Number(seen["*"]) || 0, id ? Number(seen[id]) || 0 : 0);
      let ok = lastSeen > 0;
      // (the cloud's addresses live in this tab; the local app's bridge needs none: its server's word is enough)
      if (ok && cover && cloud()) { try { ok = !!cover(id); } catch (e) { ok = false; } }
      return { connected: ok, lastSeen: ok ? lastSeen : 0 };
    },
    // off = never seen · ready = seen, but not in the last 10 minutes · connected = seen in the last 10 minutes (the
    // 🤖 choices are offered unless "off"; the top bar's "My AI Agent" button shows ● for "connected" only)
    state(projectId) {
      const g = P.get(projectId);
      return !g.connected ? "off" : Date.now() - g.lastSeen < LIVE ? "connected" : "ready";
    },
    LIVE,
    on(fn) {
      if (typeof fn !== "function") return () => {};
      fns.add(fn);
      if (!timer) timer = setInterval(fire, TICK);
      return () => { fns.delete(fn); if (!fns.size && timer) { clearInterval(timer); timer = null; } };
    },
    seen(scope, at) {
      const k = scope == null || scope === "" ? "*" : String(scope), when = Number(at) > 0 ? Number(at) : Date.now();
      if (k.length > 80 || !(when > (seen[k] || 0))) return;
      seen[k] = when;
      const keys = Object.keys(seen);
      if (keys.length > MOST) for (const old of keys.sort((a, b) => seen[a] - seen[b]).slice(0, keys.length - MOST)) delete seen[old];
      if (cloud()) save();
      fire();
    },
    setCover(fn) { cover = typeof fn === "function" ? fn : null; fire(); },
    changed: fire,
    wipe() { seen = {}; asked = false; try { localStorage.removeItem(KEY); } catch (e) { /* nothing kept */ } fire(); },
  };
  // the cloud keeps its times over a reload; the local app asks its server (get() -> ask)
  seen = load();
  window.AgentPresence = P;
})();

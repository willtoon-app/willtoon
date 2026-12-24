# SPDX-License-Identifier: AGPL-3.0-only
"""Is the person's own AI agent connected? The local app's answer for the page (web/agent_presence.js).

The agent bridge (mcp/backend_local.mjs) marks every request it sends with the header X-Willtoon-Who: agent. The
server notes the time of the last such request: "connected" = one was seen at least once (kept over a restart in one
small file of the user's folder), and the page shows a green dot while the last one is not older than ten minutes.
Nothing else is kept: no address, no tool name, no project.

    Presence(path, notify).seen()   an agent request arrived (cheap: the file and the event at most every EVERY seconds)
    Presence(path, notify).get()    -> {"seen": bool, "last_seen": ms since 1970, 0 = never}
"""
import json
import os
import threading
import time

EVERY = 20.0   # seconds between two writes of the file / two "agent" events while requests keep coming


class Presence:
    def __init__(self, path, notify=None, clock=time.time, every=EVERY):
        self.path, self.notify, self.clock, self.every = path, notify, clock, every
        self.lock = threading.Lock()
        self.last = 0.0   # the last agent request (seconds)
        self.told = 0.0   # … the one last written and told
        try:
            with open(path, encoding="utf-8") as f:
                v = json.load(f).get("last_seen")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e13:
                self.last = min(float(v) / 1000.0, self.clock())   # (a clock set back never makes "seen in the future")
        except (OSError, ValueError, AttributeError):
            pass

    def get(self):
        return {"seen": self.last > 0, "last_seen": int(self.last * 1000)}

    def seen(self):
        with self.lock:
            now = self.clock()
            self.last = now
            if now - self.told < self.every:
                return
            self.told = now
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"last_seen": int(now * 1000)}, f)
            os.replace(tmp, self.path)
        except OSError:
            pass   # (the answer still holds for this run of the server)
        if self.notify:
            self.notify("agent", {"last_seen": int(now * 1000)})

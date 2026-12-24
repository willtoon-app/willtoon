# SPDX-License-Identifier: AGPL-3.0-only
"""The gate every graphics-card stage passes (rule kept from the Manga tab: one thing on the card at a time).

- In this process: one holder at a time ("llm" = the managed translator model while it is loaded; "vision:<id>" = a worker
  `detect` / `inpaint` stage). A vision stage first asks the managed model to stop (after its current reply).
- Between programs (optional): `gpu.lock_file` = an flock held for as long as this process holds the gate.
- Optional: `gpu.busy_url` = a ComfyUI-style /queue; while it lists a running or waiting job, no stage starts.
- Before the managed model loads: at least `gpu.min_free_ram_gb` of free RAM.
- `gpu.exclusive = false` (a card big enough for everything at once): the translator model does not take the gate, so it
  stays loaded while a vision stage runs; vision stages still take turns among themselves and with other programs.
- The lettering's page workers (`typeset`) do not take the gate: they letter next to the loaded translator model. But
  their leftover check may put small models on the card (worker/typeset.check_left: manga-ocr and the layout model for a
  Japanese source), and on a small card the translator model's LOAD failed when it fell together with that (12 GB:
  `cudaMalloc failed`, the project stopped, when the first page was empty and so lettered before the first load). So on an
  exclusive card the two take turns (`side`, `side_busy`): a load waits for the page workers on the card, and a page worker
  waits while a load runs. Once the model is loaded they share the card as before. Not exclusive: no turns.
"""
import contextlib
import fcntl
import json
import os
import threading
import time
import urllib.request

# A translator load turned away by the lettering's page workers claims the next turn for this long (renewed at every
# refusal; the loader tries again every few seconds): page workers that would start meanwhile wait, so the load is not
# put off by one batch after another. A loader that gave up (a stopped project) keeps nobody waiting longer than this.
SIDE_CLAIM = 10.0
# The waiting reason the project shows while its translator load waits for page workers: one the page already says in
# every language (web/i18n.js srv.gpuInUse).
SIDE_WHY = "the graphics card is in use"


class Gate:
    def __init__(self, cfg):
        g = cfg.get("gpu") or {}
        self.exclusive = g.get("exclusive", True) is not False
        self.lock_file = g.get("lock_file") or ""
        self.busy_url = g.get("busy_url") or ""
        self.min_ram_gb = float(g.get("min_free_ram_gb") or 0)
        self._mu = threading.Lock()
        self.holder = None
        self._fd = None
        self._side_cv = threading.Condition()
        self.sides = 0          # lettering page workers running (counted on an exclusive card only)
        self._claim = None      # time.monotonic() of the last load turned away by them (None: no claim)

    # ------------------------------------------------------------ outside this process
    def external_busy(self):
        """True while the busy_url queue lists a running or waiting job. An unreachable URL counts as free (the other
        program is not running)."""
        if not self.busy_url:
            return False
        try:
            with urllib.request.urlopen(self.busy_url, timeout=3) as r:
                q = json.load(r)
            return bool(q.get("queue_running")) or bool(q.get("queue_pending"))
        except Exception:
            return False

    @staticmethod
    def free_ram_gb():
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) / 1024 / 1024
        except OSError:
            pass
        return 0.0

    def ram_ok(self):
        return self.free_ram_gb() >= self.min_ram_gb

    # ------------------------------------------------------------ the gate
    def try_take(self, who):
        """Take the gate if nobody holds it (here and, with lock_file, in other programs). -> bool, never waits.
        "llm" (the managed model's load) is also refused while lettering page workers are on the card (side_busy)."""
        if who == "llm" and not self.exclusive:
            return True
        if who == "llm" and self.side_busy():
            return False
        with self._mu:
            if self.holder is not None:
                return self.holder == who
            if self.lock_file:
                try:
                    os.makedirs(os.path.dirname(os.path.abspath(self.lock_file)), exist_ok=True)
                    fd = os.open(self.lock_file, os.O_RDWR | os.O_CREAT, 0o666)
                except OSError:
                    return False
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    os.close(fd)
                    return False
                self._fd = fd
            self.holder = who
        if who == "llm":
            with self._side_cv:   # the load has its turn: from here page workers wait on loading() (side)
                self._claim = None
                self._side_cv.notify_all()
        return True

    def release(self, who):
        with self._mu:
            if self.holder != who:
                return
            if self._fd is not None:
                try:
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
                finally:
                    os.close(self._fd)
                    self._fd = None
            self.holder = None

    @contextlib.contextmanager
    def hold(self, who, check=None, on_wait=None, make_room=None, poll=3.0):
        """Wait until the card is free, hold it for the `with` block. check() may raise to give up (a stopped project);
        on_wait(reason) is called while waiting; make_room() is called when the managed model holds the card here."""
        while True:
            if check:
                check()
            reason = None
            if self.external_busy():
                reason = "another program is using the graphics card"
            else:
                if self.holder == "llm" and make_room:
                    make_room()
                if self.try_take(who):
                    break
                reason = "the graphics card is in use" + (" (translator model)" if self.holder == "llm" else "")
            if on_wait:
                on_wait(reason)
            time.sleep(poll)
        try:
            yield
        finally:
            self.release(who)

    # ------------------------------------------------------------ the translator's load and the lettering's page workers
    def side_busy(self):
        """Exclusive card: the waiting reason when the translator model may not LOAD now because lettering page workers
        are on the card, else None. A refusal claims the next turn (SIDE_CLAIM): page workers that would start now wait."""
        if not self.exclusive:
            return None
        with self._side_cv:
            if not self.sides:
                return None
            self._claim = time.monotonic()
            return SIDE_WHY

    @contextlib.contextmanager
    def side(self, loading=None, check=None, poll=0.25):
        """One lettering page worker for the `with` block. Exclusive card: first wait while the translator model loads
        (`loading()` true) or a turned-away load claims its turn; then counted, so a load waits until it is done.
        check() may raise to give up the wait. Not exclusive: nothing waits and nothing is counted."""
        if not self.exclusive:
            yield
            return
        with self._side_cv:
            while (loading is not None and loading()) or \
                    (self._claim is not None and time.monotonic() - self._claim < SIDE_CLAIM):
                if check:
                    check()
                self._side_cv.wait(poll)
            self.sides += 1
        try:
            yield
        finally:
            with self._side_cv:
                self.sides -= 1
                self._side_cv.notify_all()

    def side_wait(self, timeout):
        """Sleep at most `timeout` seconds; wake as soon as no lettering page worker is on the card."""
        with self._side_cv:
            self._side_cv.wait_for(lambda: not self.sides, timeout)

    def status(self):
        return {"holder": self.holder, "exclusive": self.exclusive, "lock_file": bool(self.lock_file), "busy_url": bool(self.busy_url)}

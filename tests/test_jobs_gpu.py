# SPDX-License-Identifier: AGPL-3.0-only
"""gpu.py and llm.py without any model: the gate (one holder, flock between programs, busy_url, free RAM), managed mode
refusals before anything is started (not installed, card taken, not enough RAM), external mode (URL forms, API key header,
HTTP errors), and the queue's wait while the model is busy. llama-server is never started: server_bin is a dummy,
non-executable file and every managed path tested stops before the launch. Usage: <python> tests/test_jobs_gpu.py"""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import config as config_mod  # noqa: E402
from transapp import llm as llm_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()
root = tmp_root("gpu_")
fake = FakeLLM(api_key="made-up-key").start()
cfg = make_cfg(root, fake.url, gpu={"busy_url": fake.url + "/queue"})

# ---- gate
a, b = Gate(cfg), Gate(cfg)   # two programs sharing one lock file
check(a.try_take("vision:1") and a.holder == "vision:1", "take the gate")
check(not a.try_take("llm"), "a second holder in the same process waits")
check(not b.try_take("vision:x"), "another program (same lock file) waits")
a.release("llm")
check(a.holder == "vision:1", "release by a non-holder does nothing")
a.release("vision:1")
check(b.try_take("vision:x") and b.holder == "vision:x", "free again: the other program takes it")
b.release("vision:x")
fake.queue_busy = True
check(a.external_busy(), "busy_url lists a job: busy")
fake.queue_busy = False
check(not a.external_busy(), "busy_url empty: free")
c = Gate(make_cfg(root, fake.url, gpu={"busy_url": "http://127.0.0.1:9/queue", "lock_file": ""}))
check(not c.external_busy(), "busy_url unreachable: counted as free")
check(a.free_ram_gb() > 0, f"free RAM read from /proc/meminfo ({a.free_ram_gb():.1f} GB)")
waits, room = [], []
a.try_take("llm")
t0 = time.time()
with a.hold("vision:2", on_wait=waits.append, make_room=lambda: (room.append(1), a.release("llm")), poll=0.05):
    check(a.holder == "vision:2", "hold: make_room asked the model to leave, then the stage holds the card")
check(a.holder is None and not waits and room, "hold released after the block")
b.try_take("vision:other")
th = threading.Thread(target=lambda: (time.sleep(0.3), b.release("vision:other")))
th.start()
with a.hold("vision:3", on_wait=waits.append, poll=0.05):
    check(waits and "in use" in waits[0], f"hold waits while another program holds the lock ({waits[0] if waits else ''})")
th.join()


class Stop(Exception):
    pass


try:
    b.try_take("vision:other")
    with a.hold("vision:4", check=lambda: (_ for _ in ()).throw(Stop()), poll=0.05):
        pass
    check(False, "check() can give up the wait")
except Stop:
    check(a.holder is None, "check() can give up the wait (nothing held)")
b.release("vision:other")

# ---- gpu.exclusive = false: the translator model does not take the gate; vision stages still take turns
n = Gate(make_cfg(root, fake.url, gpu={"exclusive": False, "lock_file": ""}))
check(n.exclusive is False and Gate(cfg).exclusive is True, "gpu.exclusive read from the config (default true)")
check(n.try_take("llm") and n.holder is None, "not exclusive: the model does not hold the gate")
check(n.try_take("vision:1") and n.try_take("llm") and not n.try_take("vision:2"), "not exclusive: a stage and the model together; stages one at a time")
room2 = []
n.release("vision:1")
with n.hold("vision:3", make_room=lambda: room2.append(1), poll=0.05):
    check(n.holder == "vision:3" and not room2, "not exclusive: a stage never asks the model to leave")
check(n.status()["exclusive"] is False, "gate status tells exclusive")

# ---- config.load: the shared defaults are never changed
before = json.dumps(config_mod.DEFAULTS, sort_keys=True)
os.environ["TRANSAPP_SERVER_PORT"] = "18555"
os.environ["TRANSAPP_GPU_EXCLUSIVE"] = "false"
c1 = config_mod.load(os.path.join(root, "no_such_config.toml"))
del os.environ["TRANSAPP_SERVER_PORT"], os.environ["TRANSAPP_GPU_EXCLUSIVE"]
c2 = config_mod.load(os.path.join(root, "no_such_config.toml"))
check(c1["server"]["port"] == 18555 and c1["gpu"]["exclusive"] is False, "environment overrides are applied")
check(json.dumps(config_mod.DEFAULTS, sort_keys=True) == before and c2["server"]["port"] == 8190 and c2["gpu"]["exclusive"] is True,
      "config.load leaves DEFAULTS alone (the next load is clean)")
check(c2["server"]["cors_origins"] == [] and c2["llm"]["llama_fields"] == "auto", "new keys have defaults")

# ---- managed mode: refusals before anything starts
dummy = os.path.join(root, "llama-server-dummy")
open(dummy, "w").close()   # not executable: even a bug could not start anything
mcfg = make_cfg(root, "http://127.0.0.1:18197", llm={"mode": "managed", "server_bin": "", "model_file": "", "mmproj_file": ""})
g = Gate(mcfg)
m = llm_mod.Llm(mcfg, g)
check(not m.installed() and m.status()["loaded"] is False and m.status()["mode"] == "managed", "managed, no files: not installed")
try:
    m.ensure()
    check(False, "managed without files refused")
except RuntimeError as e:
    check("not installed" in str(e) and m.proc is None, "managed without files: clear error, nothing started")
m.cfg.update({"server_bin": dummy, "model_file": dummy, "mmproj_file": dummy})
check(m.installed(), "managed: files exist = installed")
g.try_take("vision:9")
try:
    m.ensure()
    check(False, "card taken: Busy")
except llm_mod.Busy as e:
    check(e.wait and m.proc is None and g.holder == "vision:9" and not m.loading, "vision stage holds the card: Busy(wait), nothing started")
g.release("vision:9")
fake.queue_busy = True
m.gate.busy_url = fake.url + "/queue"
try:
    m.ensure()
    check(False, "another program busy: Busy")
except llm_mod.Busy as e:
    check(e.wait and m.proc is None and g.holder is None, "busy_url busy: Busy(wait), gate not kept")
fake.queue_busy = False
g.min_ram_gb = 10 ** 6
try:
    m.ensure()
    check(False, "not enough RAM refused")
except RuntimeError as e:
    check("free RAM" in str(e) and m.proc is None and g.holder is None, "not enough RAM: error, gate released, nothing started")
check(m.stop() is False, "stop when nothing runs: False")
mb = m.request_body([{"role": "user", "content": "x"}], 50, {"type": "object"}, "comic_page", 0.3)
check(mb.get("cache_prompt") is True and mb.get("chat_template_kwargs") == {"enable_thinking": False}
      and mb["max_tokens"] == 50 and mb["response_format"]["json_schema"]["name"] == "comic_page",
      "managed: the prompt's unchanged start is reused (cache_prompt on); thinking off; schema sent")
m.close()

# ---- external mode
cfg_e = make_cfg(root, fake.url, llm={"api_key": "made-up-key"})
e = llm_mod.Llm(cfg_e, Gate(cfg_e))
check(e.endpoint() == fake.url + "/v1/chat/completions", "endpoint from the base URL")
e2 = llm_mod.Llm(make_cfg(root, fake.url + "/v1/"))
check(e2.endpoint() == fake.url + "/v1/chat/completions", "a URL ending in /v1 is not doubled")
out = e.complete([{"role": "user", "content": [{"type": "text", "text": "Text pieces of this page:\n{\"id\": 1, \"kind\": \"bubble\", \"text\": \"a\"}"}]}],
                 100, {"type": "object"}, "comic_page")
check(json.loads(out)["lines"][0]["text"] == "TR1 a" and fake.headers[-1] == "Bearer made-up-key", "external: API key sent as Bearer")
check("cache_prompt" not in fake.requests[-1] and fake.requests[-1]["model"] == "fake-model", "external: no llama-only cache_prompt; model name sent")
check(fake.requests[-1].get("chat_template_kwargs") == {"enable_thinking": False}, "llama_fields true: thinking-off field sent")
e_auto = llm_mod.Llm(make_cfg(root, fake.url, llm={"api_key": "made-up-key", "llama_fields": "auto"}))
e_auto.complete([{"role": "user", "content": [{"type": "text", "text": "Text pieces of this page:\n{\"id\": 1, \"kind\": \"bubble\", \"text\": \"a\"}"}]}],
                100, {"type": "object"}, "comic_page")
check("chat_template_kwargs" not in fake.requests[-1] and "cache_prompt" not in fake.requests[-1]
      and fake.requests[-1]["response_format"]["type"] == "json_schema", "external + llama_fields auto: only standard fields sent")
check(e_auto.llama_fields is False and m.llama_fields is True
      and llm_mod.Llm(make_cfg(root, fake.url, llm={"llama_fields": "false"})).llama_fields is False, "llama_fields: auto = managed only; a string is read as a switch")
check(e.status() == {"mode": "external", "model": "fake-model", "loaded": True, "loading": False, "busy": False, "idle_left": None,
                     "vision": True, "installed": True} and e.stop() is False, "external status; stop does nothing")
try:
    e2.complete([{"role": "user", "content": "x"}], 10)
    check(False, "wrong key: error")
except RuntimeError as x:
    check("401" in str(x), f"HTTP error -> RuntimeError ({str(x)[:50]})")
e3 = llm_mod.Llm(make_cfg(root, "http://127.0.0.1:9"))
try:
    e3.complete([{"role": "user", "content": "x"}], 10)
    check(False, "unreachable: error")
except RuntimeError as x:
    check("cannot be reached" in str(x), "unreachable endpoint -> clear error")


# ---- the queue waits while the model is busy (state "waiting", then back)
class SlowStart(llm_mod.Llm):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.refusals = 3

    def complete(self, *a, **k):
        if self.refusals:
            self.refusals -= 1
            raise llm_mod.Busy("a picture stage holds the graphics card", wait=True)
        return super().complete(*a, **k)


seen = []
gate = Gate(cfg_e)
sl = SlowStart(cfg_e, gate)
jobs = Jobs(cfg_e, sl, gate, notify=lambda ev, d: seen.append(d.get("state")))
jobs.poll = 0.05
jid = jobs.create("wait", [], [("1.png", page_png())], {})
check(wait_for(lambda: jobs.read(jid)["state"] == "done", 30), "project done after the model was busy")
i = seen.index("waiting") if "waiting" in seen else -1
check(i > 0 and seen[i - 1] == "translating" and seen[i + 1] == "translating", "translating -> waiting -> translating")
jobs.shutdown()

fake.stop()
check.done()

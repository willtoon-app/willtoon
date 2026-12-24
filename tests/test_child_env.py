# SPDX-License-Identifier: AGPL-3.0-only
"""The processes the app starts: none of them gets the API token, the model key or the variables naming their files (the
GPU worker, the translator's llama-server, the PDF tools). The old IPv6 site-local range is not a public address.
Made-up values only; no process of the app is really started here.

Usage: <python> tests/test_child_env.py"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import config, download, jobs, llm  # noqa: E402

check = Check()
root = tmp_root("childenv_")
NAMES = ("TRANSAPP_SERVER_TOKEN", "TRANSAPP_SERVER_TOKEN_FILE", "TRANSAPP_LLM_API_KEY", "TRANSAPP_LLM_API_KEY_FILE")
saved = {k: os.environ.get(k) for k in NAMES}
for k in NAMES:
    os.environ[k] = "made-up-" + k.lower()
os.environ["TRANSAPP_CHILD_TEST"] = "kept"


def without(env, label):
    left = [k for k in env if k.upper() in NAMES]
    check(not left and env.get("TRANSAPP_CHILD_TEST") == "kept", f"{label}: no token / key variable, the rest kept ({left})")


try:
    # ---- the shared helper
    check(set(NAMES) == config.SECRET_ENV, f"the four names are the ones dropped ({sorted(config.SECRET_ENV)})")
    without(config.child_env(), "config.child_env")
    check(config.child_env(A_B="1")["A_B"] == "1", "config.child_env: extra values added")

    # ---- the GPU worker
    fake = types.SimpleNamespace(cfg={"paths": {"models": "/made/up/models", "fonts": "/made/up/fonts"}}, mp=64.0)
    wenv = jobs.Jobs._worker_env(fake)
    without(wenv, "the GPU worker")
    check(wenv["TRANSAPP_MODELS"] == "/made/up/models" and wenv["TRANSAPP_FONTS"] == "/made/up/fonts"
          and wenv["PYTHONUNBUFFERED"] == "1" and wenv["TRANSAPP_MAX_PAGE_MP"] == "64",
          "the GPU worker: its own variables still set, the page limit passed on")

    # ---- the translator's llama-server (managed mode): the environment it is started with, no process started
    for name in ("llama-server", "model.gguf"):
        with open(os.path.join(root, name), "w") as f:
            f.write("made-up")
    seen = {}

    class Proc:
        def poll(self):
            return 1   # "stopped while loading": ensure() gives up at once

    def popen(cmd, **kw):
        seen.update(cmd=cmd, env=kw.get("env"))
        return Proc()

    real_popen = llm.subprocess.Popen
    llm.subprocess.Popen = popen
    try:
        m = llm.Llm({"llm": {"mode": "managed", "url": "http://127.0.0.1:18599", "server_bin": os.path.join(root, "llama-server"),
                             "model_file": os.path.join(root, "model.gguf"), "vision": False, "idle_seconds": 0,
                             "lib_dir": "/made/up/lib", "api_key": "made-up-key"},
                     "paths": {"data": root}})
        try:
            m.ensure()
        except RuntimeError:
            pass
        m.closed = True
    finally:
        llm.subprocess.Popen = real_popen
    without(seen.get("env") or {}, "the translator's llama-server")
    check(seen.get("env", {}).get("LD_LIBRARY_PATH", "").startswith("/made/up/lib"), "llama-server: its library folder still set")
    check(not any("made-up" in str(a) for a in seen.get("cmd", [])[1:]) and "--api-key" not in seen.get("cmd", []),
          "llama-server: no key on its command line either")

    # ---- the PDF tools: the same environment (pdfinfo / pdftoppm read files from anyone)
    got = {}
    real_run, real_which = download.subprocess.run, download.shutil.which

    def run(cmd, **kw):
        got["env"] = kw.get("env")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    download.subprocess.run, download.shutil.which = run, (lambda n: "/made/up/" + n)
    try:
        try:
            download.pdf_page_count(b"%PDF-1.4 made-up", root)
        except ValueError:
            pass
    finally:
        download.subprocess.run, download.shutil.which = real_run, real_which
    without(got.get("env") or {}, "the PDF tools")

    # ---- _public: the old IPv6 site-local range fec0::/10 is not public
    check(not download._public("fec0::1") and not download._public("feff:ffff::1") and download._public("2001:4860:4860::8888"),
          "fec0::/10 refused, a global IPv6 address still public")
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    os.environ.pop("TRANSAPP_CHILD_TEST", None)

check.done()

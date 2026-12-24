# SPDX-License-Identifier: AGPL-3.0-only
"""GET /api/info `folder` (transapp/server.py install_folder): the folder this app is installed in, which ⚙ Settings →
Agent connection fills into the agent's lines. A file path of this machine: told only to this machine or behind the
access key. Checked through a real HTTP client on 127.0.0.1 (no token: told; a proxy header: not told; with the token:
only with it, and then told) and with made-up peers (another machine's address, IPv6 loopback, an IPv4-mapped loopback,
no peer). Usage: <python> tests/test_info_folder.py"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, tmp_root  # noqa: E402
from transapp import config, server  # noqa: E402

check = Check()
root = tmp_root("info_folder_")
fake = FakeLLM().start()


async def start(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, f"http://127.0.0.1:{port}"


async def info(s, base, headers=None):
    async with s.get(base + "/api/info", headers=headers or {}) as r:
        return r.status, (await r.json())


async def main():
    async with aiohttp.ClientSession() as s:
        # ---- no access key: this machine is told, a request through a proxy is not
        runner, base = await start(make_cfg(root, fake.url))
        try:
            st, j = await info(s, base)
            check(st == 200 and j.get("folder") == config.REPO, f"no key, from 127.0.0.1: the folder is told ({j.get('folder')!r})")
            for h in server.PROXY_HEADERS:
                st, j = await info(s, base, {h: "203.0.113.7"})
                check(st == 200 and "folder" not in j, f"no key, a {h} header (a proxy on this machine): no folder")
        finally:
            await runner.cleanup()
        # ---- an access key: /api/info needs it; with it, the folder is told (also through a proxy)
        runner, base = await start(make_cfg(root, fake.url, server={"token": "made-up-key-1"}))
        try:
            st, j = await info(s, base)
            check(st == 401 and "folder" not in j, f"with a key: GET /api/info without it is refused ({st})")
            st, j = await info(s, base, {"Authorization": "Bearer wrong"})
            check(st == 401 and "folder" not in j, "with a key: a wrong key is refused, no folder")
            st, j = await info(s, base, {"Authorization": "Bearer made-up-key-1"})
            check(st == 200 and j.get("folder") == config.REPO, "with the key: the folder is told")
            st, j = await info(s, base, {"Authorization": "Bearer made-up-key-1", "X-Forwarded-For": "203.0.113.7"})
            check(st == 200 and j.get("folder") == config.REPO, "with the key, through a proxy: told (the key is the proof)")
        finally:
            await runner.cleanup()


class Transport:
    def __init__(self, peer):
        self.peer = peer

    def get_extra_info(self, name):
        return self.peer if name == "peername" else None


class Req:
    def __init__(self, peer, headers=None):
        self.transport = Transport(peer) if peer != "none" else None
        self.headers = headers or {}


asyncio.run(main())
no_key = {"server": {"token": ""}}
for peer, want, what in [(("192.168.1.20", 5555), None, "another machine on the LAN"),
                         (("203.0.113.7", 5555), None, "a machine on the internet"),
                         (("10.0.0.2", 5555), None, "a private address that is not this machine"),
                         (("127.0.0.1", 5555), config.REPO, "127.0.0.1"),
                         (("127.8.9.10", 5555), config.REPO, "127.8.9.10 (all of 127.0.0.0/8 is this machine)"),
                         (("::1", 5555, 0, 0), config.REPO, "::1"),
                         (("::ffff:127.0.0.1", 5555, 0, 0), config.REPO, "::ffff:127.0.0.1 (IPv4-mapped loopback)"),
                         (("::ffff:192.168.1.20", 5555, 0, 0), None, "::ffff:192.168.1.20 (IPv4-mapped LAN)"),
                         (("fe80::1%eth0", 5555, 0, 2), None, "fe80::1%eth0 (a link-local neighbour)"),
                         ("", None, "an empty peer"), (None, None, "no peer (a Unix socket)"), ("none", None, "no transport")]:
    check(server.install_folder(no_key, Req(peer)) == want, f"no key, peer {what}: {'told' if want else 'not told'}")
check(server.install_folder({"server": {"token": "k"}}, Req(("203.0.113.7", 5555))) == config.REPO,
      "with a key (the middleware has checked it): told whatever the peer")
check(server.install_folder({"server": {}}, Req(("127.0.0.1", 5555), {"Forwarded": "for=203.0.113.7"})) is None,
      "no key, from 127.0.0.1 with Forwarded: not told")
fake.stop()
sys.exit(check.done())

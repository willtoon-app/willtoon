# SPDX-License-Identifier: AGPL-3.0-only
"""The npm package of the local agent connector and its MCP Registry entry (tools/make_mcp_package.py): exactly the files
the program needs, nothing private in them, no dependency and no install script, one name and one version everywhere, the
registry's limits, the rule that a changed package needs a higher version than the published one; and, where npm is
installed, the real thing: packed, installed without network into an empty folder, started through npm's own link, all
tools listed, friendly words while no Willtoon app runs. Nothing is uploaded, no address outside this computer is asked.
Usage: <python> tests/test_mcp_package.py"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, free_port, tmp_root  # noqa: E402
from tools import make_mcp_package as mp  # noqa: E402

check = Check()
root = tmp_root("mcppkg_")
URL = "https://github.com/made-up/comic-app"
NODE, NPM = shutil.which("node"), shutil.which("npm")
files = mp.source_files()
pkg, entry = mp.build(files, URL), mp.registry_entry(files, URL)
p = json.loads(pkg["package.json"])

# ---- what goes in: a new file of the connector is added here on purpose, or not at all
WANT = ["LICENSE", "README.md", "backend_local.mjs", "draw_core.mjs", "find_core.mjs", "letter_tools.mjs", "lettering.json",
        "package.json", "prompts.json", "prompts.mjs", "review_core.mjs", "tools.json", "tools.mjs", "willtoon_mcp.mjs"]
check(sorted(pkg) == sorted(WANT), f"the package holds exactly its files ({sorted(set(pkg) ^ set(WANT)) or 'none other'})")
check(all(pkg[n] == files["mcp/" + n] for n in pkg if "mcp/" + n in files), "each program file is the repository's, byte for byte")
check(mp.faults(files, pkg, entry) == [], f"nothing to complain about: {mp.faults(files, pkg, entry)}")
check(not {"scripts", "dependencies", "optionalDependencies", "peerDependencies"} & set(p), "no install script, no dependency")
imports = {m for n, d in pkg.items() if n.endswith(".mjs") for m in re.findall(r'^import[^;]*?from "([^"]+)"', d.decode("utf-8"), re.M)}
check(imports and all(m.startswith(("./", "node:")) for m in imports), f"the program imports only its own files and Node's: {sorted(imports)}")
check("author" not in p and "maintainers" not in p and "contributors" not in p, "no person is named")

# ---- one name, one version, the registry's limits
v = mp.version(files)
check(p["version"] == entry["version"] == entry["packages"][0]["version"] == v, f"one version everywhere ({v})")
check(p["mcpName"] == entry["name"] == "com.willtoon/willtoon-mcp" and entry["name"].count("/") == 1, "package.json names the registry's entry")
check(entry["packages"][0]["identifier"] == p["name"] == mp.NAME and "fileSha256" not in entry["packages"][0], "the entry names the npm package")
check(1 <= len(entry["description"]) <= 100 and 1 <= len(entry["title"]) <= 100, f"the description fits ({len(entry['description'])} of 100)")
check(entry["repository"]["url"] == URL and URL in pkg["README.md"].decode("utf-8"), "the repository's address is in the entry and the README")
env = {e["name"]: e for e in entry["packages"][0]["environmentVariables"]}
start = pkg[mp.START].decode("utf-8")
check(all("process.env." + n in start for n in env) and not any(e["isRequired"] for e in env.values()) and env["WILLTOON_TOKEN"]["isSecret"],
      "the settings of the entry are the program's; none has to be filled in; the key counts as a secret")
words = pkg["README.md"].decode("utf-8") + json.dumps(entry)
check(not re.search(r"\bchapters?\b|\braw\b|professional|\baccura|\b\d+ (?:languages|tools)\b", words, re.I), "the words: project, no numbers that go stale, no promises")
known = {t["name"] for t in json.loads(pkg["tools.json"])["tools"]}
check({"get_page_lines", "edit_line", "find_in_project", "replace_in_project", "set_name", "set_line_style", "fill_area", "draw_strokes",
       "set_panel_frames", "undo", "redo", "hand_in_translations", "continue_project", "export_project", "new_project"} <= known,
      "every ability the README names is a tool")
for flag in re.findall(r"`(--[a-z-]+)", pkg["README.md"].decode("utf-8")):
    if flag not in ("--scope", "--transport", "--add-mcp"):
        check(f'"{flag}"' in start, f"README: {flag} is an option of the program")

# ---- the second name works too; bad ones and private things are refused
second = mp.build(files, URL, "willtoon-mcp-server")
check(json.loads(second["package.json"])["name"] == "willtoon-mcp-server" and b'"-y", "willtoon-mcp-server"' in second["README.md"]
      and json.loads(second["package.json"])["bin"] == {"willtoon-mcp": mp.START}, "another name: in package.json and in every line of the README")
r = subprocess.run([sys.executable, "-B", os.path.join(mp.REPO, "tools", "make_mcp_package.py"), "--out", os.path.join(root, "no"), "--repo-url",
                    "https://github.com/" + mp.BLANK], capture_output=True, text=True, timeout=60)
check(r.returncode == 2 and "--repo-url" in r.stderr and not os.path.exists(os.path.join(root, "no")), "without the repository's address nothing is made")
for bad in ("Willtoon", "will toon", "", "../x"):
    try:
        mp.build(files, URL, bad)
        check(False, f"the name {bad!r} is refused")
    except mp.PackageError:
        check(True, f"the name {bad!r} is refused")
for what, text in (("a path", "// /home/someone/x"), ("a key", "npm_" + "a" * 36), ("a private key", "-" * 5 + "BEGIN"), ("a connection address", "wtl1.0123456789abcdef"),
                   ("a private address", "192.168.1.20"), ("an e-mail address", "someone@example.org")):
    dirty = dict(pkg, **{"tools.mjs": pkg["tools.mjs"] + text.encode()})
    check(len(mp.faults(files, dirty, entry)) == 1, f"{what} in a file stops the package")
check(any("scripts" in f for f in mp.faults(files, dict(pkg, **{"package.json": json.dumps(dict(p, scripts={"postinstall": "x"})).encode()}), entry)),
      "an install script stops the package")

# ---- a release cannot forget the version
def after(last, changed=False, new=None):
    f = dict(files, **{mp.PUBLISHED: json.dumps(last).encode()})
    if changed:
        f["mcp/tools.mjs"] += b"\n// changed\n"
    if new:
        f["mcp/" + mp.START] = f["mcp/" + mp.START].replace(f'version: "{v}"'.encode(), f'version: "{new}"'.encode())
    return mp.faults(f, mp.build(f, URL), mp.registry_entry(f, URL))


major, minor, small = mp.number(v)
up = f"{major}.{minor}.{small + 1}"
out = {"name": mp.NAME, "version": v, "contents": mp.contents(files)}
check(after(out) == [], "published and unchanged: fine")
check(any("raise the version" in f for f in after(out, changed=True)), "changed after it was published, same version: stopped")
check(after(out, changed=True, new=up) == [], "changed and a higher version: fine")
check(any("raise the version" in f for f in after(dict(out, version=f"{major}.{minor}.{small + 2}"), changed=True, new=up)), "a lower version than the published one: stopped")
check(any("went out as" in f for f in after(dict(out, name="willtoon-mcp-server"))), "another name than the published one: stopped")
check(mp.contents(files) == mp.contents(dict(files)) and mp.number("1.10.0") > mp.number("1.9.0"), "versions are compared as numbers")

# ---- the program through a link, as npm starts it (without npm)
folder = os.path.join(root, "plain")
os.makedirs(folder)
for n, d in pkg.items():
    with open(os.path.join(folder, n), "wb") as f:
        f.write(d)


def run(cmd, lines=(), env=None, cwd=None):
    text = "".join(json.dumps(x) + "\n" for x in lines)
    r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=60, cwd=cwd, env=dict(os.environ, **(env or {})))
    return r, [json.loads(x) for x in r.stdout.splitlines()] if lines else r.stdout


HELLO = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
         {"jsonrpc": "2.0", "method": "notifications/initialized"},
         {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
         {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_projects", "arguments": {}}}]


def stranger(cmd, what, cwd=None):
    """Somebody adds the connector and has no Willtoon app running."""
    r, got = run(cmd + ["--server", f"http://127.0.0.1:{free_port()}"], HELLO, cwd=cwd)
    by = {m["id"]: m for m in got}
    if not check(sorted(by) == [1, 2, 3] and by[1]["result"]["serverInfo"]["version"] == v, f"{what}: it starts and says hello ({r.stderr.strip()[:80]})"):
        return
    check({t["name"] for t in by[2]["result"]["tools"]} == known, f"{what}: it lists all tools without an app")
    res = by[3]["result"]
    said = res["content"][0]["text"]
    check(res["isError"] and "start it" in said and "free and open source" in said and "https://willtoon.com/connect" in said and "Error" not in said,
          f"{what}: no app is running: it says what to do ({said[:60]}…)")


if NODE:
    link = os.path.join(root, "willtoon-mcp")
    try:
        os.symlink(os.path.join(folder, mp.START), link)
    except OSError:
        link = ""   # (Windows without the right to make links: npm makes a .cmd file there)
    if link:
        r, text = run([NODE, link, "--version"])
        check(text.strip() == v, f"started through a link: it answers ({text.strip() or 'nothing'})")
        stranger([NODE, link], "through a link")
    r, text = run([NODE, os.path.join(folder, mp.START), "--help"])
    check("Your agent app starts this program" in text and "https://willtoon.com/connect" in text, "--help says who starts it and where to read on")
    r = subprocess.run([NODE, "--input-type=module", "-e", f"import({json.dumps(os.path.join(folder, mp.START))}).then(() => console.log('quiet'))"],
                       capture_output=True, text=True, timeout=60)
    check(r.stdout.strip() == "quiet" and not r.stderr.strip(), "imported by another program: it does not start")
else:
    print("SKIP: node is not installed")

# ---- the real package: npm packs it and installs it into an empty folder, without network
if NODE and NPM and os.name == "posix":
    quiet = {"npm_config_cache": os.path.join(root, "npmcache"), "npm_config_userconfig": os.path.join(root, "npmrc"),
             "npm_config_update_notifier": "false", "npm_config_registry": "http://127.0.0.1:9", "HOME": root}
    made = os.path.join(root, "made")
    r = subprocess.run([sys.executable, "-B", os.path.join(mp.REPO, "tools", "make_mcp_package.py"), "--out", made, "--repo-url", URL, "--npm", NPM],
                       capture_output=True, text=True, timeout=120, env=dict(os.environ, **quiet))
    tgz = os.path.join(made, f"{mp.NAME}-{v}.tgz")
    check(r.returncode == 0 and os.path.isfile(tgz), f"made with npm: {(r.stdout + r.stderr).strip()[-120:]}")
    with tarfile.open(tgz) as t:
        inside = {m.name: t.extractfile(m).read() for m in t.getmembers()}
    check(inside == {"package/" + n: d for n, d in pkg.items()}, "the packed file holds the same files and bytes")
    check(json.load(open(os.path.join(made, "server.json"), encoding="utf-8")) == entry, "server.json is the entry")
    empty = os.path.join(root, "empty")
    os.makedirs(empty)
    r = subprocess.run([NPM, "install", "--offline", "--no-audit", "--no-fund", tgz], capture_output=True, text=True, timeout=120,
                       cwd=empty, env=dict(os.environ, **quiet))
    there = sorted(n for n in os.listdir(os.path.join(empty, "node_modules")) if not n.startswith("."))
    check(r.returncode == 0 and there == [mp.NAME], f"installed without network into an empty folder: {there}")
    program = os.path.join(empty, "node_modules", ".bin", "willtoon-mcp")
    check(os.path.islink(program), "npm starts it through a link")
    stranger([program], "installed", cwd=empty)
    r = subprocess.run([sys.executable, "-B", os.path.join(mp.REPO, "tools", "make_mcp_package.py"), "--out", made, "--repo-url", URL],
                       capture_output=True, text=True, timeout=60)
    check(r.returncode == 2 and "not empty" in r.stderr, "a folder with files in it is left alone")
else:
    print("SKIP: npm is not installed (packing and installing were not tried)")

shutil.rmtree(root, ignore_errors=True)
check.done()

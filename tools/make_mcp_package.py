# SPDX-License-Identifier: AGPL-3.0-only
"""Build the npm package of the local agent connector (mcp/) and its entry for the MCP Registry.

    python tools/make_mcp_package.py --out DIR [--repo-url https://github.com/<owner>/<name>] [--npm PATH]
    python tools/make_mcp_package.py --check             build in memory, run every check, write nothing
    python tools/make_mcp_package.py --published         after a release on npm: note its version and contents

DIR must be empty or not exist yet. It gets package/ (the package's files), <name>-<version>.tgz (what `npm pack` makes
of them: the file to publish) and server.json (the registry entry). Nothing is uploaded.

One place for each thing:
- the package's name on npm: NAME below;
- the version: SERVER_INFO in mcp/willtoon_mcp.mjs. The package, the registry entry and the program's own --version all
  take it from there. A published version can never be changed, on npm or in the registry, so --check fails when the
  package's contents differ from the last published ones (tools/mcp_published.json) and the version is not higher;
- the words: tools/mcp_package/README.md (NPM-NAME and REPO-ADDRESS are filled in) and DESCRIPTION below.
The package holds only what the program loads (needed(): its imports and its three data files), LICENSE, README.md and
package.json. It needs nothing else from npm and runs no script when it is installed.
Python standard library; --out also needs npm.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
NAME = "willtoon-mcp"   # the name on npm, here and nowhere else. Taken there? Then "willtoon-mcp-server"
REPO_URL = "https://github.com/willtoon-app/willtoon"   # the public repository has its own address here
BLANK = "OWNER" + "/REPO"   # (in two pieces, so that it stays what it is there)
REGISTRY_NAME = "com.willtoon/willtoon-mcp"   # the registry's name for it: our domain, turned round
TITLE = "Willtoon"
DESCRIPTION = "Your AI agent edits comics translated with Willtoon: lines, names, lettering, artwork, with undo."
SITE = "https://willtoon.com"
ICON = {"src": SITE + "/apple-touch-icon.png", "mimeType": "image/png", "sizes": ["180x180"]}
SCHEMA = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
START = "willtoon_mcp.mjs"
DATA = ["tools.json", "prompts.json", "lettering.json"]   # read by START beside itself
README = "tools/mcp_package/README.md"
PUBLISHED = "tools/mcp_published.json"
NPM_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*\Z")
# nothing of the computer it was made on, no key, no address of a private net, no e-mail address
NEVER = [("a path of this computer", r"/home/|/Users/|/media/|[A-Z]:\\\\?Users"),
         ("a key", r"-{5}BEGIN|\bnpm_[A-Za-z0-9]{20}|\bgh[pousr]_[A-Za-z0-9]{20}|\bsk[-_][A-Za-z0-9_-]{16}|eyJ[A-Za-z0-9_-]{20}|\bwt[lp]1\.[0-9a-f]{8}"),
         ("a private address", r"\b(?:10\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b"),
         ("an e-mail address", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
         ("a blank", r"\{\{|NPM-NAME|REPO-ADDRESS|" + BLANK)]


class PackageError(Exception):
    pass


def source_files():
    """{path: bytes} of the public tree: what the package is made of is what the repository shows."""
    rels = ["LICENSE", README, PUBLISHED] + ["mcp/" + n for n in sorted(os.listdir(os.path.join(REPO, "mcp")))
                                             if n.endswith((".mjs", ".json"))]
    out = {}
    for rel in rels:
        with open(os.path.join(REPO, rel), "rb") as f:
            out[rel] = f.read()
    return out


def needed(files):
    """The files of mcp/ the program loads: START, what it imports (followed through), its data files."""
    todo, seen = [START], []
    while todo:
        n = todo.pop(0)
        if n in seen:
            continue
        if "mcp/" + n not in files:
            raise PackageError(f"mcp/{n} is missing")
        seen.append(n)
        text = files["mcp/" + n].decode("utf-8")
        todo += re.findall(r"""(?:from\s+|import\s*\(?\s*|HERE,\s*)["'](?:\./)?([a-z_]+\.mjs)["']""", text)
    return sorted(seen + DATA)


def version(files):
    m = re.findall(r'^const SERVER_INFO = \{[^\n]*\bversion: "(\d+\.\d+\.\d+)" \};$', files["mcp/" + START].decode("utf-8"), re.M)
    if len(m) != 1:
        raise PackageError(f"mcp/{START}: SERVER_INFO with one version like 1.2.3 is not there")
    return m[0]


def build(files, repo_url, name=NAME):
    """-> {file name in the package: bytes}"""
    v = version(files)
    if not NPM_NAME.match(name):
        raise PackageError(f"{name!r} is no name npm takes (small letters, digits, - . _)")
    pkg = {
        "name": name, "version": v, "mcpName": REGISTRY_NAME,
        "description": DESCRIPTION,
        "keywords": ["mcp", "model-context-protocol", "ai-agent", "comics", "translation", "lettering"],
        "license": "AGPL-3.0-only", "homepage": SITE,
        "repository": {"type": "git", "url": f"git+{repo_url}.git", "directory": "mcp"},
        "bugs": {"url": repo_url + "/issues"},
        "type": "module", "bin": {"willtoon-mcp": START}, "engines": {"node": ">=18"},
    }
    names = needed(files)
    pkg["files"] = names
    readme = files[README].decode("utf-8").replace("NPM-NAME", name).replace("REPO-ADDRESS", repo_url)
    out = {n: files["mcp/" + n] for n in names}
    out["LICENSE"] = files["LICENSE"]
    out["README.md"] = readme.encode("utf-8")
    out["package.json"] = (json.dumps(pkg, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return dict(sorted(out.items()))


def registry_entry(files, repo_url, name=NAME):
    v = version(files)
    return {
        "$schema": SCHEMA, "name": REGISTRY_NAME, "title": TITLE, "description": DESCRIPTION, "version": v,
        "websiteUrl": SITE, "icons": [ICON],
        "repository": {"url": repo_url, "source": "github", "subfolder": "mcp"},
        "packages": [{
            "registryType": "npm", "registryBaseUrl": "https://registry.npmjs.org", "identifier": name, "version": v,
            "runtimeHint": "npx", "transport": {"type": "stdio"},
            "environmentVariables": [
                {"name": "WILLTOON_SERVER", "format": "string", "isRequired": False, "default": "http://127.0.0.1:8190",
                 "description": "Address of the Willtoon app on this computer. Leave it as it is unless you changed the app's port."},
                {"name": "WILLTOON_TOKEN", "format": "string", "isRequired": False, "isSecret": True,
                 "description": "Only if you gave your Willtoon app an access key. Otherwise leave it empty."},
            ],
        }],
    }


def contents(files):
    """One hash over the package's files, the same whatever the repository's address is."""
    h = hashlib.sha256()
    for n, data in build(files, "-").items():
        h.update(n.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def number(v):
    return tuple(int(x) for x in v.split("."))


def faults(files, pkg, entry):
    """Everything that must not go out, as sentences."""
    out = []
    for n, data in list(pkg.items()) + [("server.json", json.dumps(entry).encode("utf-8"))]:
        text = data.decode("utf-8")
        for what, rx in NEVER:
            m = re.search(rx, text)
            if m and not (n == "LICENSE"):
                out.append(f"{n}: {what}: {m.group(0)[:60]}")
    p = json.loads(pkg["package.json"])
    for key in ("scripts", "dependencies", "optionalDependencies", "peerDependencies", "bundleDependencies"):
        if key in p:
            out.append(f"package.json: {key} (the package needs nothing and runs nothing when it is installed)")
    if not (p["mcpName"] == entry["name"] and p["version"] == entry["version"] == entry["packages"][0]["version"]
            and p["name"] == entry["packages"][0]["identifier"]):
        out.append("package.json and server.json do not name the same package")
    # the registry's own limits
    if not 1 <= len(entry["description"]) <= 100:
        out.append(f"server.json: description has {len(entry['description'])} characters (the registry takes 100)")
    if not re.match(r"^https://github\.com/[\w.-]+/[\w.-]+\Z", entry["repository"]["url"]):
        out.append(f"server.json: repository {entry['repository']['url']}")
    last = json.loads(files[PUBLISHED].decode("utf-8"))
    if last["version"]:
        if contents(files) != last["contents"] and number(p["version"]) <= number(last["version"]):
            out.append(f"the package changed since {last['version']} went out: raise the version in mcp/{START} (SERVER_INFO)")
        if contents(files) == last["contents"] and p["version"] != last["version"]:
            out.append(f"the version is {p['version']}, but nothing changed since {last['version']}")
        if p["name"] != last["name"]:
            out.append(f"the package went out as {last['name']}, not as {p['name']} (NAME)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", help="the empty folder to write the package, its .tgz and server.json into")
    ap.add_argument("--repo-url", default=REPO_URL, help="the public repository's address")
    ap.add_argument("--npm", default=shutil.which("npm"), help="the npm program (default: the one on the PATH)")
    ap.add_argument("--check", action="store_true", help="run every check, write nothing")
    ap.add_argument("--published", action="store_true", help=f"note this version and its contents in {PUBLISHED}")
    a = ap.parse_args(argv)
    if sum(map(bool, (a.out, a.check, a.published))) != 1:
        ap.error("one of --out DIR, --check, --published")
    try:
        files = source_files()
        if BLANK in a.repo_url and a.out:
            raise PackageError("--repo-url https://github.com/<owner>/<name> is needed here")
        url = a.repo_url.replace(BLANK, "x/x")   # (--check and --published: the address does not matter)
        pkg, entry = build(files, url), registry_entry(files, url)
        bad = faults(files, pkg, entry)
    except PackageError as e:
        print(f"make_mcp_package: {e}", file=sys.stderr)
        return 2
    for x in bad:
        print("not ready: " + x, file=sys.stderr)
    if bad:
        return 1
    v = entry["version"]
    if a.published:
        with open(os.path.join(REPO, PUBLISHED), "w", encoding="utf-8") as f:
            json.dump({"name": NAME, "version": v, "contents": contents(files)}, f, indent=1)
            f.write("\n")
        print(f"noted: {NAME} {v}")
        return 0
    last = json.loads(files[PUBLISHED].decode("utf-8"))
    print(f"{NAME} {v}: {len(pkg)} files, {sum(map(len, pkg.values()))} bytes; "
          + ("already on npm, nothing to publish" if last["version"] == v else f"to publish (on npm: {last['version'] or 'nothing yet'})"))
    if a.check:
        return 0
    if os.path.isdir(a.out) and os.listdir(a.out):
        print(f"make_mcp_package: {a.out} is not empty", file=sys.stderr)
        return 2
    if not a.npm:
        print("make_mcp_package: npm is not on the PATH (--npm PATH)", file=sys.stderr)
        return 2
    folder = os.path.join(a.out, "package")
    os.makedirs(folder)
    for n, data in pkg.items():
        with open(os.path.join(folder, n), "wb") as f:
            f.write(data)
        os.chmod(os.path.join(folder, n), 0o755 if n == START else 0o644)
    with open(os.path.join(a.out, "server.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    r = subprocess.run([a.npm, "pack", os.path.abspath(folder), "--pack-destination", os.path.abspath(a.out), "--json", "--ignore-scripts",
                        "--offline", "--no-update-notifier"], capture_output=True, text=True, cwd=a.out)
    if r.returncode:
        print("make_mcp_package: npm pack failed\n" + r.stderr[-800:], file=sys.stderr)
        return 2
    tgz = [n for n in os.listdir(a.out) if n.endswith(".tgz")]
    packed = json.loads(r.stdout)
    packed = packed[0] if isinstance(packed, list) else next(iter(packed.values()))
    if len(tgz) != 1 or sorted(f["path"] for f in packed["files"]) != sorted(pkg):
        print("make_mcp_package: npm packed other files than the ones made here", file=sys.stderr)
        return 2
    with open(os.path.join(a.out, tgz[0]), "rb") as f:
        print(f"{tgz[0]}  sha256 {hashlib.sha256(f.read()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

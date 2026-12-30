# SPDX-License-Identifier: AGPL-3.0-only
"""Pack the browser extension (extension/) for its store: one zip, the same bytes from the same files.

    python tools/make_extension.py --out DIR                 for Firefox: the folder as it is
    python tools/make_extension.py --out DIR --for chrome    for Chrome and Edge: the same scripts, their form of the manifest

The scripts are the same for both; only names in the manifest differ (menus / contextMenus, a background script / a service
worker) and Portuguese, which Chrome keeps under two names. Python standard library only.
"""
import argparse
import json
import os
import sys
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
EXT = os.path.join(REPO, "extension")
KINDS = (".js", ".json", ".html", ".css", ".png")


def files():
    """{path in the zip: bytes} of the folder; a file of another kind stops the run."""
    out = {}
    for d, _, names in os.walk(EXT):
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, EXT).replace(os.sep, "/")
            if not n.endswith(KINDS) or n.startswith("."):
                sys.exit("not a file of the extension: " + rel)
            with open(p, "rb") as f:
                out[rel] = f.read()
    return out


def for_chrome(out):
    m = json.loads(out["manifest.json"])
    m["permissions"] = ["contextMenus" if x == "menus" else x for x in m["permissions"]]
    m["background"] = {"service_worker": "background.js"}   # (it loads picture.js itself)
    del m["browser_specific_settings"]
    m["minimum_chrome_version"] = "116"
    out["manifest.json"] = (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode()
    pt = out.pop("_locales/pt/messages.json")
    out["_locales/pt_BR/messages.json"] = out["_locales/pt_PT/messages.json"] = pt
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="the folder for the zip")
    ap.add_argument("--for", dest="store", choices=("firefox", "chrome"), default="firefox")
    a = ap.parse_args()
    out = files()
    version = json.loads(out["manifest.json"])["version"]
    if a.store == "chrome":
        out = for_chrome(out)
    os.makedirs(a.out, exist_ok=True)
    to = os.path.join(a.out, f"willtoon-manga-translator-{version}-{a.store}.zip")
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n in sorted(out):
            i = zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(i, out[n])
    print(f"{to}: {len(out)} files, {os.path.getsize(to)} bytes")


if __name__ == "__main__":
    main()

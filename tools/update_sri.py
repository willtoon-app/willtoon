# SPDX-License-Identifier: AGPL-3.0-only
"""Write Subresource Integrity into web/index.html: integrity="sha384-…" crossorigin="anonymous" on every <script src>
and <link rel="stylesheet"> (outside comments), the hash of the file it names, so a browser refuses a script or style
sheet that differs from the one the page names. Run it after changing a file under web/ (the page will not load a file
whose hash differs).

    python tools/update_sri.py           write the hashes (only when they changed), say which file changed
    python tools/update_sri.py --check   change nothing; exit 1 when a hash is missing or differs

Python standard library only.
"""
import argparse
import base64
import hashlib
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(REPO, "web")
HTML = ["index.html"]
STATIC = "/static/"   # the app serves web/ at /static/ (transapp/server.py)
TAG = re.compile(r"<(script|link)\b([^>]*)>", re.I)
COMMENT = re.compile(r"<!--.*?-->", re.S)
ATTR = re.compile(r"""\s+([A-Za-z_:][-A-Za-z0-9_:.]*)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+))?""")


class SriError(Exception):
    pass


def sri(b):
    return "sha384-" + base64.b64encode(hashlib.sha384(b).digest()).decode("ascii")


def with_sri(name, text):
    comments = [m.span() for m in COMMENT.finditer(text)]

    def fix(m):
        if any(a <= m.start() < b for a, b in comments):
            return m.group(0)
        attrs = {a.group(1).lower(): (a.group(2) or "").strip("\"'") for a in ATTR.finditer(m.group(2))}
        ref = attrs.get("src") if m.group(1).lower() == "script" else (
            attrs.get("href") if "stylesheet" in attrs.get("rel", "").lower().split() else None)
        if not ref:
            return m.group(0)
        if re.match(r"^[a-z][a-z0-9+.-]*:|^//", ref, re.I):
            raise SriError(f"web/{name}: {ref} is not a file of the app")
        path = ref.split("#", 1)[0].split("?", 1)[0]
        rel = path[len(STATIC):] if path.startswith(STATIC) else os.path.normpath(os.path.join(os.path.dirname(name), path))
        full = os.path.normpath(os.path.join(WEB, rel))
        if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
            raise SriError(f"web/{name}: {ref} names no file under web/")
        with open(full, "rb") as f:
            h = sri(f.read())
        body = re.sub(r"""\s+integrity\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)""", "", m.group(2))
        body = re.sub(r"""\s+crossorigin(\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+))?""", "", body)
        end = ""
        if body.rstrip().endswith("/"):
            body, end = body.rstrip()[:-1].rstrip(), "/"
        return f'<{m.group(1)}{body} integrity="{h}" crossorigin="anonymous"{end}>'
    return TAG.sub(fix, text)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="change nothing; exit 1 when a hash is missing or differs")
    a = ap.parse_args()
    changed = []
    try:
        for name in HTML:
            p = os.path.join(WEB, name)
            with open(p, encoding="utf-8", newline="") as f:
                text = f.read()
            new = with_sri(name, text)
            if new != text:
                changed.append(f"web/{name}")
                if not a.check:
                    with open(p, "w", encoding="utf-8", newline="") as f:
                        f.write(new)
    except SriError as e:
        print(f"update_sri: {e}", file=sys.stderr)
        return 2
    for c in changed:
        print(("differs: " if a.check else "written: ") + c)
    if not changed:
        print("the integrity hashes are up to date")
    return 1 if a.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())

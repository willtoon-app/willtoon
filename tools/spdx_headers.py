# SPDX-License-Identifier: AGPL-3.0-only
"""Put the licence line `SPDX-License-Identifier: AGPL-3.0-only` (NOTICE, LICENSE) into every own source file that lacks it,
as a comment of the file's own syntax, near the top: after a shebang (`#!`), a Python encoding line, an HTML `<!doctype>`,
a CSS `@charset` or a batch file's `@echo off`, so none of those moves.

    python tools/spdx_headers.py             add the line where it is missing; name each file changed
    python tools/spdx_headers.py --dry-run   change nothing; name the files that would get it, with a count per type
    python tools/spdx_headers.py --check     change nothing; exit 1 and name every file that lacks it
    options: --root DIR (another folder; default: this repository), [path …] (only these files)

Files looked at: `git ls-files` of the root (tracked and untracked, never git-ignored ones such as node_modules, venvs,
models, data), or every file under it when it is not a git work tree; of those the types in STYLE. Never touched: JSON,
fonts, licence texts, test vectors (none of them is a type in STYLE), the copies and generated files in SKIP and any file
whose first lines say "do not edit" (change the original or the generator instead), whole files from other projects
(THIRD_PARTY_FILES; THIRD_PARTY.md "Code from other projects"), and a file whose head already has an SPDX line, whatever
its licence. Bytes are kept: the line ending of the file (LF or CRLF), a UTF-8 BOM, everything after the new line.
Python standard library only.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys
from collections import Counter

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ID = "AGPL-3.0-only"
TAG = "SPDX-License-Identifier:"
# extension -> (comment start, comment end)
STYLE = {".py": ("# ", ""), ".sh": ("# ", ""), ".toml": ("# ", ""), ".js": ("// ", ""), ".mjs": ("// ", ""),
         ".css": ("/* ", " */"), ".html": ("<!-- ", " -->"), ".sql": ("-- ", ""), ".bat": ("@rem ", "")}
# repo-relative paths (fnmatch patterns) never touched, with the reason the listing shows
SKIP = {
    "web/mcp/*": "copy of mcp/ (tools/sync_mcp.py copies the original)",
    "tests/vectors/*": "test vectors",
    "fonts/*": "fonts and their licence texts",
}
THIRD_PARTY_FILES = {}   # path -> "project, licence": whole files from other projects (none: THIRD_PARTY.md)
HEAD = 12                # lines looked at for an existing SPDX line and for "do not edit"
WALK_SKIP_DIRS = {".git", "node_modules", "__pycache__", "models", "data"}
SPDX_LINE = re.compile(rb"^[ \t]*(?:#|//|/\*|<!--|--|@?rem)[ \t]*SPDX-License-Identifier:[ \t]*(\S+)", re.I | re.M)
GENERATED = re.compile(rb"do not edit", re.I)
CODING = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")
DOCTYPE = re.compile(rb"[ \t\r\n]*<!doctype[^>]*>", re.I)


def list_files(root):
    """Repo-relative paths (with /) of the root's files: git's list, else a walk without the usual tool folders."""
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, check=True).stdout
        inside = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                                check=True).stdout.strip()
        if os.path.realpath(inside) == os.path.realpath(root):
            return sorted({p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p})
    except (OSError, subprocess.CalledProcessError):
        pass
    found = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in WALK_SKIP_DIRS and not x.startswith(".") and "venv" not in x
                   and not x.startswith("node-v")]
        for f in files:
            found.append(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/"))
    return sorted(found)


def skip_reason(rel):
    for pat, why in SKIP.items():
        if fnmatch.fnmatch(rel, pat):
            return why
    if rel in THIRD_PARTY_FILES:
        return "from another project: " + THIRD_PARTY_FILES[rel]
    return None


def head_of(data):
    """The first HEAD lines, without a UTF-8 BOM."""
    return b"\n".join(data.removeprefix(b"\xef\xbb\xbf").split(b"\n", HEAD)[:HEAD])


def existing_id(data):
    """The licence id of an SPDX comment line in the file's head, or None."""
    m = SPDX_LINE.search(head_of(data))
    return m.group(1).decode("ascii", "replace").rstrip("*/->") if m else None


def with_line(data, ext):
    """-> the file's bytes with the licence line inserted at its place (see the module text)."""
    start, end = STYLE[ext]
    nl = b"\r\n" if re.match(rb"[^\n]*\r\n", data) else b"\n"
    pos = bom = 3 if data.startswith(b"\xef\xbb\xbf") else 0

    def line_end(p):
        i = data.find(b"\n", p)
        return len(data) if i < 0 else i + 1

    if data[pos:pos + 2] == b"#!":                       # shebang: stays the first line
        pos = line_end(pos)
    if ext == ".py":                                     # PEP 263 encoding line (line 1 or 2) stays where it is
        first_two = line_end(line_end(0))
        p = 0
        while p < first_two:
            if CODING.match(data[p:line_end(p)]):
                pos = max(pos, line_end(p))
            p = line_end(p)
    if ext == ".html":
        m = DOCTYPE.match(data, pos)
        if m:                                            # after <!doctype …> (and its line break)
            pos = m.end()
            if data[pos:pos + 2] == b"\r\n":
                pos += 2
            elif data[pos:pos + 1] == b"\n":
                pos += 1
    if ext == ".css" and data[pos:pos + 8] == b"@charset":     # @charset must stay the very first bytes
        pos = line_end(pos)
    if ext == ".bat" and data[pos:line_end(pos)].strip().lower() == b"@echo off":
        pos = line_end(pos)
        start = "rem "                                   # echo is off from here: a plain rem prints nothing
    line = (start + TAG + " " + ID + end).encode("ascii") + nl
    if pos > bom and data[pos - 1:pos] != b"\n":         # the line before it has no line break (end of file, doctype)
        line = nl + line
    return data[:pos] + line + data[pos:]


def scan(root, only=None):
    """-> list of (rel, state, detail): state "add" (lacks the line), "has", "other" (another licence's SPDX line),
    "skip" (detail = why)."""
    rels = list_files(root)
    if only:
        want = {os.path.relpath(os.path.abspath(p), root).replace(os.sep, "/") for p in only}
        rels = [r for r in rels if r in want]
    out = []
    for rel in rels:
        ext = os.path.splitext(rel)[1].lower()
        if ext not in STYLE:
            continue
        path = os.path.join(root, rel)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        why = skip_reason(rel)
        if why:
            out.append((rel, "skip", why))
            continue
        with open(path, "rb") as f:
            data = f.read()
        have = existing_id(data)
        if have:
            out.append((rel, "has" if have == ID else "other", have))
        elif GENERATED.search(head_of(data)):
            out.append((rel, "skip", 'generated ("do not edit" in its head)'))
        else:
            out.append((rel, "add", ext))
    return out


def counts(rows, state):
    c = Counter(os.path.splitext(r)[1].lower() for r, s, _ in rows if s == state)
    return ", ".join(f"{k} {v}" for k, v in sorted(c.items())) or "none"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="change nothing; exit 1 if a file lacks the line")
    g.add_argument("--dry-run", action="store_true", help="change nothing; list what would change")
    ap.add_argument("--root", default=REPO, help="folder to work on (default: this repository)")
    ap.add_argument("paths", nargs="*", help="only these files")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    rows = scan(root, a.paths)
    todo = [r for r, s, _ in rows if s == "add"]
    for r, s, d in rows:
        if s == "skip" and not a.check:
            print(f"skipped: {r} ({d})")
        elif s == "other":
            print(f"keeps its own licence line: {r} ({d})")
    if a.check:
        for r in todo:
            print(f"lacks the licence line: {r}")
        print(f"{len(todo)} file(s) lack the line ({counts(rows, 'add')}); {sum(s == 'has' for _, s, _ in rows)} have it")
        return 1 if todo else 0
    if a.dry_run:
        for r in todo:
            print(f"would add: {r}")
        print(f"would add the line to {len(todo)} file(s): {counts(rows, 'add')}")
        print(f"already have it: {sum(s == 'has' for _, s, _ in rows)} ({counts(rows, 'has')}); "
              f"skipped: {sum(s == 'skip' for _, s, _ in rows)} ({counts(rows, 'skip')}); "
              f"another licence: {sum(s == 'other' for _, s, _ in rows)}")
        return 0
    for r in todo:
        path = os.path.join(root, r)
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:                       # same file, same mode: only the bytes change
            f.write(with_line(data, os.path.splitext(r)[1].lower()))
        print(f"added: {r}")
    print(f"added the line to {len(todo)} file(s): {counts(rows, 'add')}")
    if any(r.startswith("mcp/") for r in todo):
        print("next: python tools/sync_mcp.py   (web/mcp/ holds copies of mcp/)")
    if any(r.startswith("web/") for r in todo):
        print("next: python tools/update_sri.py   (the integrity hashes of the changed web/ files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-only
"""tools/spdx_headers.py on a made-up folder: the licence line in each syntax at its place (after a shebang, a Python
encoding line, <!doctype>, @charset, @echo off), LF / CRLF / BOM kept, --check and --dry-run change nothing, a second run
changes nothing, and every file it must not touch (JSON, copies, generated, legal texts, another licence's line, test
vectors, fonts, node_modules) stays byte-identical. Then a dry run on the real repository (writes nothing).
Scratch: $TRANSAPP_TEST_TMP/spdx, else <repo>/data/test_tmp/spdx. Usage: <python> tests/test_spdx.py"""
import ast
import contextlib
import hashlib
import io
import os
import shutil
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))
from tests.fake_llm import Check  # noqa: E402
import spdx_headers as sp  # noqa: E402

check = Check()
L = "SPDX-License-Identifier: AGPL-3.0-only"
BASE = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "spdx")
os.makedirs(BASE, exist_ok=True)
root = tempfile.mkdtemp(prefix="spdx_", dir=BASE)

# made-up files: path -> (bytes before, bytes expected after a run)
CASES = {
    "app/plain.py": (b'"""A made-up module."""\nX = 1\n', b'# ' + L.encode() + b'\n"""A made-up module."""\nX = 1\n'),
    "app/run.py": (b"#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\nprint('hi')\n",
                   b"#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\n# " + L.encode() + b"\nprint('hi')\n"),
    "app/enc2.py": (b"# a made-up comment\n# vim: set fileencoding=latin-1 :\nY = 2\n",
                    b"# a made-up comment\n# vim: set fileencoding=latin-1 :\n# " + L.encode() + b"\nY = 2\n"),
    "app/empty.py": (b"", b"# " + L.encode() + b"\n"),
    "web/page.js": (b'"use strict";\nconst a = 1;\n', b"// " + L.encode() + b'\n"use strict";\nconst a = 1;\n'),
    "bin/tool.mjs": (b"#!/usr/bin/env node\nimport fs from 'node:fs';\n",
                     b"#!/usr/bin/env node\n// " + L.encode() + b"\nimport fs from 'node:fs';\n"),
    "web/a.css": (b":root { --x: 1px; }\n", b"/* " + L.encode() + b" */\n:root { --x: 1px; }\n"),
    "web/b.css": (b'@charset "utf-8";\nbody { margin: 0; }\n',
                  b'@charset "utf-8";\n/* ' + L.encode() + b' */\nbody { margin: 0; }\n'),
    "web/index.html": (b"<!doctype html>\n<html lang=\"en\"><body>Hi</body></html>\n",
                       b"<!doctype html>\n<!-- " + L.encode() + b" -->\n<html lang=\"en\"><body>Hi</body></html>\n"),
    "web/one.html": (b"<!DOCTYPE html><html><body>x</body></html>",
                     b"<!DOCTYPE html>\n<!-- " + L.encode() + b" -->\n<html><body>x</body></html>"),
    "web/frag.html": (b"<p>made-up fragment</p>\n", b"<!-- " + L.encode() + b" -->\n<p>made-up fragment</p>\n"),
    "run.sh": (b"#!/bin/bash\nset -e\necho hi\n", b"#!/bin/bash\n# " + L.encode() + b"\nset -e\necho hi\n"),
    "only_shebang.sh": (b"#!/bin/sh", b"#!/bin/sh\n# " + L.encode() + b"\n"),
    "go.bat": (b"@echo off\r\nrem made-up\r\necho hi\r\n", b"@echo off\r\nrem " + L.encode() + b"\r\nrem made-up\r\necho hi\r\n"),
    "plain.bat": (b"echo hi\n", b"@rem " + L.encode() + b"\necho hi\n"),
    "conf.toml": (b"[server]\nport = 1\n", b"# " + L.encode() + b"\n[server]\nport = 1\n"),
    "db/schema.sql": (b"create table t (a int);\n", b"-- " + L.encode() + b"\ncreate table t (a int);\n"),
    "bom.js": (b"\xef\xbb\xbfconst b = 2;\r\n", b"\xef\xbb\xbf// " + L.encode() + b"\r\nconst b = 2;\r\n"),
}
# files that must stay byte-identical
SAME = {
    "data.json": b'{"made": "up"}\n',
    "web/mcp/tools.mjs": b"// a copy of mcp/tools.mjs\nexport const x = 1;\n",
    "gen/info_data.js": b"// Written by a made-up tool (do not edit by hand)\nexport default {};\n",
    "vendor/other.js": b"// SPDX-License-Identifier: MIT\n// a made-up file from another project\n",
    "has.py": b"#!/usr/bin/env python3\n# " + L.encode() + b"\nZ = 3\n",
    "tests/vectors/v.json": b"[]\n",
    "fonts/licences/OFL-Made.txt": b"made-up licence text\n",
    "node_modules/pkg/index.js": b"module.exports = 1;\n",
    "notes.txt": b"made-up notes\n",
}


def write_all():
    for rel, data in list((r, v[0]) for r, v in CASES.items()) + list(SAME.items()):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)


def snapshot():
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = sp.main(["--root", root, *args])
    return code, buf.getvalue()


def read(rel):
    with open(os.path.join(root, rel), "rb") as f:
        return f.read()


try:
    write_all()
    before = snapshot()
    os.chmod(os.path.join(root, "run.sh"), 0o755)

    # ---- --check and --dry-run: report, change nothing
    code, out = run("--check")
    check(code == 1 and all(f"lacks the licence line: {r}" in out for r in CASES), "--check: exit 1, every file that lacks it named")
    check(not any(f"lacks the licence line: {r}" in out for r in SAME), "--check: no skipped / tagged file named")
    code, out = run("--dry-run")
    check(code == 0 and snapshot() == before, "--dry-run: exit 0, every file byte-identical")
    check(f"would add the line to {len(CASES)} file(s)" in out and ".py 4" in out and ".html 3" in out and ".bat 2" in out,
          "--dry-run: the count per type")
    check("keeps its own licence line: vendor/other.js (MIT)" in out, "another project's SPDX line is reported, not replaced")

    # ---- a run: each syntax at its place
    code, out = run()
    check(code == 0, "the run exits 0")
    for rel, (_, want) in CASES.items():
        check(read(rel) == want, f"{rel}: the line in its syntax at its place" + ("" if read(rel) == want else
                                                                                   f" (got {read(rel)[:100]!r})"))
    check(read("app/run.py").startswith(b"#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\n"), "shebang and encoding line kept first")
    check(read("bin/tool.mjs").startswith(b"#!/usr/bin/env node\n") and read("run.sh").startswith(b"#!/bin/bash\n"),
          "shebangs kept as the first line")
    check(os.stat(os.path.join(root, "run.sh")).st_mode & 0o777 == 0o755, "the file mode is kept")
    tree = ast.parse(read("app/plain.py"))
    check(ast.get_docstring(tree) == "A made-up module.", "a Python docstring stays the module docstring")
    def compiles(rel):
        try:
            compile(read(rel), rel, "exec")
            return True
        except SyntaxError:
            return False
    check(all(compiles(r) for r in ("app/plain.py", "app/run.py", "app/enc2.py", "app/empty.py")),
          "the Python files still compile")
    check(b"\r\n" in read("go.bat") and b"\n" not in read("go.bat").replace(b"\r\n", b""), "CRLF file: CRLF only")
    check(read("bom.js").startswith(b"\xef\xbb\xbf//"), "a UTF-8 BOM stays the first bytes")
    after = snapshot()
    check(all(after[r] == before[r] for r in SAME), "skipped and tagged files byte-identical: "
          + ", ".join(r for r in SAME if after[r] != before[r]))
    check("added: web/mcp/tools.mjs" not in out and "skipped: web/mcp/tools.mjs" in out, "a copy under web/mcp/ is skipped")
    check('skipped: gen/info_data.js (generated ("do not edit" in its head))' in out, "a generated file is skipped")

    # ---- idempotence
    code, out = run()
    check(code == 0 and snapshot() == after and "added the line to 0 file(s)" in out, "a second run changes nothing")
    code, out = run("--check")
    check(code == 0 and "0 file(s) lack the line" in out, "--check after the run: exit 0")

    # ---- only the named files
    write_all()
    code, out = run(os.path.join(root, "conf.toml"))
    check(read("conf.toml") == CASES["conf.toml"][1] and read("db/schema.sql") == CASES["db/schema.sql"][0],
          "a path argument: only that file changes")

    # ---- the real repository: a dry run writes nothing and finds the own sources
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = sp.main(["--dry-run"])
    out = buf.getvalue()
    check(code == 0 and ("would add the line to" in out) and "would add: web/mcp/" not in out
          and "would add: tests/vectors/" not in out, "dry run on the repository: exit 0, no copy or vector listed")
finally:
    if os.path.dirname(root) == BASE:
        shutil.rmtree(root, ignore_errors=True)
check.done()

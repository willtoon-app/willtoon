# SPDX-License-Identifier: AGPL-3.0-only
"""Copy the agent tool set (mcp/tools.mjs, mcp/tools.json, the lettering tools it imports: mcp/letter_tools.mjs with
its review picture core mcp/review_core.mjs, and their data mcp/lettering.json) and the two cores it shares with the page
(mcp/draw_core.mjs: drawing; mcp/find_core.mjs: find, replace and the names list) into web/mcp/, where the page can
load them.

The app serves web/ as it is (no build step), so the page's drawing and find tools import web/mcp/*.mjs. The copies must
stay the same bytes as the originals in mcp/.

    python tools/sync_mcp.py           copy (only what differs), say what was copied
    python tools/sync_mcp.py --check   change nothing; exit 1 and name the files that differ or are missing

Python standard library only.
"""
import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FILES = ["tools.mjs", "tools.json", "draw_core.mjs", "find_core.mjs",
         # 🤖 the agent's own translating and lettering: imported by tools.mjs
         "letter_tools.mjs", "review_core.mjs", "lettering.json"]


def differs(name: str) -> bool:
    src, dst = REPO / "mcp" / name, REPO / "web" / "mcp" / name
    return not dst.is_file() or src.read_bytes() != dst.read_bytes()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="change nothing; exit 1 if a copy differs")
    a = ap.parse_args()
    bad = [n for n in FILES if differs(n)]
    if a.check:
        for n in bad:
            print(f"differs: web/mcp/{n} (run: python tools/sync_mcp.py)")
        if not bad:
            print("web/mcp is the same as mcp/")
        return 1 if bad else 0
    (REPO / "web" / "mcp").mkdir(exist_ok=True)
    for n in bad:
        shutil.copyfile(REPO / "mcp" / n, REPO / "web" / "mcp" / n)
        print(f"copied: mcp/{n} -> web/mcp/{n}")
    if not bad:
        print("web/mcp is the same as mcp/: nothing to copy")
    return 0


if __name__ == "__main__":
    sys.exit(main())

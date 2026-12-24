# SPDX-License-Identifier: AGPL-3.0-only
"""The docs and the MCP schemas against langs.py: every language the engine has is named where the docs or a tool lists
languages, and no list offers a source the app cannot read. No model, no server.
Usage: <python> tests/test_docs_languages.py"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check  # noqa: E402
from transapp import langs, store  # noqa: E402

check = Check()
CODE = re.compile(r"\b(?:en|ja|ko|es|pt|de|ru|zh-hans|zh-hant)\b")


def read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


# ---- the docs name the nine targets and the three sources
for rel in ("docs/CONTRACT.md", "docs/MCP.md"):
    s = read(rel)
    missing = [c for c in langs.LANGS if not re.search(r"\b%s\b" % re.escape(c), s)]
    check(not missing, f"{rel} names every target language (missing: {missing})")
    # every language reads pages now (the six newer ones have a §9.2 of their own), so nothing may still call them unreadable
    check("three source languages" not in s and "only these three are read" not in s,
          f"{rel}: no sentence still says only three languages are read")

# ---- the contract's language table matches the profiles exactly
s = read("docs/CONTRACT.md")
table = s[s.index("## 9. Languages"):s.index("### 9.1")]
for c in langs.LANGS:
    t = langs.TARGETS[c]
    row = next((ln for ln in table.splitlines() if ln.startswith("| `%s`" % c)), "")
    check(bool(row), f"CONTRACT: a table row for {c}")
    if row:
        cells = [x.strip() for x in row.strip("|").split("|")]
        check(str(t.size_factor) in cells[5] and str(t.small_factor) in cells[5],
              f"CONTRACT: {c}'s size factors are the profile's ({t.size_factor} / {t.small_factor})")
        check(cells[4] == ("on" if t.caps else "off"), f"CONTRACT: {c}'s caps column is the profile's ({t.caps})")
        check(cells[6] == t.script, f"CONTRACT: {c}'s script column is the profile's ({t.script})")
        check(cells[7] == t.wrap, f"CONTRACT: {c}'s wrap column is the profile's ({t.wrap})")
        # the two direction columns are different facts and both must be the code's
        check(cells[8] == t.direction, f"CONTRACT: {c}'s profile direction column is TARGETS.direction ({t.direction})")
        check(cells[3] == ", ".join(t.directions), f"CONTRACT: {c}'s directions column is the profile's list ({t.directions})")
        want_def = store.default_direction(c)
        check(cells[9].startswith(want_def), f"CONTRACT: {c}'s settings default column starts with {want_def} ({cells[9]!r})")
        if want_def == "auto":
            per_balloon = t.direction == "vertical"
            check(("per balloon" in cells[9]) == per_balloon,
                  f"CONTRACT: {c}'s auto {'decides per balloon' if per_balloon else 'letters lines'} (profile direction {t.direction})")
        check((c in langs.SRC_LANGS) == (cells[2] == "yes"), f"CONTRACT: {c}'s 'reads pages' column is right")

# ---- the contract's section numbers: unchanged from the base, with the new Languages section last as §9
# The ~60 references outside this file (deploy/worker/src/*.js, deploy/pipeline.py, docs/CRYPTO_FORMAT.md, the tests, …)
# name sections by number, so a number that moves silently points them at the wrong text. The rule: every "## N." heading
# of HEAD 59f2669 keeps its number and title, and the only new one is §9. No `git` here: the base file is read from the
# patch the test carries, so the check runs in a plain checkout too.
BASE = {
    1: "Words", 2: "Data root", 3: "Precedence of lettering choices",
    4: "Worker (`python -m transapp.worker <cmd> <project dir> [page …]`)",
    5: "HTTP API (JSON; errors = `{\"error\": \"…\"}` with 4xx)", 6: "settings.json", 7: "Translator requests (`translate.py`)",
    8: "Without the server (`transapp/headless.py`)",
}
heads = [(len(m.group(1)), m.group(2), m.group(3).strip())
         for m in re.finditer(r"^(#{2,3}) (\d+(?:\.\d+)?)\.?\s+(.*)$", s, re.M)]
heads = [(lv, n, title) for lv, n, title in heads]
tops = [(n, title) for lv, n, title in heads if lv == 2]
check([n for n, _ in tops] == [str(i) for i in range(1, len(tops) + 1)],
      f"CONTRACT: the ## sections are 1..N in order ({[n for n, _ in tops]})")
for n, title in tops:
    if int(n) in BASE:
        check(title == BASE[int(n)], f"CONTRACT: ## {n} keeps HEAD's heading ({title!r})")
check([int(n) for n, _ in tops if int(n) not in BASE] == [9], "CONTRACT: the only new section is §9 (Languages)")
check(tops[-1][0] == "9", "CONTRACT: §9 comes last, after 'Without the server'")
check(len({title for _, title in tops}) == len(tops), "CONTRACT: no ## section title is repeated")
for lv, n, title in heads:
    if lv == 3:
        top = n.split(".")[0]
        check(top in [t for t, _ in tops], f"CONTRACT: ### {n} belongs to an existing ## section")
lines = s.splitlines()
for i, ln in enumerate(lines):
    m = re.match(r"^### (\d+)\.(\d+)", ln)
    if not m:
        continue
    parent = m.group(1)
    before = next((re.match(r"^## (\d+)\.", l) for l in reversed(lines[:i]) if re.match(r"^## \d+\.", l)), None)
    after = next((re.match(r"^## (\d+)\.", l) for l in lines[i + 1:] if re.match(r"^## \d+\.", l)), None)
    check(before and before.group(1) == parent, f"CONTRACT: ### {m.group(1)}.{m.group(2)} sits under ## {parent}, "
                                               f"not under ## {before.group(1) if before else '?'}")
    check(not after or int(after.group(1)) > int(parent), f"CONTRACT: ### {m.group(1)}.{m.group(2)} comes before the next ## section")

# ---- P2-4: the old fault rows name the targets the code really covers, not "Japanese" or "Japanese / Korean"
words_row = next(ln for ln in s.splitlines() if ln.startswith("| `stack` |"))
check("Japanese)" not in words_row and "wrap" in words_row,
      "CONTRACT: the stack row says 'a target that wraps by words', not 'other than Japanese' (zh-hans / zh-hant wrap by column too)")
cjk = [c for c in langs.LANGS if langs.TARGETS[c].wrap == "cjk"]
check("every target but ja, zh-hans, zh-hant" in words_row and cjk == ["ja", "zh-hans", "zh-hant"],
      f"CONTRACT: the stack row's list of column-wrapping targets is the profiles' ({cjk})")
mixed_row = next(ln for ln in s.splitlines() if ln.startswith("| `mixed_dir` |"))
vertical = [c for c in langs.LANGS if langs.TARGETS[c].direction == "vertical"]
check(mixed_row.startswith("| `mixed_dir` | a target lettered vertically by default (ja, zh-hant)")
      and vertical == ["ja", "zh-hant"],
      f"CONTRACT: the mixed_dir row names the targets lettered vertically by default ({vertical})")
stray_ln = next(ln for ln in s.splitlines() if "drop_stray_latin" in ln and "slipped" in ln)
check("Korean / Japanese / Chinese" in stray_ln, "CONTRACT: drop_stray_latin's row names the Chinese targets checks.py covers")

# ---- P2b-3: the texts that describe the fallbacks and the cloud's font list say what the code now does
from transapp.worker import fonts as _fonts  # noqa: E402
readme = read("docs/MODELS.md")   # (the README's part on models and fonts, on its own page)
inst = read("tools/install.py")
check("Japanese falls back to Noto" in readme and "Spanish, Portuguese and German to Lato" in readme,
      "docs/MODELS.md names the machine's wide-coverage faces (Noto Sans CJK for ja, Lato for en / es / pt / de)")
# the shipped Japanese face draws the whole of JIS X 0208, not "the common kanji"
check("6,879 characters of JIS X 0208" in readme.replace("\n", " ") and "the common kanji" not in readme,
      "docs/MODELS.md says the shipped Japanese face draws all 6,879 JIS X 0208 characters (no 'common kanji')")
check("6,879 characters of JIS X 0208" in inst.replace("\n", " ") and "not the whole of JIS" not in inst,
      "install.py's comment says the shipped Japanese face draws all 6,879 JIS X 0208 characters")
check('"Japanese": "NotoSansCJK-Bold.ttc"' in inst or "'Japanese': 'NotoSansCJK-Bold.ttc'" in inst,
      "tools/install.py still checks for the machine faces FALLBACK names")
check("SHIPPED" in inst and "ja_antique" in inst,
      "tools/install.py says the shipped face is the step after the machine font")
con = read("docs/CONTRACT.md")

# the shipped Latin comic face lacks Ā Ğ ğ İ, and a line with one is lettered whole in the shipped Balsamiq Sans
_r, _i, _c = readme.replace("\n", " "), inst.replace("\n", " "), con.replace("\n", " ")
check("Comic Neue) lacks" in _r and "Balsamiq Sans" in _r,
      "docs/MODELS.md says the shipped Latin comic face (Comic Neue) lacks Ā Ğ ğ İ and Balsamiq Sans letters such a line")
check("Comic Neue) lacks" in _i and "LATIN_EXTRA" in _i and "Balsamiq Sans" in _i,
      "install.py's comment says the same, and names LATIN_EXTRA")
check("Comic Neue) lacks" in _c and "LATIN_EXTRA" in _c and "Balsamiq Sans" in _c,
      "CONTRACT §9.2 says the same, and names LATIN_EXTRA")

check("describe(shipped_only=True)" in con,
      "CONTRACT says the hosted service's info.json is built with describe(shipped_only=True)")
check("ja_gothic" in con and "en_sans" in con,
      "CONTRACT §9.2 names the machine faces FALLBACK uses (ja_gothic / en_sans)")
mjs = read("mcp/tools.mjs")
check("`caps` = the target's DEFAULT" in mjs and "a user may still set it either way" in mjs,
      "tools.mjs says caps is the default, not whether the target accepts it")
check("`honorifics` = whether the target offers the option at all" in mjs,
      "tools.mjs says honorifics is the offered flag")
# and the facts those texts describe are true
check(_fonts.FALLBACK["ja"] == "ja_gothic" and _fonts.FALLBACK["en"] == "en_sans",
      "the machine faces docs/MODELS.md and install.py name are still FALLBACK's")

# ---- every "CONTRACT §n" in the tree names a section that EXISTS, and only §9 is new
# (the same numbers mean the same heading as in HEAD, because the section numbers were not moved)
topnums = {n for n, _ in tops}
for dirpath, dirnames, filenames in os.walk(REPO):
    dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__", "models", "fonts", "tmp", "data")]
    for fn in filenames:
        if not fn.endswith((".py", ".js", ".mjs", ".md", ".json", ".toml")):
            continue
        rel = os.path.relpath(os.path.join(dirpath, fn), REPO)
        try:
            with open(os.path.join(dirpath, fn), encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        for m in re.finditer(r"CONTRACT §(\d+)(?:\.(\d+))?", text):
            top, sub = m.group(1), m.group(2)
            check(top in topnums, f"{rel}: CONTRACT §{top}{'.' + sub if sub else ''} names an existing section")
            if sub:
                heading = "### %s.%s" % (top, sub)
                check(heading in text or any(ln.startswith("#") and ln.split()[1].startswith("%s.%s" % (top, sub))
                                             for ln in s.splitlines()) or heading in s,
                      f"{rel}: CONTRACT §{top}.{sub} names an existing subsection")

# ---- mcp/tools.json: the enums and the web copy
tools = json.loads(read("mcp/tools.json"))
web_tools = json.loads(read("web/mcp/tools.json"))
check(tools == web_tools, "web/mcp/tools.json is mcp/tools.json (tools/sync_mcp.py)")
schema = json.dumps(tools, ensure_ascii=False)
check("zh-hans" in schema and "zh-hant" in schema, "mcp/tools.json names the Chinese targets somewhere")
# Every JSON schema enum that lists "en" and "ja" together must name every language it is about, in the one order: the
# READ languages (SRC_LANGS) for a source field, the WRITTEN ones (LANGS) for a target field — both the fifteen now. An
# enum of three is as wrong as one that leaves a language out.
def is_source_field(path):
    return path.endswith("/src") or "sources" in path

def walk(o, path=""):
    if isinstance(o, dict):
        if isinstance(o.get("enum"), list) and "en" in o["enum"] and "ja" in o["enum"]:
            want = list(langs.SRC_LANGS) if is_source_field(path) else list(langs.LANGS)
            got = [v for v in o["enum"] if v in langs.LANGS]
            label = "the fifteen sources" if is_source_field(path) else "the fifteen targets"
            check(got == want, f"mcp/tools.json {path}: a language enum names {label} (got {got})")
        for k, v in o.items():
            walk(v, path + "/" + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            walk(v, path + "/%d" % i)
walk(tools)

# the README (English only: no README.<lang>.md): it names no config key the code does not have (the per-project choice
# of the text finder is the new-project form's option, `[finder] on` is the machine's switch) and no longer carries the
# old-library line (the migration doc and its tool stay in this tree; the open-source export leaves both out)
import glob  # noqa: E402
others = sorted(os.path.basename(p) for p in glob.glob(os.path.join(REPO, "README.*.md")))
check(others == [], f"one README, in English (no README.<lang>.md: {others})")
READMES = ["README.md", "docs/INSTALL.md", "docs/GUIDE.md", "docs/TEXT_FINDER.md", "docs/MODELS.md"]
for name in READMES:
    t = read(name)
    check("MIGRATING_OLD_LIBRARY" not in t and "Projects made before" not in t, f"{name}: no old-library line")
    check("project_option" not in t, f"{name}: no `[finder] project_option` (the code has no such key)")
check(os.path.isfile(os.path.join(REPO, "docs", "MIGRATING_OLD_LIBRARY.md")) == os.path.isfile(os.path.join(REPO, "tools", "migrate_projects.py")),
      "the migration doc and the tool it names: both or neither (the open-source export leaves both out)")
check("[finder]" in read("config.example.toml") and "<project dir>" in read("config.example.toml") and "<chapter dir>" not in read("config.example.toml"),
      "config.example.toml: the worker line says <project dir>")

check.done()

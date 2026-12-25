# SPDX-License-Identifier: AGPL-3.0-only
"""The server's own sentences in the page's languages: every fixed sentence the app's server or one of its page workers can
show a person (a project's note and error, a refusal) has its line in web/i18n.js (SRV_EXACT / SRV_PATTERNS), worded in
all fifteen languages; a sentence changed in the server without its line in the page is red here. The sentences are read
from the Python sources (ast: raise X("…"), note= / error= / stage= …, text constants, f-strings), nothing is started.
The lettering fonts too: each font of a language's menu has its note (font.<key>) in all fifteen.

A NEW SENTENCE IS RED? It stays English in fourteen languages. Give it a line: a srv.* key in web/i18n.js (en, ja, ko) and
in every pack of web/i18n/, and its place in SRV_EXACT or SRV_PATTERNS. Only a sentence no person can meet (a field
check for scripts and AI agents, a fault for the log) goes into NOT_SHOWN below instead.
Needs node. Usage: <python> tests/test_server_words.py"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
CORE = os.path.join(REPO, "transapp")
GAP = "\x01"   # a value inside a sentence
n_ok, fails = 0, []


def check(ok, msg):
    global n_ok
    n_ok += bool(ok)
    print(("ok: " if ok else "FAIL: ") + msg)
    if not ok:
        fails.append(msg)


# ---- not shown as they come: files whose refusals the page words by itself (the Export box, a project file, the settings)
# or that only an AI agent's lettering, the command line or the start of the server meets
FILES = {"script.py", "psdout.py", "pdfout.py", "projfile.py", "config.py", "headless.py", "comicinfo.py", "store.py",
         "line_looks.py", "worker/letter_spec.py", "worker/svg_safe.py"}
# ... and refusals the page words by their code (history, drawings, marks, page actions) or that never leave the server
KINDS = {"HistoryError", "PageRefused", "MarkError", "LangAsked", "DrawError", "LetterRefused", "BadZipFile", "PictureFault",
         "TypeError", "OSError", "ApiError", "TooMuch"}
# ... and the check of a request's field, named first ("rtl: true or false"): the page sends only what it takes
FIELD = re.compile(r"^(?:line \x01|[a-z][\w.]*): |^send |^give pages |^unknown |^bad \w+ id$|^spec\.|^lettering\.")
PERSON = re.compile(r"^(?:line \x01: the |names: |name: |units: a list of 1 to|pages: a list of at most)")   # ... but these a person can meet
NOT_SHOWN = {
    # projects made or asked by a script
    "no project \x01", "a project \x01 exists already", "a project id is letters, digits, \"_\", \"-\" and \".\", at most 200 bytes",
    "too many projects share a title in this second: try another title", "another project is being worked on in this process",
    "\x01 is lettered \x01 only", "font \x01 is not a \x01 font (one of \x01)", "OCR engine \x01 does not read \x01 (one of \x01)",
    "the vlm reader needs a translator model that takes pictures (llm.vision = true)", "llm.mode must be \"managed\" or \"external\"",
    # ➕ a box added by a script (the page's own box lies on a page that was read, and its card counts the characters)
    "this page has not been read yet: a box cannot be added to it", "\x01: the text is longer than \x01 characters",
    # a field of a script's request, named by the sentence itself
    "\x01: true or false", "a page's who: app, agent or me",
    # a script sent back in: the Export box has its own sentences (web/exports.js ex.err.*)
    "this script has no check column: export the script again and make the changes in that copy",
    "the lines were written, but lettering them failed: \x01 the pages are saved; ▶ Continue letters them",
    # an installation that is not whole, and faults: the sentence is for a report
    "the page worker's interpreter is missing (\x01: paths.worker_python)", "no lettering font is installed (see fonts/ and worker/fonts.py)",
    "OCR engine \x01 is not installed: missing \x01", "\x01: the model has \x01 classes, the dictionary gives \x01 (blank + \x01 + space)",
    "the layout model's masks do not match its finds (\x01 for \x01)", "no project folder: \x01", "the box's letters do not lie on the page",
    "the page size is not a positive number", "a piece's box is not four numbers", "a piece's box is not four finite numbers",
    "\x01: not a page picture", "the pictures have fewer rows than their headers say", "a look this version cannot draw",
    "server.host is empty: write 127.0.0.1 (this computer only) or 0.0.0.0 (every interface)",
}


def words(n, env):
    """The text of an expression, a value in it as GAP; None = no text of its own."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else GAP for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = words(n.left, env), words(n.right, env)
        return None if a is None and b is None else (GAP if a is None else a) + (GAP if b is None else b)
    if isinstance(n, ast.Name):
        return env.get(n.id)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format":   # "… {n} …".format(n=…)
        w, fixed = words(n.func.value, env), {k.arg: k.value.value for k in n.keywords if isinstance(k.value, ast.Constant)}
        return w and re.sub(r"\{(\w*)[^}]*\}", lambda m: str(fixed.get(m.group(1), GAP)), w)
    return None


def sentences():
    """-> [(file:line, how it is said, the exception's name or "", the sentence)]: `how` = raise, note, error or stage."""
    got = []
    for root, _dirs, files in sorted(os.walk(CORE)):
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(root, f), CORE).replace(os.sep, "/")
            with open(os.path.join(root, f), encoding="utf-8") as fp:
                tree = ast.parse(fp.read())
            env = {}
            for n in tree.body:
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                    w = words(n.value, env)
                    if w:
                        env[n.targets[0].id] = w
            for n in ast.walk(tree):
                if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call):
                    name = getattr(n.exc.func, "id", getattr(n.exc.func, "attr", ""))
                    got += [(rel, n.lineno, "raise", name, w) for w in (words(a, env) for a in n.exc.args) if w and " " in w and re.search(r"[a-z]{3}", w)]
                elif isinstance(n, ast.Return) and rel == "jobs.py":   # (_plain_error's own two)
                    w = words(n.value, env) if n.value is not None else None
                    if w and w in ("a page was too large for the graphics card's memory", "the project failed"):
                        got.append((rel, n.lineno, "error", "", w))
                elif isinstance(n, ast.Call):
                    said = {k.arg: k.value for k in n.keywords}
                    for k in ("note", "error", "stage"):
                        v = said.get(k)
                        for one in ([v.body, v.orelse] if isinstance(v, ast.IfExp) else [v] if v is not None else []):
                            w = words(one, env)
                            if k == "stage" and w == "loading" and "what" in said:   # (jobs.py _worker_event: "loading " + what)
                                w = "loading " + (words(said["what"], env) or GAP)
                            if w and re.search(r"[a-z]{3}", w):
                                got.append((rel, n.lineno, k, "", w))
    return got


ASK = r"""
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const [web, asked] = process.argv.slice(1), list = JSON.parse(fs.readFileSync(0, "utf8")), noop = () => {};
const packs = fs.readdirSync(path.join(web, "i18n")).filter((f) => f.endsWith(".js")).map((f) => f.slice(0, -3)).sort();
const out = {};
for (const lang of ["en", "ja", "ko", ...packs]) {
  const box = { document: { addEventListener: noop, documentElement: { lang, style: {} }, getElementById: () => null, querySelector: () => null,
      querySelectorAll: (s) => (s === "script[data-lang-pack]" ? packs.map((c) => ({ getAttribute: (n) => (n === "data-lang-pack" ? c : null) })) : []),
      head: { appendChild: noop }, createElement: () => ({}) },
    navigator: { languages: [lang], language: lang }, localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
    location: { href: "http://localhost/", search: "" }, history: { replaceState: noop, state: null }, URL, URLSearchParams, console, setTimeout: noop, clearTimeout: noop };
  box.window = box;
  const c = vm.createContext(box);
  vm.runInContext(fs.readFileSync(path.join(web, "i18n.js"), "utf8"), c, { filename: "i18n.js" });
  if (packs.includes(lang)) vm.runInContext(fs.readFileSync(path.join(web, "i18n", lang + ".js"), "utf8"), c, { filename: lang + ".js" });
  c.asked = list; c.lang = lang;
  out[lang] = JSON.parse(vm.runInContext("UI_LANG = lang; JSON.stringify(asked.map((s) => (s.startsWith('font.') ? t(s) : srvText(s))))", c));
}
console.log(JSON.stringify(out));
"""


def said(list_):
    """{language: [the sentences as the page shows them]}"""
    r = subprocess.run([shutil.which("node") or "node", "-e", ASK, os.path.join(REPO, "web")], input=json.dumps(list_),
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise SystemExit("node: " + r.stderr[-800:])
    return json.loads(r.stdout)


all_ = sentences()
check(len(all_) > 300 and {"note", "error", "stage", "raise"} <= {h for _f, _n, h, _e, _w in all_},
      f"the server's sentences are read from its sources ({len(all_)})")


def shown(rel, how, name, w):
    if w in NOT_SHOWN:
        return False
    if how != "raise":
        return True   # a project's note, its error, a worker's stage: always on the page
    if rel in FILES or name in KINDS:
        return False
    return bool(PERSON.search(w)) or not FIELD.search(w)


mine = {}
LEAD = re.compile(r"^(?:page \x01: |lettering again: |waiting: |could not read the files: )")   # worded by itself, and so is what follows
for rel_, line, how_, name_, w_ in all_:
    if shown(rel_, how_, name_, w_):
        for one_ in (w_, LEAD.sub("", w_)):
            if re.search(r"[a-z]{3}", one_):
                mine.setdefault(one_, f"transapp/{rel_}:{line}")
# a value: a number, a file's name, a stage of the work, a reason (one of them must meet the page's line)
FILL = ("7", "a.zip", "detect", "the graphics card is in use")
asked = [w.replace(GAP, x) for w in mine for x in FILL]
got = said(asked)
check(len(got) == 15, f"fifteen languages ({', '.join(got)})")
left = {}
for i, (w, at) in enumerate(mine.items()):
    for lang, texts in got.items():
        if lang != "en" and all(texts[i * len(FILL) + k] == asked[i * len(FILL) + k] for k in range(len(FILL))):
            left.setdefault(at + ": " + w.replace(GAP, "…"), []).append(lang)
for where, langs in left.items():
    check(False, f"no line in web/i18n.js, so it stays English ({len(langs)} languages): {where}")
check(not left, f"each of the {len(mine)} sentences a person can meet is worded in the fourteen other languages")
raw = sorted({f"{lang}: {x}" for lang, texts in got.items() for x in texts if re.fullmatch(r"(?:srv|step|note)\.\w+", x) or re.search(r"\{\w+\}", x)})
check(not raw, "no key and no empty place in a worded sentence" + (f": {raw[:4]}" if raw else ""))
# the sentence inside a sentence is worded too: a page's error, a failed lettering, files that were not read
deep = ["page 003: detect stopped (code 1)", "lettering again: page 003: a page was too large for the graphics card's memory",
        "could not read the files: a.zip is not a zip file"]
eng = re.compile(r"stopped|lettering again|graphics card's|could not read|is not a")
half = [f"{lang}: {x}" for lang, texts in said(deep).items() if lang != "en" for x in texts if eng.search(x)]
check(not half, "a sentence inside another one is worded too" + (f": {half[:4]}" if half else ""))
stale = sorted(w.replace(GAP, "…") for w in NOT_SHOWN - {w for _f, _n, _h, _e, w in all_})
check(not stale, "NOT_SHOWN names only sentences the server still has" + (f": {stale}" if stale else ""))

# ---- the lettering fonts: a menu says a font's name and its note (web/app.js fontText), the note in the page's language.
# The menus' fonts: langs.py fonts=(…); the English note: the one in the server's label (worker/fonts.py FONTS)
def tree(rel):
    with open(os.path.join(CORE, rel), encoding="utf-8") as fh:
        return ast.parse(fh.read())


FONTS = next(ast.literal_eval(n.value) for n in tree("worker/fonts.py").body
             if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "FONTS")
menus = [k.value for n in ast.walk(tree("langs.py")) if isinstance(n, ast.Call) for k in n.keywords if k.arg == "fonts"]
offered = sorted({f for m in menus for f in ast.literal_eval(m)})
notes = {f: re.sub(r"^[^(]*\((.*)\)$", r"\1", FONTS[f][2]) for f in offered}
words_ = said(["font." + f for f in offered])
check(len(menus) == 15 and len(offered) > 40, f"the lettering menus of the languages are read ({len(menus)} menus, {len(offered)} fonts)")
none = [f for f, w in zip(offered, words_["en"]) if w != notes[f]]
check(not none, "every font of a menu has its note in web/i18n.js (font.<key>), the server's own in English" + (f": not {', '.join(none)}" if none else ""))
same = [f"{lang}: {f}" for lang in words_ if lang != "en" for f, w in zip(offered, words_[lang]) if w == notes[f] or w.startswith("font.")]
check(not same, "... and in no other language the English one" + (f": {', '.join(same[:12])}" if same else ""))

print(f"{n_ok}/{n_ok + len(fails)} passed")
sys.exit(1 if fails else 0)

# SPDX-License-Identifier: AGPL-3.0-only
"""translate.py: system prompt per pair (6), pieces JSON, glossary line, reply parsing (whole / fenced / cut off), labels of
all three languages stripped, vlm reading request (crops, numbering, join rule). Made-up text only; no model, no network.
Usage: <python> tests/test_translate.py"""
import base64
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, page_png, tmp_root  # noqa: E402
from transapp import langs, presets, translate  # noqa: E402

check = Check()

# ---- system prompt for every direction
# A direction with its own hand-tuned preset carries that preset's rules, length limit and examples. The six new targets'
# 54 directions have no preset (the plan does not touch PAIRS), so they carry the common rules alone — the target's own
# rules and the source's hint every direction carries regardless, which is the bulk of the prompt.
for src, dst in langs.pairs():
    sp = translate.system_prompt(src, dst, {"honorifics": "drop"})
    tuned = presets.pair(src, dst) is not None
    sn, dn = langs.NAMES[src], langs.NAMES[dst]
    others = [langs.NAMES[c] for c in langs.LANGS if c not in (src, dst)]
    ok = (sp.startswith(f"You translate {sn} comic pages into natural {dn}.")
          and langs.TARGETS[dst].rules.split("\n")[0][:40] in sp
          and langs.SOURCES[src].hint in sp
          and langs.TARGETS[dst].sfx_style in sp
          and f"({sn} spelling exactly as printed -> your spelling)" in sp
          and "never a whole line" in sp
          and sp.rstrip().endswith("Reply with JSON only.")
          and not re.search(r"\{[a-z_]*\}", sp)           # every placeholder filled (the examples are JSON lines)
          and ("Examples of the style wanted" in sp) == tuned   # this direction's preset, when it has one
          and (not tuned or all("- " + r in sp for r in presets.COMMON))   # a presetless direction still gets the common rules
          and not any(o + " comic" in sp for o in others))
    check(ok, f"system prompt {src}->{dst}: names, target rules, source hint, sfx style" + ("" if tuned else " (no preset: common rules)"))
    check(("several columns" in sp) == langs.SOURCES[src].merge_columns, f"{src}->{dst}: column rule only for a column source")
# ---- sound words: every example shown to the model is the target language's own, never an English one (a line whose example
# was CRASH! gave "Purr" and "Hiss" on Spanish pages). SPLASH, BANG and BAM are at home in several languages: not judged.
ENGLISH_SOUNDS = set("CRASH STAMP WHAM THUD BOOM SMASH SNAP CLICK CLACK CREAK SLAM KNOCK RUMBLE WHOOSH SWOOSH THUMP PURR HISS "
                     "MEOW GROWL SQUEAK DRIP CRACK CRUNCH POW SLAP PUNCH RING BUZZ RATTLE SIZZLE SQUISH GULP MUNCH".split())


def english_in(text):
    return sorted(ENGLISH_SOUNDS & set(re.findall(r"[^\W\d_]+", text.upper())))


for dst in langs.LANGS:
    if dst != "en":
        check(not english_in(langs.TARGETS[dst].sfx_style), f"{dst}: the sound words it is shown are its own {english_in(langs.TARGETS[dst].sfx_style)}")
for src, dst in langs.pairs():
    shown = " ".join(e[2] for e in presets.pair(src, dst).examples if e[0] == "sfx") if dst != "en" and presets.pair(src, dst) else ""
    if shown:
        check(not english_in(shown), f"{src}->{dst}: the example sound words are its own {english_in(shown)}")
for dst in ("es", "it"):
    check("not the English one" in translate.system_prompt("ko", dst, {}), f"{dst}: asked for its own sound words, not the English ones")
en = translate.system_prompt("ja", "en", {"honorifics": "keep"})
check(langs.honorifics_text("en", "keep") in en and "{honorifics}" not in en,
      "ja->en: honorifics 'keep' text filled in (the English wording, unchanged)")
check(langs.honorifics_text("en", "drop") in translate.system_prompt("ko", "en", {}), "ko->en: honorifics default 'drop'")
# #18: the text is per target — English reads exactly the base sentence; Russian names its own titles / Cyrillic suffixes
EN_DROP = ("drop Japanese / Korean honorifics and titles of address or turn them into natural English (Mr., Ms., sir, "
           "first names) as the relationship suggests.")
check(langs.honorifics_text("en", "drop") == EN_DROP, "en honorifics text is the base sentence, word for word")
ru = translate.system_prompt("ja", "ru", {"honorifics": "keep"})
ru_keep = next((ln for ln in ru.splitlines() if ln.startswith("- Honorifics:")), "")
check("-сан" in ru_keep and "-кун" in ru_keep and "romanised" not in ru_keep,
      "ja->ru 'keep': the Cyrillic suffixes a Russian reader knows (its own honorifics line)")
check("-san, -кун" not in ru, "ja->ru: no mixed Latin / Cyrillic suffix list")
es = translate.system_prompt("ja", "es", {"honorifics": "drop"})
check("señor" in es.lower() and "господин" not in es and "Señor / Senhor" not in es,
      "ja->es 'drop': Spanish titles only, never another language's")
de = translate.system_prompt("ko", "de", {"honorifics": "drop"})
check("Herr" in de and "Senhor" not in de and "господин" not in de, "ko->de 'drop': German titles only")
zh = translate.system_prompt("ja", "zh-hans", {})
check("honorific" not in zh.lower(), "ja->zh-hans: no honorifics text (the target has no such option)")
check("page picture" not in translate.system_prompt("ja", "ko", {}, picture=False), "no picture: the prompt does not promise one")
# ---- N2: honorifics = keep must not read a single "drop them" instruction, nor see an example that drops one
for src in ("ja", "ko"):
    for dst in ("es", "pt", "de", "ru"):
        keep = translate.system_prompt(src, dst, {"honorifics": "keep"})
        drop = translate.system_prompt(src, dst, {"honorifics": "drop"})
        check("Never write" not in keep and "never write -ssi" not in keep,
              f"N2 {src}->{dst} keep: no 'never write' address rule in a keep prompt")
        check("Never write" in drop or "never write -san" in drop,
              f"N2 {src}->{dst} drop: the drop text still says so (in the honorifics line)")
        # the pair's own address rule stays (it says what さん / 씨 becomes); only the "never write" ban moved
        addr = "- Address:" if src == "ja" else "- A job title after a name"
        check(addr in keep, f"N2 {src}->{dst}: the address rule stays for keep (it is not the ban)")
        n_keep = sum(1 for ln in keep.splitlines() if ln.startswith('{"id"'))
        n_drop = sum(1 for ln in drop.splitlines() if ln.startswith('{"id"'))
        check(n_keep < n_drop, f"N2 {src}->{dst}: a keep prompt leaves out the examples that drop a suffix ({n_keep} < {n_drop})")
        check(not any(("さん" in ln or "씨" in ln or "-ssi" in ln) and ln.startswith('{"id"') and "->" in ln
                      for ln in [l for l in keep.splitlines() if l.startswith('{"id"')]),
              f"N2 {src}->{dst}: no kept example shows a dropped suffix")
# the en example set is the base's: it never had a Mr. example, and en keep is unchanged (prompt hashes are checked below)
check("Mr." not in translate.system_prompt("ja", "en", {"honorifics": "keep"}), "en keep: no Mr. example (the base's set)")
# ---- L3: a keep prompt must not map the suffixes (or 선배) to the name alone next to "keep -san / -kun"
for src in ("ja", "ko"):
    for dst in ("es", "pt", "de", "ru"):
        keep = translate.system_prompt(src, dst, {"honorifics": "keep"})
        drop = translate.system_prompt(src, dst, {"honorifics": "drop"})
        addr = [ln for ln in keep.splitlines() if ln.startswith(("- Address:", "- A job title after a name"))]
        bad = [ln for ln in addr if "-> the name alone" in ln and ("さん" in ln or "선배" in ln)]
        check(addr and not bad, f"L3 {src}->{dst} keep: no '-> the name alone' beside 'keep the honorifics' ({bad[:1]})")
        # the keep line keeps the rest of the rule, and names the suffix it keeps
        # N8: the ko pairs spell it as their honorifics line does (sunbae in Latin, сонбэ in Cyrillic), not one Latin form
        want = (("-сэмпай" if dst == "ru" else "-senpai") if src == "ja"
                else ("-сонбэ" if dst == "ru" else "-sunbae"))   # the suffix each pair keeps
        check(any(want in ln for ln in addr), f"L3 {src}->{dst} keep: the suffix to keep is named in the address rule ({want})")
        check(any("-> the name alone" in ln for ln in drop.splitlines() if ln.startswith(("- Address:", "- A job title"))),
              f"L3 {src}->{dst} drop: the drop prompt is unchanged (it still turns the suffix into the name alone)")
# Korean keeps -ssi / -nim as the honorifics line says; its 선배 clause turns round to the honorifics line's own spelling
check("-sunbae after the name" in translate.system_prompt("ko", "es", {"honorifics": "keep"}),
      "L3 ko->es keep: 선배 -> -sunbae after the name")
# ---- N8: one spelling of 선배 inside a prompt, in the script that prompt is written in
for dst, want in (("es", "-sunbae"), ("pt", "-sunbae"), ("de", "-sunbae"), ("ru", "-сонбэ")):
    keep = translate.system_prompt("ko", dst, {"honorifics": "keep"})
    # the Latin form L3 used must not sit beside the Cyrillic honorifics line, and no prompt mixes the two scripts
    check(want in keep and "-seonbae" not in keep,
          f"N8 ko->{dst} keep: 선배 is spelled {want} (the honorifics line's form), never -seonbae")
    check(("сонбэ" in keep) if dst == "ru" else ("sunbae" in keep),
          f"N8 ko->{dst} keep: the honorifics line still carries its own form")
# ---- L4: a kept 오빠 / 형 / 누나 / 언니 is named, not dropped to the name alone, in the four ko pairs
for dst, words in (("es", "oppa / hyung / noona / unnie"), ("pt", "oppa / hyung / noona / unnie"),
                   ("de", "oppa / hyung / noona / unnie"), ("ru", "оппа / хён / нуна / онни")):
    keep = translate.system_prompt("ko", dst, {"honorifics": "keep"})
    sib = [ln for ln in keep.splitlines() if "오빠" in ln]
    check(sib and "to anyone else the name alone" not in sib[0] and words in sib[0],
          f"L4 ko->{dst} keep: the sibling clause keeps 오빠's own word ({words})")
    # the real-brother half of the clause is the drop rule's text, untouched
    drop = translate.system_prompt("ko", dst, {"honorifics": "drop"})
    dsib = [ln for ln in drop.splitlines() if "오빠" in ln]
    check(dsib and "to anyone else the name alone" in dsib[0], f"L4 ko->{dst} drop: the drop prompt still says the name alone")
# English has no address rule with a suffix clause, so its keep prompt is the base's (the sha256 pin above holds it)
# ---- N3 / §4: the six OLD directions' prompts are the base's, byte for byte (sha256 pinned from 1b0bf19, re-pinned 12-08 for "chapter" -> "project" in the narration / style sentences: the prompts with those words turned back hash to the old pins; any future edit
#      to a shared rule that reaches en / ja / ko trips this line)
import hashlib  # noqa: E402
OLD_PROMPT_SHA = {  # 6 directions x drop/keep x picture on/off: sha256 of the base's own prompts (1b0bf19, wording project since 12-08)
    "ja>ko|drop|1": "e4c9bf4d075c7dc2fd91fb708ed89b988e80582e426a5b9df00fd6fba202470e",
    "ja>ko|drop|0": "8fa3357682173820779aa892ddbade1b43f5c13e918c63743e702a90b5c49a50",
    "ja>ko|keep|1": "e4c9bf4d075c7dc2fd91fb708ed89b988e80582e426a5b9df00fd6fba202470e",
    "ja>ko|keep|0": "8fa3357682173820779aa892ddbade1b43f5c13e918c63743e702a90b5c49a50",
    "ja>en|drop|1": "06f1509cd130ec3a6364536df0cec8c0df31ae3f66092bf741cf8fac73315cd8",
    "ja>en|drop|0": "59d811f8c134f7f415022276930b536930e93fdb302a3abb58dfdc248f967217",
    "ja>en|keep|1": "c16fdcb9425b92fc12c77425b8f90927858a0fbbee9d15cba8a7ab0604b63ed1",
    "ja>en|keep|0": "3ecbbfce39fed65b894e64e1266ed0c34368bfea65c447657c7e4eedbec9c8df",
    "ko>ja|drop|1": "d9bf2282a5d3d580f8c27c98c5750bd0258e7773bbe1728b0bdcd0648f3098cf",
    "ko>ja|drop|0": "b9726b884a86cf3d298af9a3ed672e582287f468d38927d1e349fd375dd46ee0",
    "ko>ja|keep|1": "d9bf2282a5d3d580f8c27c98c5750bd0258e7773bbe1728b0bdcd0648f3098cf",
    "ko>ja|keep|0": "b9726b884a86cf3d298af9a3ed672e582287f468d38927d1e349fd375dd46ee0",
    "ko>en|drop|1": "427d69eb923fab191acde1bb6919921033425f9b1dfeb61e3f1a004132aa06a1",
    "ko>en|drop|0": "76d3f714117e6102fe352597e7d313d44d869cc1cb401ca99bddb8d27e586334",
    "ko>en|keep|1": "f3c8a75436279e621ff69c0e71509815bbc06242a425e0c626f3858fdf0c0a91",
    "ko>en|keep|0": "80cde7e40c943fd4207f63f03ba7c13cf585a0e48e4490b5ab81d8617d8e2ed8",
    "en>ja|drop|1": "ed933009e1ad529008caa8f7a9caf9cef44a78de42021dfa2bfbd0d51649a8fe",
    "en>ja|drop|0": "c8b149f362539e3f6ee2b81f5524c783e0380c267bdb690488336ba72c3e58eb",
    "en>ja|keep|1": "ed933009e1ad529008caa8f7a9caf9cef44a78de42021dfa2bfbd0d51649a8fe",
    "en>ja|keep|0": "c8b149f362539e3f6ee2b81f5524c783e0380c267bdb690488336ba72c3e58eb",
    "en>ko|drop|1": "3a6f92cfabd3d00d3b69fc13f3d381f2afe84d7d2be27cbb2a5539b9d0cd2d2f",
    "en>ko|drop|0": "67f591c7a2faea5ed2a78b7ff364b21b0ab79ef914a721064454727a95c158ff",
    "en>ko|keep|1": "3a6f92cfabd3d00d3b69fc13f3d381f2afe84d7d2be27cbb2a5539b9d0cd2d2f",
    "en>ko|keep|0": "67f591c7a2faea5ed2a78b7ff364b21b0ab79ef914a721064454727a95c158ff",
}
def _sha(src, dst, hon, pic):
    return hashlib.sha256(translate.system_prompt(src, dst, {"honorifics": hon}, picture=pic).encode()).hexdigest()
# (the pins hold the prompts with the copied letters before the translation; the places it can have now differ in nothing else)
_now, translate.START = translate.START, "before"
_changed = [k for k, want in OLD_PROMPT_SHA.items()
            if _sha(*k.split("|")[0].split(">"), k.split("|")[1], k.split("|")[2] == "1") != want]
check(not _changed, f"the six old directions' 24 prompts are the base's, byte for byte (changed: {_changed})")


def _bare(text):
    """A system prompt without the rule's sentence on the copy and without the examples' copies."""
    out = []
    for ln in text.split("\n"):
        if ln.startswith("- Translate every piece"):
            ln = ln.split(" Each entry ")[0]
        elif " -> {" in ln:
            p, r = ln.split(" -> ", 1)
            ln = p + " -> " + json.dumps({k: v for k, v in json.loads(r).items() if k != "start"}, ensure_ascii=False)
        out.append(ln)
    return "\n".join(out)


_other = []
for _k in OLD_PROMPT_SHA:
    _d, _h, _p = _k.split("|")
    _texts = []
    for translate.START in ("before", "after", "none"):
        _texts.append(translate.system_prompt(*_d.split(">"), {"honorifics": _h}, picture=_p == "1"))
    if len(set(_texts)) != 3 or len({_bare(x) for x in _texts}) != 1:
        _other.append(_k)
translate.START = _now
check(not _other, f"the place of the copy changes the rule's one sentence and the examples' copies, nothing else ({_other})")

# ---- pieces, glossary, context
units = [{"id": 1, "kind": "text", "bubble": 0, "src": "やあ"},
         {"id": 2, "kind": "text", "bubble": None, "src": "その頃", "columns": 3},
         {"id": 3, "kind": "sfx", "bubble": None, "src": "ドン"}]
ps = [json.loads(l) for l in translate.pieces(units)]
check(ps == [{"id": 1, "kind": "bubble", "text": "やあ"}, {"id": 2, "kind": "caption", "text": "その頃", "columns": 3},
             {"id": 3, "kind": "sfx", "text": "ドン"}], "pieces: one JSON object per line with id / kind / text / columns")
kunits = [{"id": 1, "kind": "text", "bubble": 0, "src": "ねえまってそのきってをおくるの"},
          {"id": 2, "kind": "text", "bubble": 1, "src": "手紙をおくる"}, {"id": 3, "kind": "text", "bubble": 2, "src": "ハロー"}]
kp = [json.loads(l) for l in translate.pieces(kunits, "ja")]
check("まって:" in kp[0].get("notes", "") and "おくる:" in kp[0]["notes"] and "notes" not in kp[1] and "notes" not in kp[2],
      f"kana-only piece gets notes for its ambiguous words; kanji-rich or plain pieces none ({kp})")
check("notes" not in json.loads(translate.pieces(kunits, "ko")[0]) and translate.word_notes("ねえまって", "en") == "",
      "notes only for a source with a kana word list")
kt = translate.user_text(kunits, "ja", "en")
check("come with \"notes\"" in kt and "come with \"notes\"" not in translate.user_text(units, "ja", "en"),
      "the notes line only when a piece has notes")
ut = translate.user_text(units, "ja", "ko", {"タロウ": "타로"}, prev="あ -> 아", same_page="")
check(ut.startswith("Glossary (Japanese -> Korean): タロウ = 타로"), "glossary line names the pair")
check("The page before" in ut and ut.rstrip().endswith('"text": "ドン"}'), "page before as context; pieces last")
ut2 = translate.user_text(units[:1], "en", "ja", {}, same_page="HI -> やあ")
check("Glossary" not in ut2 and "already translated" in ut2, "no glossary when empty; same-page context for line redo")

d = tmp_root("translate_")
pp = os.path.join(d, "p.png")
with open(pp, "wb") as f:
    f.write(page_png(1600, 2400))
from transapp import pageimport  # noqa: E402


def MAKE(path, ask):
    """Who decodes the page, as in a project's run: the decode child (this process never decodes a page)."""
    return pageimport.page_pictures(path, ask, os.path.join(d, "decode"), 64, log=lambda m: None)


msgs = translate.page_messages(units, "ja", "ko", {}, picture_path=pp, make=MAKE)
img = msgs[1]["content"][0]
check(img["type"] == "image_url" and img["image_url"]["url"].startswith("data:image/jpeg;base64,"), "picture part first")
from PIL import Image  # noqa: E402
im = Image.open(io.BytesIO(base64.b64decode(img["image_url"]["url"].split(",", 1)[1])))
check(max(im.size) <= 1024, f"page picture at most 1024 px ({im.size})")
msgs = translate.page_messages(units, "ja", "ko", {}, picture_path=None)
check(len(msgs[1]["content"]) == 1, "no picture part when not asked")
check(translate.answer_room(units) == min(6000, 160 + 105 * 3 + 3 * (2 + 3 + 2)), "answer room from pieces and letters")
check(translate.answer_room([{"src": "x" * 5000}] * 3) == 6000, "answer room capped at 6000")
check(set(translate.SCHEMA["properties"]["names"]["items"]["properties"]) == {"src", "tr"}, "schema names = {src, tr}")
li = translate.SCHEMA["properties"]["lines"]["items"]
_place, _forms = translate.START, {}
for translate.START in ("after", "before", "none"):
    _it = translate.schema_for(2)["properties"]["lines"]["items"]
    _sys = translate.system_prompt("ko", "ja", {})
    _ex = [json.loads(ln.split(" -> ", 1)[1]) for ln in _sys.splitlines() if " -> {" in ln]
    _forms[translate.START] = (list(_it["properties"]), _it["required"], {tuple(x) for x in _ex}, "under \"start\"" in _sys, "{" in _sys.split("Examples")[0])
translate.START = _place
_want = {"after": ["id", "text", "start"], "before": ["id", "start", "text"], "none": ["id", "text"]}
check(_place == "after", "the piece's first letters are copied after the translation: a copy before it could end the translation where the copy ended")
check(all(_forms[k] == (v, v, {tuple(v)}, k != "none", False) for k, v in _want.items()),
      f"translate.START: the reply form, the rule and every example put the copy in the same place ({_forms})")
s7 = translate.schema_for(7)["properties"]["lines"]
check(s7["minItems"] == 7 and s7["maxItems"] == 7 and "minItems" not in translate.SCHEMA["properties"]["lines"]
      and li["properties"]["start"]["maxLength"] == 40, "schema_for(n): exactly n lines; the start copy is short")
check("under \"start\"" in translate.system_prompt("ko", "en", {}) and "that piece alone" in translate.system_prompt("ja", "ko", {}),
      "the prompt asks for the copied start and the piece's own words")

# ---- a line given to the wrong piece
mp = [{"id": 1, "src": "あらきれいだね"}, {"id": 2, "src": "さむいがたのしい"}, {"id": 3, "src": "いるならあげるよ"}]
ok_lines = [{"id": 1, "start": "あらきれ", "text": "a"}, {"id": 2, "start": "さむい", "text": "b"}, {"id": 3, "start": "いるな", "text": "c"}]
check(translate.misplaced(ok_lines, mp) == {}, "misplaced: every start opens its own piece")
swap = [{"id": 1, "start": "さむいが", "text": "b"}, {"id": 2, "start": "あらきれ", "text": "a"}, {"id": 3, "start": "いるな", "text": "c"}]
check(translate.misplaced(swap, mp) == {1: 2, 2: 1}, "misplaced: two lines that traded places")
data = {"lines": json.loads(json.dumps(swap))}
check(translate.realign(data, mp) == 2 and sorted((x["id"], x["text"]) for x in data["lines"]) == [(1, "a"), (2, "b"), (3, "c")],
      "realign: lines that only traded places go back to their own pieces")
rot = [{"id": 1, "start": "さむい", "text": "b"}, {"id": 2, "start": "いるなら", "text": "c"}, {"id": 3, "start": "いる", "text": "c2"}]
data = {"lines": json.loads(json.dumps(rot))}
check(translate.misplaced(rot, mp) == {1: 2, 2: 3} and translate.realign(data, mp) == 0 and data["lines"] == rot,
      "realign: no blind move when the misplaced lines are no clean swap or rotation")
check(translate.misplaced([{"id": 1, "start": "", "text": "x"}, {"id": 2, "text": "y"}, {"id": 3, "start": "ちがう", "text": "z"}], mp) == {}
      and translate.misplaced([{"id": 1, "start": "おや", "text": "x"}], [{"id": 1, "src": "おや"}, {"id": 2, "src": "おやすみ"}]) == {},
      "misplaced: no start, a start that opens no piece, a tie with a piece of the same beginning: not judged")
en_units = [{"id": 4, "src": "WE'LL TAIL HIM!"}, {"id": 5, "src": "THANKS, MISTER!"}]
check(translate.misplaced([{"id": 4, "start": "Thanks,", "text": "x"}, {"id": 5, "start": "THANKS", "text": "y"}], en_units) == {4: 5},
      "misplaced: compared on letters only, any case")
late = '{"lines": [{"id": 1, "text": "하나", "start": "やあ"}, {"id": 2, "text": "둘", "start": "ま\\"た"}, {"id": 3, "text": "셋", "sta'
pl = translate.parse_reply(late)
check(pl and pl.get("partial") and [(x["id"], x["text"], x.get("start")) for x in pl["lines"]] == [(1, "하나", "やあ"), (2, "둘", 'ま"た'), (3, "셋", None)],
      f"a reply cut off inside a copy that comes after the translation keeps that whole translation ({pl})")
cutp = '{"lines": [{"id": 1, "start": "やあ", "text": "하나"}, {"id": 2, "start": "ま\\"た", "text": "둘"}, {"id": 3, "start": "x", "te'
pc = translate.parse_reply(cutp)
check(pc and [x["id"] for x in pc["lines"]] == [1, 2] and pc["lines"][1]["start"] == 'ま"た' and pc["lines"][0]["text"] == "하나",
      "cut-off reply with starts keeps the complete lines")

# ---- reply parsing
whole = json.dumps({"lines": [{"id": 1, "text": "안녕"}], "names": [{"src": "タロウ", "tr": "타로"}]}, ensure_ascii=False)
check(translate.parse_reply(whole)["lines"][0]["text"] == "안녕", "whole reply")
check(translate.parse_reply("```json\n" + whole + "\n```")["names"][0]["tr"] == "타로", "fenced reply")
cut = '{"lines": [{"id": 1, "text": "하나"}, {"id": 2, "text": "둘 \\"따옴표\\""}, {"id": 3, "text": "셋이 잘'
p = translate.parse_reply(cut)
check(p and p.get("partial") and [x["id"] for x in p["lines"]] == [1, 2] and p["lines"][1]["text"] == '둘 "따옴표"',
      "cut-off reply keeps the complete lines")
check(translate.parse_reply("nothing here") is None and translate.parse_reply("") is None, "unreadable reply -> None")
pb = translate.parse_reply('{"blocks": [{"id": 4, "text": "あ"}, {"id": 5, "te', key="blocks")
check(pb and pb["blocks"] == [{"id": 4, "text": "あ"}], "cut-off reading reply keeps complete blocks")
nunits = units + [{"id": 4, "kind": "text", "bubble": 1, "src": "タロウとハナが来た"}]
col = translate.collect({"lines": [{"id": 1, "text": "[캡션] 안녕"}, {"id": 3, "text": "쾅"}],
                         "names": [{"src": "タロウ", "tr": "타로"}, {"ja": "ハナ", "tr": "하나"}]}, nunits, {"sfx": False})
check(col["units"]["1"] == {"src": "やあ", "tr": "안녕", "keep": False} and col["units"]["2"]["tr"] == "",
      "collect: tr per unit, a missing line stays empty")
check(col["units"]["3"]["keep"] is True and col["names"] == {"タロウ": "타로", "ハナ": "하나"}, "sfx kept while sfx off; names")
# names that are no names (made-up pieces): a whole line, a kana interjection, a name not printed, a lone sound effect
g_units = [{"id": 1, "kind": "text", "bubble": 0, "src": "ねえまってよぼうや"}, {"id": 2, "kind": "text", "bubble": 1, "src": "ザザン"},
           {"id": 3, "kind": "text", "bubble": 2, "src": "山田先生がきたぞにげろ"}]
col = translate.collect({"lines": [], "names": [
    {"src": "ねえまって", "tr": "네에맛테"}, {"src": "ザザン", "tr": "철썩"}, {"src": "山田先生", "tr": "야마다 선생님"},
    {"src": "山田先生がきたぞにげろ", "tr": "야마다 선생님이 왔다! 도망쳐!"}, {"src": "田中", "tr": "다나카"}]},
    g_units, {"src": "ja", "dst": "ko"})
check(col["names"] == {"山田先生": "야마다 선생님"},
      f"collect: only names that pass the glossary rule are stored ({col['names']})")
# sound effects while 🔊 is on: an unsure one the model wrote in the target language is lettered, not kept
s_units = [{"id": 1, "kind": "sfx", "bubble": None, "src": "ガタン", "low": True},
           {"id": 2, "kind": "sfx", "bubble": None, "src": "ゴゴゴ", "low": True},
           {"id": 3, "kind": "text", "bubble": None, "src": "ほら", "low": True},
           {"id": 4, "kind": "sfx", "bubble": None, "src": "ドン"}]
col = translate.collect({"lines": [{"id": 1, "text": "THUD"}, {"id": 2, "text": "ゴゴゴ"}, {"id": 3, "text": "Look"},
                                   {"id": 4, "text": "BOOM"}], "names": []}, s_units, {"src": "ja", "dst": "en", "sfx": True})
check([col["units"][k]["keep"] for k in "1234"] == [False, True, True, False],
      "sfx on: an unsure sfx with a target-language line is lettered; one echoed back stays; unsure text stays; sure sfx lettered")
col = translate.collect({"lines": [{"id": 1, "text": "THUD"}], "names": []}, s_units[:1], {"src": "ja", "dst": "en", "sfx": False})
check(col["units"]["1"]["keep"] is True, "sfx off: every sound effect is kept as drawn")
# a caption's printed number: the model took the numbers of a page's captions for the list's own and left them out
n_units = [{"id": 1, "kind": "text", "bubble": None, "src": "（14）あるひのこと"}, {"id": 2, "kind": "text", "bubble": None, "src": "(19・20) もりへいった"},
           {"id": 3, "kind": "text", "bubble": None, "src": "（3）みんなで"}, {"id": 4, "kind": "text", "bubble": 0, "src": "（5）はい"},
           {"id": 5, "kind": "text", "bubble": None, "src": "（6）おわり"}, {"id": 6, "kind": "text", "bubble": None, "src": "３人がきた"}]
n_lines = [{"id": 1, "text": "One day"}, {"id": 2, "text": "they went into the forest"}, {"id": 3, "text": "(3) All of them"},
           {"id": 4, "text": "Yes"}, {"id": 5, "text": ""}, {"id": 6, "text": "Three people came"}]
col = translate.collect({"lines": n_lines, "names": []}, n_units, {"src": "ja", "dst": "en"})
got = [col["units"][str(i)]["tr"] for i in range(1, 7)]
check(got[:3] == ["(14) One day", "(19, 20) they went into the forest", "(3) All of them"],
      f"a caption's printed number the model left out is back at its start, one it kept is not doubled ({got[:3]})")
check(got[3:] == ["Yes", "", "Three people came"], f"... never in a balloon, on an empty line, or for a number in a sentence ({got[3:]})")
col = translate.collect({"lines": [{"id": 2, "text": "숲으로 갔다"}], "names": []}, n_units, {"src": "ja", "dst": "ko"})
check(col["units"]["2"]["tr"] == "(19・20) 숲으로 갔다", f"... in Korean the numbers stay as printed ({col['units']['2']['tr']})")
# a footnote's star the model left out is back at its end of the line; never doubled, never for two stars, a short sound, or against a comment
f_units = [{"id": 1, "kind": "text", "bubble": 0, "src": "Our bakery is open every single day!*"}, {"id": 2, "kind": "text", "bubble": None, "src": "*But closed on Mondays."},
           {"id": 3, "kind": "text", "bubble": 1, "src": "The oven never sleeps.*"}, {"id": 4, "kind": "text", "bubble": 2, "src": "*I hope the bread is fine*"},
           {"id": 5, "kind": "text", "bubble": 3, "src": "crunch*"}, {"id": 6, "kind": "text", "bubble": 4, "src": "What a d*rn good loaf"},
           {"id": 7, "kind": "text", "bubble": 5, "src": "We also sell honey cake.*", "wish": {"now": "Auch Honigkuchen.*", "note": "no star"}}, {"id": 8, "kind": "text", "bubble": 6, "src": "We are never late.*"}, {"id": 9, "kind": "text", "bubble": 7, "src": "Where the h* is my honey cake"}, {"id": 10, "kind": "text", "bubble": 8, "src": "Who burnt the b*"}]
f_lines = ["Unsere Bäckerei hat jeden Tag offen!", "Nur montags nicht.", "Der Ofen schläft nie.*", "Hoffentlich ist das Brot gut", "knusper", "Was für ein gutes Brot", "Auch Honigkuchen.", "", "Wo ist mein Honigkuchen", "Wer hat das verbrannt"]
col = translate.collect({"lines": [{"id": i + 1, "text": t} for i, t in enumerate(f_lines)], "names": []}, f_units, {"src": "en", "dst": "de"})
got = [col["units"][str(i)]["tr"] for i in range(1, 11)]
check(got == ["Unsere Bäckerei hat jeden Tag offen!*", "*Nur montags nicht.", *f_lines[2:]], f"a footnote's star stays at its end of the line ({got})")
check(translate.keep_default(s_units[0], {"sfx": True}) is True, "keep_default without a line: the old rule (unsure = kept)")
ut3 = translate.user_text(units[:1], "ja", "ko", {"タロウ": "타로", "ねえまって": "네에맛테", "あっにげろ！": "앗, 도망쳐!"})
check("タロウ = 타로" in ut3 and "ねえまって" not in ut3 and "にげろ" not in ut3,
      "a stored glossary is sent without entries that break the rule")
# 📛 the names a person set (job.json names.set) are not judged by that rule and are sent first
ut4 = translate.user_text(units[:1], "ja", "ko", {"タロウ": "타로", "ねえまって": "네에맛테", "さくら": "사쿠라"}, keep={"さくら"})
check(ut4.startswith("Glossary (Japanese -> Korean): さくら = 사쿠라; タロウ = 타로\n") and "ねえまって" not in ut4,
      "keep: a person's hiragana-only name is sent, first; the model's hiragana phrase still is not")
check(translate.clean_glossary({"さくら": "사쿠라", "あっにげろ！": "앗"}, "ja", keep={"さくら", "なし"}) == {"さくら": "사쿠라"}
      and translate.clean_glossary({"さくら": "사쿠라"}, "ja") == {}, "clean_glossary(keep=): only the kept spellings pass the rule unseen")
many = {f"人物{i}": f"인물{i}" for i in range(90)}
many["さくら"] = "사쿠라"
first = translate.user_text(units[:1], "ja", "ko", many, keep={"さくら"}).split("\n", 1)[0]
check(first.count(" = ") == 80 and "さくら = 사쿠라; 人物0 = " in first and "人物78 = " in first and "人物79 = " not in first,
      "keep: a person's entry is among the 80 sent however late it was stored")
kmsg = translate.page_messages(units[:1], "ja", "ko", {}, {"さくら": "사쿠라"}, keep={"さくら"})
check("さくら = 사쿠라" in kmsg[1]["content"][-1]["text"]
      and "さくら" not in translate.page_messages(units[:1], "ja", "ko", {}, {"さくら": "사쿠라"})[1]["content"][-1]["text"],
      "page_messages(keep=) passes it on; without keep the rule holds as before")

# ---- labels in ko / ja / en
cases = [("[캡션] 그때였다", "그때였다"), ("효과음: 쾅", "쾅"), ("(나레이션) 다음 날", "다음 날"),
         ("【キャプション】その時", "その時"), ("〔効果音〕ドン", "ドン"), ("セリフ：こんにちは", "こんにちは"),
         ("<sfx>BOOM</sfx>", "BOOM"), ("Caption: The next day", "The next day"), ("[narration] Later [/narration]", "Later"),
         ("He said [bubble] hi", "He said hi"), ("ナレーション: 翌日", "翌日"), ("Just text", "Just text")]
for a, b in cases:
    check(translate.strip_tag(a) == b, f"strip {a!r} -> {b!r} (got {translate.strip_tag(a)!r})")
check(translate.tr_of({"ko": "옛 키"}) == "옛 키" and translate.tr_of({"tr": "새", "ko": "옛"}) == "새", "tr_of reads tr, then old ko")

# ---- vlm reading request
blocks = [{"id": 7, "bbox": [100, 100, 300, 900]}, {"id": 9, "bbox": [1000, 200, 1400, 400]}, {"id": 11, "bbox": [5, 5, 5, 5]}]
rm, ids = translate.read_messages("ja", pp, blocks, 1600, 2400, make=MAKE)
parts = rm[1]["content"]
check(ids == [7, 9], "vlm: one crop per block with a box (empty box skipped)")
check([p["text"] for p in parts if p["type"] == "text"][1:3] == ["Block 7:", "Block 9:"], "vlm: crops numbered by block id")
crops = [Image.open(io.BytesIO(base64.b64decode(p["image_url"]["url"].split(",", 1)[1]))) for p in parts if p["type"] == "image_url"]
check(all(max(c.size) <= 512 for c in crops) and crops[0].size[1] == 512, f"vlm: longest side <= 512 ({[c.size for c in crops]})")
check(abs(crops[1].size[0] / crops[1].size[1] - (400 * 1.12) / (200 * 1.12)) < 0.05, "vlm: crop = bbox + 6 % margin each side")
sysr = rm[0]["content"]
check("exactly as printed, in Japanese" in sysr and "no translation" in sysr and "empty string" in sysr, "vlm system prompt")
check("Vertical" in sysr and "Vertical" not in translate.read_system("ko"), "vertical hint only for a vertical source")
with Image.open(pp) as pim:
    c2 = translate.crop_block(pim, [50, 50, 100, 100], scale=(2.0, 2.0), short=0)   # layout at half the picture's size
    c3 = translate.crop_block(pim, [50, 50, 100, 80])
    c4 = translate.crop_block(pim, [0, 0, 1000, 60])
check(abs(c2.size[0] - 112) <= 2, f"vlm: layout size differing from the picture is scaled ({c2.size})")
check(min(c3.size) == 256 and abs(c3.size[0] / c3.size[1] - 56 / 33.6) < 0.05,
      f"vlm: a small crop is enlarged to a short side of 256 px, shape kept ({c3.size})")
check(max(c4.size) == 512, f"vlm: enlarging never passes the longest side 512 ({c4.size})")
rm2, _ = translate.read_messages("ja", pp, [{"id": 1, "bbox": [50, 50, 100, 100]}], 800, 1200, make=MAKE)
c5 = Image.open(io.BytesIO(base64.b64decode(rm2[1]["content"][2]["image_url"]["url"].split(",", 1)[1])))
check(min(c5.size) == 256, f"vlm: the request carries the enlarged crop ({c5.size})")
lay = {"blocks": [{"id": 1, "bbox": [0, 0, 1, 1], "src": ""}, {"id": 2, "bbox": [0, 0, 1, 1], "src": ""}],
       "units": [{"id": 1, "blocks": [2, 1], "src": ""}], "ocr_pending": True}
translate.apply_reading(lay, {1: "まえ\n", 2: "あと"}, "ja")
check(lay["units"][0]["src"] == "あとまえ" and not lay["ocr_pending"], "ja: block texts joined in the unit's block order, no space")
lay["ocr_pending"] = True
translate.apply_reading(lay, {1: "WORLD", 2: "HELLO"}, "en")
check(lay["units"][0]["src"] == "HELLO WORLD" and lay["blocks"][0]["src"] == "WORLD", "en: joined with a space; blocks filled")
translate.apply_reading(lay, {1: "세상", 2: ""}, "ko")
check(lay["units"][0]["src"] == "세상", "ko: an unreadable block adds nothing")

# ---- ordinary English lines that share four words with the reading prompt are readings, not the prompt coming back
_ordinary = ["Look at the bottom of the page for the answer!", "Turn to the back of the page for your prize!",
             "I'm still drawing a comic page, you know.", "Copy the text of this letter by tonight.",
             "Each crop is one more mouth we can feed.", "Hold the line! Join the lines of the second squad!"]
_bad = [l for l in _ordinary if translate.not_a_reading(l)]
check(not _bad, f"an ordinary English line is a reading even when four words match the prompt ({_bad})")
check(not translate.not_a_reading("$$$"), "a row of dollars is a reading (a page may print one)")
check(not translate.not_a_reading("$5 – $10"), "a price range in dollars is a reading")
# a $…$ pair is prompt markup only with a backslash inside (TeX): dollars alone are what a page may print
check(not translate.not_a_reading("$$ SALE $$"), "a sale wrapped in double dollars is a reading")
check(not translate.not_a_reading("$ MONEY $"), "a word between dollars is a reading")
check(not translate.not_a_reading("$$$ CASH $$$"), "dollars around a word are a reading")
check(translate.not_a_reading(r"$\frac{1}{2}$") and translate.not_a_reading(r"$\text{Copy}$"),
      "a TeX command between dollars is still prompt markup")
# …and stage 2 keeps such a block's own reading, in the block and in its unit
_lay_o = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": ""},
                     {"id": 2, "bbox": [0, 0, 9, 9], "src": ""}],
          "units": [{"id": 1, "blocks": [1, 2], "src": ""}], "ocr_pending": True}
translate.apply_reading(_lay_o, {1: "Look at the bottom of the page for the answer!",
                                 2: "Each crop is one more mouth we can feed."}, "en")
check(_lay_o["blocks"][0]["src"] == "Look at the bottom of the page for the answer!"
      and _lay_o["units"][0]["src"] == "Look at the bottom of the page for the answer! Each crop is one more mouth we can feed.",
      f"stage 2 keeps an ordinary line's reading ({_lay_o['units'][0]['src']!r})")
# …and stage 3 takes it as the new reading
_lay_o3 = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": "L0OK AT THE B0TT0M", "doubt": True}],
           "units": [{"id": 1, "blocks": [1], "src": "L0OK AT THE B0TT0M"}]}
translate.apply_reread(_lay_o3, {1: "Look at the bottom of the page for the answer!"}, "en")
check(_lay_o3["units"][0]["src"] == "Look at the bottom of the page for the answer!",
      f"stage 3 takes an ordinary line's reading ({_lay_o3['units'][0]['src']!r})")
# the prompt itself is still caught: a four-word share is not enough, a copy of it covers most of its words
check(translate.not_a_reading("No translation, no explanation. Just do it."),
      "a line made of the prompt's own words is still caught")
_full = translate.READ_SYSTEM.replace("{src}", "Chinese").replace("{vertical}", "") + " " + translate.READ_ASK
check(translate.not_a_reading(_full + " RUN!"), "a copy of the whole prompt with a short real line added is still caught")
check(translate.not_a_reading(" ".join(translate._READ_INSTRUCTION.split()[:20])),
      "half the prompt's words in a row are still caught (more than half the reading)")

# ---- an answer that is the reading prompt's own instruction, not a reading (a made-up line's worth of prompt markup)
check(translate.not_a_reading(r"$\text{Copy the text of every block:2.}$"),
      "an answer in prompt markup is no reading")
check(translate.not_a_reading("Copy the text of every block: 2."), "the bare instruction is no reading")
check(translate.not_a_reading("$Copy the text of every block: 2.$"), "a $…$ pair around the whole answer is no reading")
check(translate.not_a_reading("<|endoftext|>"), "a <|…|> token is no reading")
check(not translate.not_a_reading("Copy that, block 2!"), "a real line holding one instruction word is a reading")
check(not translate.not_a_reading("Block the door"), "…also with block")
check(not translate.not_a_reading("오늘은 기왕 온 김에"), "an ordinary line is a reading")
check(not translate.not_a_reading("") and not translate.not_a_reading(None), "an empty answer is no instruction")
# stage 3: the instruction keeps the OCR's reading, as an empty answer does
_lay3 = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": "A REAL LINE", "doubt": True},
                    {"id": 2, "bbox": [0, 0, 9, 9], "src": "ANOTHER LINE", "doubt": True}],
         "units": [{"id": 1, "blocks": [1], "src": "A REAL LINE"}, {"id": 2, "blocks": [2], "src": "ANOTHER LINE"}]}
_n3 = translate.apply_reread(_lay3, {1: r"$\text{Copy the text of every block:1.}$", 2: "A CLEAN READING"}, "en")
check(_lay3["units"][0]["src"] == "A REAL LINE" and _lay3["blocks"][0]["src"] == "A REAL LINE" and not _lay3["blocks"][0].get("src_ocr"),
      f"stage 3: an instruction-shaped answer keeps the OCR's reading ({_lay3['units'][0]['src']!r})")
check(_lay3["units"][1]["src"] == "A CLEAN READING", "stage 3: an ordinary answer is applied as before")
# stage 2: the block stays empty, so its unit starts as "keep original"
_lay2 = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": ""}, {"id": 2, "bbox": [0, 0, 9, 9], "src": ""}],
         "units": [{"id": 1, "blocks": [1], "src": ""}, {"id": 2, "blocks": [2], "src": ""}], "ocr_pending": True}
translate.apply_reading(_lay2, {1: "Copy the text of every block: 1.", 2: "A REAL READING"}, "en")
check(_lay2["blocks"][0]["src"] == "" and _lay2["units"][0]["src"] == "",
      "stage 2: an instruction-shaped answer leaves the block empty, so its unit has no text to translate")
check(_lay2["blocks"][1]["src"] == "A REAL READING" and _lay2["units"][1]["src"] == "A REAL READING",
      "stage 2: an ordinary answer is applied as before")

# ---- the second reading of doubtful blocks
lay = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": "WELLBAKF", "doubt": True}, {"id": 2, "bbox": [0, 0, 9, 9], "src": "ic", "doubt": True},
                  {"id": 3, "bbox": [0, 0, 9, 9], "src": "GOOD LINE"}, {"id": 4, "bbox": [0, 0, 9, 9], "src": "KEPT AS READ", "doubt": True},
                  {"id": 5, "bbox": [0, 0, 9, 9], "src": "NO ANSWER", "doubt": True}],
       "units": [{"id": 1, "blocks": [1, 3], "src": "WELLBAKF GOOD LINE"}, {"id": 2, "blocks": [2], "src": "ic"},
                 {"id": 3, "blocks": [4], "src": "KEPT AS READ"}, {"id": 4, "blocks": [5], "src": "NO ANSWER"}]}
check([b["id"] for b in translate.doubt_blocks(lay)] == [1, 2, 4, 5], "doubt_blocks: the marked ones")
n = translate.apply_reread(lay, {1: "WE'LL BAKE\nA PIE", 2: "", 4: ""}, "en")
check(n == 2 and lay["units"][0]["src"] == "WE'LL BAKE A PIE GOOD LINE" and lay["blocks"][0]["src_ocr"] == "WELLBAKF",
      "apply_reread: the model's text replaces the OCR's (kept as src_ocr), line breaks joined")
check(lay["units"][1]["src"] == "" and lay["units"][1]["low"] is True and lay["blocks"][1]["src_ocr"] == "ic",
      "apply_reread: stray letters the model does not see as lettering = an empty piece, kept as it is")
check(lay["units"][2]["src"] == "KEPT AS READ" and lay["units"][3]["src"] == "NO ANSWER" and not lay["units"][2].get("low")
      and not translate.doubt_blocks(lay) and all(b.get("reread") for b in lay["blocks"] if b["id"] != 3),
      "apply_reread: an empty or missing answer keeps a real OCR reading; every mark is cleared")
two = {"blocks": [{"id": 1, "bbox": [60, 64, 234, 123], "src": "TOH EO THE", "doubt": True}, {"id": 2, "bbox": [62, 96, 241, 123], "src": "KITTEN GO?..."},
                  {"id": 3, "bbox": [60, 200, 234, 259], "src": "TOH EO THE", "doubt": True}, {"id": 4, "bbox": [62, 232, 241, 259], "src": "KITTEN GO?..."},
                  {"id": 5, "bbox": [300, 64, 474, 123], "src": "WHERF", "doubt": True}, {"id": 6, "bbox": [300, 130, 474, 160], "src": "DID THE KITTEN GO"}],
       "units": [{"id": 1, "blocks": [1, 2], "src": "TOH EO THE KITTEN GO?..."}, {"id": 2, "blocks": [3, 4], "src": "TOH EO THE KITTEN GO?..."},
                 {"id": 3, "blocks": [5, 6], "src": "WHERF DID THE KITTEN GO"}]}
translate.apply_reread(two, {1: "WHERE DID THE KITTEN GO?...", 3: "WHERE DID THE", 5: "WHERE DID THE KITTEN GO"}, "en")
check(two["units"][0]["src"] == "WHERE DID THE KITTEN GO?..." and two["blocks"][1]["src"] == "" and two["blocks"][1]["src_ocr"] == "KITTEN GO?...",
      f"apply_reread: the big box read again holds its inner box's line: the line stands in the piece once ({two['units'][0]['src']!r})")
check(two["units"][1]["src"] == "WHERE DID THE KITTEN GO?..." and two["blocks"][3]["src"] == "KITTEN GO?...",
      "apply_reread: a big box read again as its first line only keeps the inner box's line")
check(two["units"][2]["src"] == "WHERE DID THE KITTEN GO DID THE KITTEN GO" and two["blocks"][5]["src"] == "DID THE KITTEN GO",
      "apply_reread: a block beside the one read again (not inside it) is left alone")
# a short last line whose word also stands in line 1: kept when the big box was read again as line 1 only
short = {"blocks": [{"id": 1, "bbox": [60, 64, 234, 123], "src": "IF Y0U WANT 1T", "doubt": True}, {"id": 2, "bbox": [62, 96, 241, 123], "src": "IT"},
                    {"id": 3, "bbox": [60, 200, 234, 259], "src": "IF Y0U WANT 1T", "doubt": True}, {"id": 4, "bbox": [62, 232, 241, 259], "src": "IT"}],
         "units": [{"id": 1, "blocks": [1, 2], "src": "IF Y0U WANT 1T IT"}, {"id": 2, "blocks": [3, 4], "src": "IF Y0U WANT 1T IT"}]}
translate.apply_reread(short, {1: "IF YOU WANT IT THAT BADLY THEN TAKE", 3: "IF YOU WANT IT THAT BADLY THEN TAKE IT"}, "en")
check(short["units"][0]["src"] == "IF YOU WANT IT THAT BADLY THEN TAKE IT" and short["blocks"][1]["src"] == "IT",
      f"apply_reread: a big box read again as line 1 only keeps a short last line whose word stands in line 1 ({short['units'][0]['src']!r})")
check(short["units"][1]["src"] == "IF YOU WANT IT THAT BADLY THEN TAKE IT" and short["blocks"][3]["src"] == "",
      f"apply_reread: a big box read again with both lines holds the short last line: it stands in the piece once ({short['units'][1]['src']!r})")
wk ={"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": "오늘시잔예서샀어", "doubt": True, "found": True, "weak": True},
                 {"id": 2, "bbox": [0, 0, 9, 9], "src": "까까", "doubt": True, "found": True, "weak": True},
                 {"id": 3, "bbox": [0, 0, 9, 9], "src": "남은것", "doubt": True, "found": True, "weak": True}],
      "units": [{"id": 1, "blocks": [1], "src": "오늘시잔예서샀어", "low": True, "low_weak": True},
                {"id": 2, "blocks": [2], "src": "까까", "low": True, "low_weak": True},
                {"id": 3, "blocks": [3], "src": "남은것", "low": True, "low_weak": True}]}
translate.apply_reread(wk, {1: "오늘 시장에서 사왔다구요~", 2: ""}, "ko")
check(wk["units"][0]["src"] == "오늘 시장에서 사왔다구요~" and wk["units"][0]["low"] is False and "weak" not in wk["blocks"][0],
      "apply_reread: a weak find the model reads as lettering becomes a normal piece")
check(wk["units"][1]["src"] == "" and wk["units"][1]["low"] is True and wk["units"][2]["low"] is True and wk["blocks"][2].get("weak"),
      "apply_reread: a weak find the model sees nothing in is emptied; one without an answer stays unsure")
lw = {"blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "src": "H", "doubt": True}, {"id": 2, "bbox": [0, 0, 9, 9], "src": "ic", "doubt": True},
                 {"id": 3, "bbox": [0, 0, 9, 9], "src": "OLD SIGN", "doubt": True}],
      "units": [{"id": 1, "blocks": [1], "src": "H", "low": True}, {"id": 2, "blocks": [2], "src": "ic", "low": True},
                {"id": 3, "blocks": [3], "src": "OLD SIGN", "low": True}]}
translate.apply_reread(lw, {1: "STOP RIGHT THERE, PAL! NOBODY LEAVES!", 2: "", 3: ""}, "en")
check(lw["units"][0]["low"] is False and lw["units"][0]["src"].startswith("STOP RIGHT"),
      "apply_reread: an unsure piece whose second reading gave a whole line is translated, not kept as drawn")
check(lw["units"][1]["low"] is True and lw["units"][2]["low"] is True,
      "apply_reread: no line from the second reading (a bit of drawing, no answer) stays unsure")
ls = {"blocks": [{"id": i, "bbox": [0, 0, 9, 9], "src": "x", "doubt": True} for i in (1, 2, 3, 4)],
      "units": [{"id": 1, "blocks": [1], "src": "x", "low": True, "low_score": True},
                {"id": 2, "blocks": [2], "src": "x", "low": True, "low_score": True},
                {"id": 3, "blocks": [3], "src": "x", "low": True, "keep_why": "logo"},
                {"id": 4, "blocks": [4], "src": "x", "low": True, "low_score": True}]}
translate.apply_reread(ls, {1: "WATCH OUT BELOW", 2: "12", 3: "THE MIGHTY LEAGUE", 4: "OKAY THEN"}, "en")
check([u["low"] for u in ls["units"]] == [False, True, True, False],
      "apply_reread: a piece unsure for its layout score is lifted only by a reading that proves lettering; a logo stays kept")
check(translate.piece_kind({"kind": "text", "bubble": 2, "caption": True}) == "caption"
      and translate.piece_kind({"kind": "text", "bubble": 2}) == "bubble" and translate.piece_kind({"kind": "sfx", "caption": True}) == "sfx",
      "piece_kind: a narration box the reader marked caption is sent as a caption")
sp_lay = {"units": [{"id": 1, "kind": "sfx", "src": "빨리열어!"}, {"id": 2, "kind": "sfx", "src": "쾅쾅!"}, {"id": 3, "kind": "text", "src": "열어!"}]}
check(translate.speech_units(sp_lay, "ko") == 1 and [u["kind"] for u in sp_lay["units"]] == ["text", "sfx", "text"]
      and sp_lay["units"][0].get("was_sfx"), "speech_units: a shout found as a sound effect becomes a text piece")
msgs, ids = translate.read_messages("en", pp, [{"id": 7, "bbox": [10, 10, 200, 120], "src": "WEL\"LBAKF"}], 1600, 2400, hints=True,
                                    make=MAKE)
check(ids == [7] and any(p.get("text") == 'Block 7 (the OCR read: "WEL\\"LBAKF"):' for p in msgs[1]["content"] if p["type"] == "text")
      and "what an OCR program read" in msgs[0]["content"], "read_messages(hints): each block comes with the OCR's reading")
msgs, ids = translate.read_messages("ko", pp, [{"id": 3, "bbox": [10, 10, 200, 120], "src": "OHOIL"},
                                               {"id": 4, "bbox": [10, 200, 200, 320], "src": "저는 토리"},
                                               {"id": 5, "bbox": [10, 400, 200, 520], "src": "TV 봤어?"}], 1600, 2400, hints=True,
                                    make=MAKE)
labels = [p["text"] for p in msgs[1]["content"] if p["type"] == "text"]
check("Block 3:" in labels and 'Block 4 (the OCR read: "저는 토리"):' in labels and 'Block 5 (the OCR read: "TV 봤어?"):' in labels,
      "read_messages(hints): a reading in the wrong script (a Korean name read as Latin letters) is no hint")
check(translate.hint_fits("かえる", "ja") and not translate.hint_fits("ABC", "ja") and translate.hint_fits("HELLO", "en")
      and not translate.hint_fits("...", "ko") and not translate.hint_fits("안녕", "en"),
      "hint_fits: the source's own script, at least as many letters as the other script")


# ---------------------------------------------------------------- the rework: hint_fits and the glossary by the source's script
# a right Cyrillic / Han reading earns its reread hint; a Latin garble of it does not
check(translate.hint_fits("Дорога длинная", "ru") and not translate.hint_fits("Doroga dlinnaya", "ru"),
      "hint_fits: a Russian reading in Cyrillic is a hint, a Latin garble of it is not")
check(translate.hint_fits("我们走吧", "zh-hans") and not translate.hint_fits("wo men zou ba", "zh-hans")
      and translate.hint_fits("我們走吧", "zh-hant"), "hint_fits: a Chinese reading in Han characters is a hint")
check(translate.hint_fits("El camino", "es") and translate.hint_fits("O caminho", "pt")
      and translate.hint_fits("Der Weg", "de"), "hint_fits: a Latin-script source's reading is a hint")
# the glossary's no-space rule now follows the source's joiner: Chinese joins like Japanese and Korean, Latin does not
# 当番 ("duty", the compound's head) is printed on the page but the compound 掃除当番 is not: the compound stays out, the
# way a Japanese page drops it, while a spaced source (here en) sends it along — the same rule, chosen by the joiner
check(translate.page_glossary({"掃除当番": "cleaning duty", "田中": "Tanaka"}, [{"src": "当番は田中です"}], "zh-hans")
      == {"田中": "Tanaka"}, "page_glossary: a Chinese page keeps the no-space rule (joiner '')")
check(translate.page_glossary({"掃除当番": "cleaning duty", "田中": "Tanaka"}, [{"src": "当番は田中です"}], "en")
      == {"掃除当番": "cleaning duty", "田中": "Tanaka"}, "page_glossary: a spaced source (en) keeps the compound")
check(translate.page_glossary({"road": "camino", "sky": "cielo"}, [{"src": "The road"}], "en") == {"road": "camino", "sky": "cielo"},
      "page_glossary: a spaced source (en) sends every entry along")
check(translate.page_glossary({"camino": "caminho", "cielo": "céu"}, [{"src": "El camino"}], "es")
      == {"camino": "caminho", "cielo": "céu"}, "page_glossary: Spanish (spaced) sends every entry along")
# describe() says whether the source has honorific suffixes, so the page can hide the select
d = langs.describe()
check(d["langs"]["es"]["source"]["honorifics"] is False and d["langs"]["ru"]["source"]["honorifics"] is False
      and d["langs"]["zh-hant"]["source"]["honorifics"] is False and d["langs"]["ja"]["source"]["honorifics"] is True
      and d["langs"]["ko"]["source"]["honorifics"] is True and d["langs"]["en"]["source"]["honorifics"] is True,
      "describe(): each source's honorifics flag (true for en / ja / ko only)")
check.done()
check.done()

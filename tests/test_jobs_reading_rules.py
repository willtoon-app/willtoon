# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.py with the reader's and the translator's page rules, with the stand-ins: a names entry the project's earlier
pages mostly render otherwise is not stored; a line that leaves out a glossary name the piece prints is asked again;
"repeated" marks only pieces whose boxes touch (the same words drawn twice apart are no reading read twice); a piece off
balloons found as text that reads like one of the page's sound effects becomes one (same_sounds), not a balloon's line,
a line that reads like speech, a sign's name or a single letter, nor a short line lettered like the dialogue or much
smaller than the drawn sound (all nine source languages); the reader's settle_repeats runs before the erase, and a piece it keeps as drawn (keep_why) is neither erased nor lettered,
also when the translation would letter an unsure sound effect. Made-up pages and lines; no model, no GPU.
Usage: <python> tests/test_jobs_reading_rules.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import PIECES_HEAD, Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import checks  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import detect  # noqa: E402

check = Check()
root = tmp_root("jobs_rules_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def pieces(msgs):
    """The pieces a page request sends (id, text)."""
    for m in reversed(msgs):
        if m.get("role") != "user":
            continue
        parts = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        for p in parts:
            t = p.get("text", "") if p.get("type") == "text" else ""
            if PIECES_HEAD in t:
                return [json.loads(x) for x in t.split(PIECES_HEAD, 1)[1].splitlines() if x.strip()]
    return []


# ---- names: the earlier pages decide; a left-out name is asked again
jid = jobs.create("Made-up names", [], [("1.png", page_png()), ("2.png", page_png())], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.read(jid)["state"] == "done", 60), "a two-page project runs to done")
for p, srcs in (("001", ["タロウが来た", "タロウはどこ", "雨が降る"]), ("002", ["タロウ、待て", "どこへ行く", "雨だ"])):
    lay = rj(jobs.path(jid, "layout", p + ".json"))
    for u, s in zip(lay["units"], srcs):
        u["src"] = s
    wj(jobs.path(jid, "layout", p + ".json"), lay)
wj(jobs.path(jid, "trans", "001.json"), {"units": {"1": {"src": "タロウが来た", "tr": "Taro is here"},
                                                  "2": {"src": "タロウはどこ", "tr": "Where is Taro?"},
                                                  "3": {"src": "雨が降る", "tr": "It rains."}}, "names": {}})
calls = []


def chat_jiro(jid_, msgs, max_tokens=2000, schema=None, name="comic_page", temperature=0.3):
    calls.append(temperature)
    lines = {"タロウ、待て": "Wait, Jiro!", "どこへ行く": "Where are you going?", "雨だ": "It is raining."}
    return json.dumps({"lines": [{"id": x["id"], "text": lines.get(x["text"], "Hm.")} for x in pieces(msgs)],
                       "names": [{"src": "タロウ", "tr": "Jiro"}]}, ensure_ascii=False)


jobs.chat = chat_jiro
job = jobs.read(jid)
job["glossary"] = {}
jobs._write(jid, job)
jobs._translate(jid, ["002"])
check("タロウ" not in (jobs.read(jid).get("glossary") or {}),
      f"a names entry the earlier page rendered otherwise twice is not stored ({jobs.read(jid).get('glossary')})")
trans1 = rj(jobs.path(jid, "trans", "001.json"))
os.remove(jobs.path(jid, "trans", "001.json"))   # an earlier page with no lines says nothing
jobs._translate(jid, ["002"])
g = jobs.read(jid).get("glossary") or {}
check(g.get("タロウ") == "Jiro", f"… when no earlier page renders it otherwise it is stored ({g})")
wj(jobs.path(jid, "trans", "001.json"), trans1)

calls.clear()
answers = iter(["Wait!", "Wait, Taro!"])


def chat_left_out(jid_, msgs, max_tokens=2000, schema=None, name="comic_page", temperature=0.3):
    calls.append(temperature)
    ps = pieces(msgs)
    lines = []
    for x in ps:
        if x["text"] == "タロウ、待て":
            lines.append({"id": x["id"], "text": next(answers, "Wait, Taro!")})
        else:
            lines.append({"id": x["id"], "text": {"どこへ行く": "Where are you going?", "雨だ": "It is raining."}.get(x["text"], "Hm.")})
    return json.dumps({"lines": lines, "names": []}, ensure_ascii=False)


jobs.chat = chat_left_out
job = jobs.read(jid)
job["glossary"] = {"タロウ": "Taro"}
jobs._write(jid, job)
jobs._translate(jid, ["002"])
tr2 = rj(jobs.path(jid, "trans", "002.json"))["units"]
check(not checks.hard(checks.line_faults("タロウ、待て", "Wait!", "ja", "en")), "(without the glossary that line passes the checks)")
check(len(calls) == 2 and calls[1] == 0.6 and tr2["1"]["tr"] == "Wait, Taro!",
      f"a line that leaves out the glossary name is asked once more; the line with the name is kept ({calls}, {tr2['1']['tr']!r})")
del jobs.chat   # the instance's own again (the stand-in server)

# ---- "repeated": only pieces whose boxes touch
same = "THE BIG BLUE HOUSE ON THE HILL"
apart = {"units": [{"id": 1, "src": same, "bbox": [10, 10, 200, 60]}, {"id": 2, "src": same, "bbox": [10, 600, 200, 650]}]}
near = {"units": [{"id": 1, "src": same, "bbox": [10, 10, 200, 60]}, {"id": 2, "src": same, "bbox": [10, 62, 200, 112]}]}
check(jobs_mod.mark_repeated(apart) == 0 and not any("repeated" in u for u in apart["units"]),
      "the same words drawn twice far apart (a sound, a title): not marked repeated")
check(jobs_mod.mark_repeated(near) == 2 and near["units"][0]["repeated"] == [2] and near["units"][1]["repeated"] == [1],
      "a reading read twice in one place (boxes touching): marked repeated")
check(jobs_mod._boxes_touch([0, 0, 10, 10], None) and not jobs_mod._boxes_touch([0, 0, 10, 10], [0, 20, 10, 30]),
      "_boxes_touch: a missing box counts as touching (as before); a gap of a box height does not")
# a big sign kept as drawn and its name again on two small plates under it, a box height away (made-up boxes): the plates
# are lettered next to the kept sign, so all three are marked; the plates, side by side and apart, not with each other
name = "MOONLIGHT NOODLES"


def sign_page(**kw):
    us = [{"id": 1, "src": name, "bbox": [60, 200, 600, 420], "bubble": None, "kind": "sfx"},
          {"id": 2, "src": name, "bbox": [210, 437, 256, 453], "bubble": None, "kind": "text"},
          {"id": 3, "src": name, "bbox": [300, 428, 346, 444], "bubble": None, "kind": "text"}]
    for u in us:
        u.update(kw)
    return {"units": us}


plates = sign_page()
check(jobs_mod.mark_repeated(plates) == 3 and [u.get("repeated") for u in plates["units"]] == [[2, 3], [1], [1]],
      f"one sign's words on two small plates a box height under it: marked repeated ({[u.get('repeated') for u in plates['units']]})")
check(jobs_mod._boxes_touch([60, 200, 600, 420], [210, 437, 256, 453], jobs_mod.REPEAT_STACK)
      and not jobs_mod._boxes_touch([60, 200, 600, 420], [210, 437, 256, 453])
      and not jobs_mod._boxes_touch([60, 200, 600, 420], [210, 460, 256, 476], jobs_mod.REPEAT_STACK)
      and not jobs_mod._boxes_touch([60, 200, 600, 420], [590, 437, 636, 453], jobs_mod.REPEAT_STACK),
      "_boxes_touch with a stack reach: right under, up to 1.5 box heights; not further down, not off to the side")
balloons = sign_page(bubble=0)
sounds = sign_page(kind="sfx")
check(jobs_mod.mark_repeated(balloons) == 0 and jobs_mod.mark_repeated(sounds) == 0,
      "two balloons one above the other with the same shout, or a sound drawn twice: not marked for lying near")
check(detect.same_sounds(sign_page(), "en") == 0, "same_sounds: a sign's name on plates under the kept sign stays a line "
      "(longer than one sound word)")

# ---- same_sounds: one sound, one kind on a page (the same sound drawn twice, one boxed as a sound effect, one found as
# text, showed both ways: kept as drawn and lettered)


def off(i, src, kind="text", **kw):
    return {"id": i, "src": src, "kind": kind, "bubble": None, "bbox": [10, 40 * i, 90, 40 * i + 30], **kw}


page = {"units": [off(1, "THUD", "sfx"), off(2, "Thud."), off(3, "THUD THUD THUD"), off(4, "THUD", bubble=0),
                  off(5, "THUD", was_sfx=True), off(6, "THUD", keep_why="logo"), off(7, "THUD AGAIN"),
                  off(8, "HELP ME", "sfx"), off(9, "HELP ME!"), off(10, "A", "sfx"), off(11, "A")]}
n = detect.same_sounds(page, "en")
kinds = {u["id"]: u["kind"] for u in page["units"]}
check(n == 2 and kinds[2] == "sfx" and kinds[3] == "sfx",
      f"same_sounds: a piece off balloons that reads like the page's sound effect (also with its syllable repeated) "
      f"becomes one ({n}, {kinds})")
check(all(kinds[i] == "text" for i in (4, 5, 6, 7, 9, 11)),
      f"same_sounds: not a balloon's line, a line read as speech from a sound effect, a kept piece, a longer line, one "
      f"that reads like speech, or a single letter ({kinds})")
check(detect.same_sounds(page, "en") == 0, "same_sounds: nothing changes the second time")
ko = {"units": [off(1, "쾅", "sfx"), off(2, "쾅쾅", low=True, low_score=True), off(3, "쾅쾅", bubble=0)]}
check(detect.same_sounds(ko, "ko") == 1 and ko["units"][1]["kind"] == "sfx" and ko["units"][1]["low"] is False
      and ko["units"][2]["kind"] == "text",
      f"same_sounds (ko): the sound drawn again is a sound effect, not an unsure piece; the balloon's stays ({ko['units']})")

# the lettering decides too: a short line under or beside a drawn sound of the same reading, in the nine source languages
# (made-up words; each box holds its reading in letters of the given size, as detect._letter_px measures them)
def lettered(i, text, size, lang, kind="text", bubble=None, y=0):
    w = detect.langs.text_em(text, lang) * size
    return {"id": i, "src": text, "kind": kind, "bubble": bubble, "bbox": [10.0, float(y), 10.0 + w, y + 1.25 * size]}


SAID = {"en": "Where are you going now?", "ja": "どこへ行くの？", "ko": "어디 가는 거야?", "es": "¿Adónde vas ahora?",
        "pt": "Aonde você vai agora?", "de": "Wohin gehst du jetzt?", "ru": "Куда ты идёшь?", "zh-hans": "你要去哪里？",
        "zh-hant": "你要去哪裡？"}
TALK = 24.0   # the dialogue's letters (px)


def sound_page(lang, sound, sound_px, piece, piece_px, talk=True):
    """A drawn sound and a piece off balloons with its reading; with talk, a balloon of dialogue in TALK px letters."""
    us = [lettered(2, sound, sound_px, lang, "sfx", y=200), lettered(3, piece, piece_px, lang, y=600)]
    blocks = []
    if talk:
        b = lettered(1, SAID[lang], TALK, lang, bubble=0, y=40)
        blocks = [{"id": 1, "kind": "text", "bbox": b["bbox"], "bubble": 0, "vertical": False, "src": SAID[lang]}]
        us.insert(0, dict(b, blocks=[1]))
    return {"units": us, "blocks": blocks}


def turned(lang, sound, sound_px, piece, piece_px, talk=True):
    lay = sound_page(lang, sound, sound_px, piece, piece_px, talk)
    n = detect.same_sounds(lay, lang)
    kinds = [u["kind"] for u in lay["units"]]
    return n == 1 and kinds[-1] == "sfx" and (not talk or kinds[0] == "text")


# (language, the drawn sound, a short line with the same reading)
LINES = [("en", "STOP!", "Stop!"), ("en", "NO!", "No, no, no..."), ("en", "HA HA", "Ha ha."), ("en", "RUN", "RUN!"),
         ("en", "WAIT", "Wait, wait!"), ("ja", "あ", "ああ"), ("ja", "ほら", "ほら"), ("ko", "아", "아아"),
         ("ko", "야", "야야!"), ("es", "NO", "¡No, no!"), ("es", "VEN", "¡Ven!"), ("pt", "NÃO", "Não, não!"),
         ("de", "NEIN", "Nein!"), ("ru", "СТОЙ", "Стой!"), ("zh-hans", "走", "走走"), ("zh-hant", "走", "走走")]
# (language, the drawn sound, the same sound drawn again)
TWINS = [("en", "BANG", "BANG BANG"), ("ja", "ドン", "ドンドン"), ("ko", "쾅", "쾅쾅"), ("es", "PUM", "¡PUM!"),
         ("pt", "POW", "POW POW"), ("de", "BUMM", "BUMM!"), ("ru", "БАХ", "БАХ БАХ"), ("zh-hans", "砰", "砰砰"),
         ("zh-hant", "砰", "砰砰")]
bad = [(lang, line) for lang, s, line in LINES if turned(lang, s, 3 * TALK, line, TALK)]
check(not bad, f"same_sounds: a short line lettered like the dialogue beside a drawn sound of its reading stays a line, "
               f"in all nine languages (turned: {bad})")
bad = [(lang, line) for lang, s, line in LINES if turned(lang, s, 4 * TALK, line, 1.6 * TALK)]
check(not bad, f"same_sounds: a shout lettered bigger than the dialogue beside a drawn sound more than twice its size "
               f"stays a line ({bad})")
bad = [(lang, line) for lang, s, line in LINES if turned(lang, s, 3 * TALK, line, TALK, talk=False)]
check(not bad, f"same_sounds: on a page without balloon text, a line in letters a third of the drawn sound's stays a "
               f"line ({bad})")
bad = [(lang, line) for lang, s, line in LINES if turned(lang, s, 3 * TALK, line, 1.4 * TALK)]
check(not bad, f"same_sounds: a line in letters just under SOUND_BIG x the dialogue stays a line ({bad})")
miss = [(lang, twin, sp, tp, talk) for lang, s, twin in TWINS
        for sp, tp, talk in ((3 * TALK, 2.5 * TALK, True), (3 * TALK, 1.6 * TALK, True), (2 * TALK, 2 * TALK, False),
                             (3 * TALK, 1.6 * TALK, False))
        if not turned(lang, s, sp, twin, tp, talk)]
check(not miss, f"same_sounds: the same sound drawn again (bigger than the dialogue, at least half the sound's size) still "
                f"becomes a sound effect, in all nine languages, with or without balloon text on the page ({miss})")
check(not turned("en", "BANG", 3 * TALK, "BANG BANG", 1.4 * TALK)
      and not turned("en", "BANG", 4 * TALK, "BANG", 1.9 * TALK, talk=False),
      "same_sounds: the limits — a twin lettered under SOUND_BIG x the dialogue, or under SAME_SIZE x the sound, stays "
      "as found (shown both ways rather than a line lost)")
# no balloon text on the page: the floor is SOUND_WIDE of the page's width (as drawn_sound's), not 0, so a line drawn
# half the sound's size stays a line (it turned: only SAME_SIZE x the sound applied)
def sized_untalked_sound(page_w, sound_px, piece_px):
    lay = {"w": page_w, "units": [lettered(2, "NO!", sound_px, "en", "sfx", y=200),
                                   lettered(3, "No, no, no...", piece_px, "en", y=600)]}
    return detect.same_sounds(lay, "en") == 1 and lay["units"][1]["kind"] == "sfx"


big = 4 * TALK
check(not sized_untalked_sound(800, big, 0.5 * big) and not sized_untalked_sound(1600, big, 0.94 * big)
      and sized_untalked_sound(800, big, 0.6 * big) and sized_untalked_sound(1600, big, 1.2 * big),
      "same_sounds: on a page without balloon text a line half the sound's size stays a line (the page-width floor; it "
      "turned), a line near the sound's size still turns")
nob = {"units": [dict(off(1, "BANG", "sfx"), bbox=None), off(2, "BANG BANG")]}
check(detect.same_sounds(nob, "en") == 0 and nob["units"][1]["kind"] == "text",
      "same_sounds: a sound without a box gives no size to compare with: the piece stays as found")
jsrc = open(jobs_mod.__file__, encoding="utf-8").read()
check(jsrc.index("translate.speech_units(lay, src)") < jsrc.index("_detect.same_sounds(lay, src)")
      < jsrc.index('self._gpu_stage(jid, "inpaint", todo'),
      "same_sounds runs with the final marks, after speech_units and before the erase")

# ---- the reader's settle_repeats runs before the erase; pieces it keeps (keep_why) are neither erased nor lettered
seen = []
real_settle = detect.settle_repeats


def settle(lay, src):
    seen.append((lay.get("page"), src))
    for u in lay["units"]:
        if u["id"] == 2:   # a copy left without text
            u["src"], u["low"], u["keep_why"] = "", True, "repeated"
        if u["id"] == 3:   # an unsure sound effect read only in part (the translation would letter it with 🔊 on)
            u["low"], u["keep_why"] = True, "partial"
    return 2


detect.settle_repeats = settle
try:
    j2 = jobs.create("Made-up kept", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "sfx": True})
    check(wait_for(lambda: jobs.read(j2)["state"] == "done", 60), "a project with kept pieces runs to done")
finally:
    detect.settle_repeats = real_settle
lay = rj(jobs.path(j2, "layout", "001.json"))
tr = rj(jobs.path(j2, "trans", "001.json"))["units"]
fit = rj(jobs.path(j2, "out", "001_fit.json"))
c = [x["cmd"] for x in worker_log(jobs.path(j2))]
check(seen == [("001", "ja")] and c.index("inpaint") > c.index("detect") and {u["id"]: u.get("keep_why") for u in lay["units"]}
      == {1: None, 2: "repeated", 3: "partial"}, f"settle_repeats ran on the final reading before the erase, its marks saved ({seen})")
check("2" not in tr and tr["3"]["keep"] is True and "1" in fit and "2" not in fit and "3" not in fit,
      f"the copy is not translated; the partial sound effect stays kept; only piece 1 is lettered ({sorted(fit)})")

jobs.shutdown()
fake.stop()
check.done()

# SPDX-License-Identifier: AGPL-3.0-only
"""🈯 The question on a wrong page language: what the balloons say (transapp/page_lang.py), the look beside the reading
(worker/lang_look.py), the project that waits for its answer, and the answer (Jobs.answer_lang, POST .../resume with src).
With the stand-ins (tests/fake_worker, tests/fake_llm): no model, no GPU.
Usage: <python> tests/test_ask_language.py"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import page_lang as pl  # noqa: E402
from transapp import who as who_mod  # noqa: E402
from transapp import projfile  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.headless import Session  # noqa: E402
from transapp.jobs import Jobs, LangAsked  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import lang_look  # noqa: E402

check = Check()

# ---- what one balloon says
JA, KO, EN, RU = "ちょっと待って", "잠깐만 기다려", "WAIT FOR ME, I AM NOT READY YET", "Подожди меня, я ещё не готов"
wide, hang, cyr = (lambda t, s=0.95: {"wide": (t, s)}), (lambda t, s=0.95: {"hang": (t, s)}), (lambda t, s=0.95: {"cyr": (t, s)})
check(pl.voice(wide(JA)) == "kana" and pl.voice(hang(KO)) == "hang" and pl.voice(wide(EN)) == "lat" and pl.voice(cyr(RU)) == "cyr",
      "a balloon's script by the reader that knows it")
check(pl.voice(wide("OK!?")) == "" and pl.voice(wide("えっ")) == "", "fewer than four letters say nothing")
check(pl.voice(wide(JA, 0.3)) == "" and pl.voice(hang(KO, 0.5)) == "", "an unsure reading says nothing")
check(pl.voice({**wide(JA, 0.9), **hang(KO, 0.9)}) == "", "two readers that are both sure: nobody is")
check(pl.voice({**wide(JA, 0.9), **hang("가나다라", 0.75)}) == "kana", "the surer of two")
check(pl.voice(wide("今日は学校に行く")) == "kana" and pl.voice(wide("我的咖啡还没喝完")) == "han", "kanji among kana is Japanese, Han alone is not")
check(pl.voiced(wide(EN)) == ("lat", EN) and pl.voiced({}) == ("", ""), "the text goes with the script")

# ---- what the pages say
ja3, ko3, en3 = [("kana", JA)] * 3, [("hang", KO)] * 3, [("lat", "WAIT FOR ME"), ("lat", "I DON'T KNOW WHAT THAT IS"), ("lat", "ARE YOU OK?")]
zs = [("han", "等一下我的咖啡还没喝完"), ("han", "你看见窗边的那个男孩了吗"), ("han", "这个主意太棒了")]
zt = [("han", "等一下我的咖啡還沒喝完"), ("han", "你看見窗邊的那個男孩了嗎"), ("han", "這個主意太棒了")]
for src, dst, said, want, what in (
        ("ko", "en", ja3, "ja", "Japanese pages, Korean chosen"), ("ja", "ko", en3, "en", "English pages, Japanese chosen"),
        ("ja", "en", ko3, "ko", "Korean pages, Japanese chosen"), ("en", "de", [("cyr", "Подожди, ты это видел?")] * 3, "ru", "Russian pages, English chosen"),
        ("ja", "ko", zs, "zh-hans", "Chinese (simplified) pages, Japanese chosen"), ("ko", "en", zt, "zh-hant", "Chinese (traditional) pages, Korean chosen"),
        ("ko", "en", ja3[:2], "", "two balloons are too few"), ("ko", "en", ja3 + ko3[:1], "", "one balloon in the chosen language: silent"),
        ("ko", "en", ko3, "", "the right language"), ("ko", "ja", ja3, "", "the language it is translated into: nothing to change to"),
        ("en", "ko", [("lat", "que no lo se donde esta ahora"), ("lat", "pero tu eres muy bien"), ("lat", "una cosa para mi")], "", "Spanish pages, English chosen: the same letters, silent"),
        ("ko", "ja", [("lat", "XQW ZRT PLK")] * 3, "", "letters of no language we know: silent"),
        ("ja", "ko", [("han", "山川草木")] * 3, "", "Chinese, but which one? silent"), ("ko", "en", [("", "")] * 9, "", "nothing sure")):
    got = pl.verdict(src, dst, said)
    check(got == want, f"{what}: {want or 'no question'} ({got!r})")
for lang, want, lines in (
        ("English with few of the commonest words", "en", ["Captain, someone broke into our storage room last night", "Three crates of medicine are gone",
                                                           "Nobody saw anything strange before the sunrise", "Then we search every ship leaving port today"]),
        ("Italian, full of è and ù", "it", ["Perché è già così tardi? Non è più qui", "È lì, più giù, è caduto", "Sì, è vero, però non c'è più tempo", "Che cos'è questo?"]),
        ("Swedish: no language of ours, not German", "", ["Jag måste gå härifrån före kvällen", "Där är nästan ingen kvar längre", "Är du säker på att dörren är låst?",
                                                          "Vänta, jag hör någon där nere"]),
        ("Finnish: not German", "", ["En tiedä mitä täällä tapahtuu", "Älä mene sinne yksin", "Tämä on viimeinen mahdollisuus", "Missä hän on nyt?"]),
        ("Turkish: not German", "", ["Bugün gökyüzü çok güzel görünüyor", "Gözlerini kapat ve düşün", "Köyün dışında büyük bir göl gördüm"])):
    got = pl.latin(lines)
    check(got == want, f"{lang}: {want or 'not named'} ({got!r})")


# ---- the look beside the reading
class Reader:
    asked = []   # (reader, balloon, turned), in the order they were read

    def __init__(self, texts, key="", turned=None):
        self.texts, self.key, self.turned = texts, key, turned   # turned: what it reads of a balloon that is turned for it

    def read(self, crops, detail=False, blocks=None):
        turns = [bool(b["vertical"]) for b in blocks]
        Reader.asked += [(self.key, c.name, v) for c, v in zip(crops, turns)]
        texts = [((self.turned if v and self.turned is not None else self.texts).get(c.name, "")) for c, v in zip(crops, turns)]
        return [(t, {"kept": [(t, 0.95, None)] if t else []}) for t in texts]


class Broken:
    def read(self, crops, detail=False, blocks=None):
        raise ValueError("a fault of the small reader")


class Crop:
    def __init__(self, name, size=(100, 60)):
        self.name, self.size = name, size


def look(src, engine, texts, names=("001", "002")):
    os.environ["TRANSAPP_LANG_LOOK"] = json.dumps(list(names))
    lk = lang_look.Look(src, engine, "/nowhere")
    lk.readers = {k: Reader(texts, k) for k in ("wide", "hang", "cyr")}
    Reader.asked = []
    return lk


def block(cls="text", bubble=0, side=50):
    return {"cls": cls, "bubble": bubble, "bbox": [0, 0, side, side]}


det = lambda *ts: [(t, {"kept": [(t, 0.95, None)] if t else []}) for t in ts]   # noqa: E731
lk = look("ko", "paddle-ko", {"a": JA, "b": JA})
check(lk.page("001", [block(), block()], [Crop("a"), Crop("b")], det(KO, "")) == {"page": "001", "own": True} and Reader.asked == [],
      "the project's own reader is sure of a balloon: the look ends, no other reader is asked")
check(lk.page("002", [block()], [Crop("a")], det("")) is None, "… for the pages after it too")
lk = look("ko", "paddle-ko", {"a": JA, "b": "SALE", "c": JA})
got = lk.page("001", [block(), block(bubble=None), block(cls="sfx")], [Crop("a"), Crop("b"), Crop("c")], det("", "", ""))
check(got == {"page": "001", "said": [["kana", JA]]}, f"only speech balloons count, not a sign or a sound effect ({got})")
check(lk.page("003", [block()], [Crop("a")], det("")) is None, "a page that was not asked for")
lk, bs = look("ja", "manga-ocr", {"a": EN, "b": "SALE TODAY", "c": EN}), [block(bubble=None), block(bubble=None), block(cls="sfx", bubble=None)]
got = lk.page("001", bs, [Crop("a"), Crop("b"), Crop("c")], None, lambda: [bs[0], bs[2]])
check(got == {"page": "001", "said": [["lat", EN]]}, f"a text in a box of paper counts as a balloon, a sign beside it or a sound effect does not ({got})")


class Unsure(Reader):
    """A reader that is just sure enough to be counted."""
    def read(self, crops, detail=False, blocks=None):
        return [(t, {"kept": [(k[0], 0.65, None) for k in d["kept"]]}) for t, d in super().read(crops, detail, blocks)]


lk = look("ja", "manga-ocr", {})
lk.readers.update(wide=Unsure({"a": JA}, "wide"), hang=Reader({"a": KO}, "hang"))
got = lk.page("001", [block()], [Crop("a")])
check(got == {"page": "001", "said": [["hang", KO]]}, f"the kana reader alone, not very sure of a Korean balloon: the others are asked, and it is Korean ({got})")
lk = look("ja", "manga-ocr", {})
lk.readers.update(wide=Unsure({"a": JA}, "wide"), hang=Reader({}, "hang"), cyr=Reader({}, "cyr"))
check(lk.page("001", [block()], [Crop("a")]) == {"page": "001", "own": True}, "… and when they find nothing there, it is Japanese")


def no_boxes():
    raise ValueError("a fault of the search")


check(look("ja", "manga-ocr", {}).page("001", [block()], [Crop("a")], None, no_boxes) == {"page": "001", "off": "ValueError"},
      "a fault in the search for such boxes: the look is over, the reading goes on")
lk = look("ja", "manga-ocr", {"a": EN})
check(lk.page("001", [block()], [Crop("a")]) == {"page": "001", "said": [["lat", EN]]} and {k for k, _, _ in Reader.asked} == {"wide", "hang", "cyr"},
      "Japanese chosen, whose own reader writes Japanese for any picture: the small readers look")
lk = look("ja", "manga-ocr", {"a": JA, "b": JA})
check(lk.page("001", [block(side=20), block(side=50)], [Crop("b"), Crop("a")]) == {"page": "001", "own": True} and Reader.asked == [("wide", "a", False)],
      f"… the one that knows kana first, the biggest balloon first; one in Japanese and nothing more is read ({Reader.asked})")
lk = look("ja", "manga-ocr", {"a": "", "b": ""})
lk.readers["wide"] = Reader({"a": "", "b": ""}, "wide", turned={"b": JA})
check(lk.page("001", [block(), block()], [Crop("a", (40, 100)), Crop("b", (40, 100))]) == {"page": "001", "own": True}
      and Reader.asked == [("wide", "a", True), ("wide", "b", True)], f"a high balloon is turned first ({Reader.asked})")
lk = look("ja", "manga-ocr", {"a": JA})
lk.readers["wide"] = Reader({"a": JA}, "wide", turned={})
check(lk.page("001", [block()], [Crop("a", (40, 100))]) == {"page": "001", "own": True} and Reader.asked == [("wide", "a", True), ("wide", "a", False)],
      f"… then read as it stands, before anybody else is asked ({Reader.asked})")


class Engines:
    """The small readers as the worker finds them: which are installed, which were loaded."""
    def __init__(self, texts, missing=(), broken=()):
        self.texts, self.missing, self.broken, self.loaded = texts, missing, broken, []
        self.ENGINES = {e: self.One(k not in missing) for k, e in lang_look.READERS.items()}

    class One:
        def __init__(self, here):
            self.here = here

        def installed(self, mdir):
            return self.here

    def load(self, engine, mdir):
        key = next(k for k, e in lang_look.READERS.items() if e == engine)
        self.loaded.append(key)
        if key in self.broken:
            raise OSError("the model file is cut")
        return Reader(self.texts, key)


def loaded(src, texts, **k):
    """(the first page's line, the readers that were loaded for it, the next page's line)"""
    was, lang_look.ocr_mod = lang_look.ocr_mod, Engines(texts, **k)
    os.environ["TRANSAPP_LANG_LOOK"] = json.dumps(["001", "002"])
    try:
        lk = lang_look.Look(src, "manga-ocr" if src == "ja" else "vlm", "/nowhere")
        return lk.page("001", [block()], [Crop("a")]), lang_look.ocr_mod.loaded, lk.page("002", [block()], [Crop("a")])
    finally:
        lang_look.ocr_mod = was


got = loaded("ja", {"a": JA})
check(got == ({"page": "001", "own": True}, ["wide"], None), f"the two other readers are not even loaded for Japanese pages ({got})")
got = loaded("ko", {"a": KO})
check(got[1] == ["hang"] and got[0] == {"page": "001", "own": True}, f"a project whose reader says no more than the text: the reader of its own letters first ({got})")
got = loaded("ja", {"a": EN})
check(got[0] == {"page": "001", "said": [["lat", EN]]} and got[1] == ["wide", "hang", "cyr"], f"English pages: all three ({got})")
got = loaded("ja", {"a": EN}, missing=("cyr",))
check(got[0] == {"page": "001", "said": [["lat", EN]]} and got[1] == ["wide", "hang"], f"… those that are installed ({got})")
got = loaded("ja", {"a": KO}, missing=("wide",))
check(got[0] == {"page": "001", "off": "LookupError"} and got[2] is None, f"nobody here knows the project's own letters: no question, no other look ({got})")
got = loaded("ja", {"a": EN}, broken=("cyr",))
check(got[0] == {"page": "001", "off": "OSError"} and got[2] is None, f"a reader that does not load: the look is over, the reading goes on ({got})")
lk = look("ko", "paddle-ko", {"a": JA})
lk.readers["hang"] = Broken()
got = lk.page("001", [block()], [Crop("a")], det(""))
check(got == {"page": "001", "off": "ValueError"} and lk.page("002", [block()], [Crop("a")], det("")) is None, f"… nor does a fault while it reads ({got})")
check(look("ko", "paddle-ko", {}).page("001", [{"cls": "text", "bubble": 0}], [None], det("")) == {"page": "001", "off": "KeyError"}, "… or anywhere in the look")
lk = look("ko", "paddle-ko", {str(i): JA for i in range(20)})
got = lk.page("001", [block(side=i + 10) for i in range(20)], [Crop(str(i)) for i in range(20)], det(*[""] * 20))
check(len(got["said"]) == pl.PER_PAGE, "the eight biggest balloons of a page")
os.environ["TRANSAPP_LANG_LOOK"] = "{bad"
check(lang_look.asked() == frozenset(), "a bad list of pages: none")
os.environ.pop("TRANSAPP_LANG_LOOK")

# ---- a project that asks
fake = FakeLLM().start()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
root = tmp_root("ask_language_")
said_file = os.path.join(root, "said.json")
os.environ["FAKE_WORKER_LANG"] = said_file


def say(d):
    with open(said_file, "w", encoding="utf-8") as f:
        json.dump(d, f)


def make(name, slots=1, **features):
    cfg = make_cfg(os.path.join(root, name), fake.url, gpu={"page_slots": slots}, features=features)
    events, gate = [], Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: events.append((e, d)))
    jobs.poll = 0.1
    return jobs, events


def pages_of(n):
    return [(f"{i:03d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def until(jobs, jid, *states):
    return wait_for(lambda: jobs.read(jid)["state"] in states and jobs.current != jid, 40)


def files(jobs, jid, sub):
    return sorted(os.listdir(jobs.path(jid, sub))) if os.path.isdir(jobs.path(jid, sub)) else []


def cmds(jobs, jid):
    return [x["cmd"] for x in worker_log(jobs.path(jid))]


def looks(jobs, jid):
    """The pages of each look at the project's first pages."""
    try:
        with open(jobs.path(jid, "fake_look.log"), encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


say({f"{i:03d}": [["kana", JA], ["kana", JA]] for i in range(1, 8)})
jobs, events = make("one")
os.environ["FAKE_WORKER_DELAY"] = "0.3"
a = jobs.create("A", [], pages_of(7), {"src": "ko", "dst": "en", "rtl": False})
check(until(jobs, a, "awaiting", "done", "failed"), "the run ends")
os.environ["FAKE_WORKER_DELAY"] = "0"
job = jobs.read(a)
check(job["state"] == "awaiting" and job["other_lang"] == {"found": "ja", "src": "ko"}, f"it waits, with the question ({job['state']}, {job.get('other_lang')})")
check(looks(jobs, a) == [[f"{i:03d}" for i in range(1, 8)]], "the first pages are looked at")
check("inpaint" not in cmds(jobs, a) and not files(jobs, a, "clean") and not files(jobs, a, "out") and not files(jobs, a, "trans"),
      "nothing is erased, translated or lettered before the answer")
check(files(jobs, a, "layout") == [f"{i:03d}.json" for i in range(1, 6)], "the reading stops there: five pages are read, not seven")
check(any(d.get("other_lang") for e, d in events if e == "project"), "the page is told")
check(jobs.current is None and jobs.queue == [], "nothing runs while nobody answers")
say({f"{i:03d}": "own" for i in range(1, 8)})
b = jobs.create("B", [], pages_of(2), {"src": "ko", "dst": "en"})
check(until(jobs, b, "done"), "the next project in the queue goes on meanwhile")
check(not jobs.read(b).get("other_lang"), "a project in its own language is not asked")
for why, fn in (("a plain Continue", lambda: jobs.go_on(a)), ("another language", lambda: jobs.go_on(a, "de"))):
    try:
        fn()
        check(False, f"{why} is refused while the question is open")
    except LangAsked as e:
        check(e.code == "other_lang" and "Japanese" in str(e) and "ja" in str(e) and "ko" in str(e), f"{why}: refused, and it says what to answer ({e})")
    except ValueError as e:
        check("ja" in str(e) and "ko" in str(e), f"{why}: refused, and it says what to answer ({e})")
check(jobs.read(a)["state"] == "awaiting" and jobs.read(a)["other_lang"], "… nothing changed")
jobs.set_hidden(a, "002", True)
who_mod.update(jobs, a)
check(jobs.read(a)["state"] == "awaiting", "a page hidden meanwhile does not end the wait")
jobs.resume(a)
check(until(jobs, a, "awaiting") and jobs.read(a)["other_lang"] and "inpaint" not in cmds(jobs, a), "a run started by something else rests at the question again")

# ---- "Change"
masks = files(jobs, a, "masks")
n_read = cmds(jobs, a).count("detect")
jobs.go_on(a, "ja")
jobs.go_on(a, "ja")   # (pressed twice)
check(until(jobs, a, "done", "failed", "awaiting") and wait_for(lambda: jobs.read(a)["state"] == "done", 40), f"Change: it goes on to the end ({jobs.read(a)['state']} {jobs.read(a).get('error')})")
job = jobs.read(a)
check(job["options"]["src"] == "ja" and job["options"]["dst"] == "en" and job["lang_answer"] == "ja" and not job.get("other_lang"), "the project's language is the found one")
check(job["options"]["rtl"] is True and job["reader"]["rtl"] is True, "the reading direction follows the language")
check(cmds(jobs, a).count("detect") == n_read + 1, "read once more, although pressed twice")
lay = json.load(open(jobs.path(a, "layout", "001.json"), encoding="utf-8"))
check(lay["src"] == "ja", "the pages are read again in the right language, from the first one")
check(job["hidden"] == ["002"] and job["title"] == "A" and not os.path.exists(jobs.path(a, "out", "002.png")), "the hidden page and the name stay")
check(len(looks(jobs, a)) == 1, "asked once: the pages are not looked at again")
for src, code in (("ko", "lang_answered"),):
    try:
        jobs.go_on(a, src)
        check(False, "the other answer later is refused")
    except LangAsked as e:
        check(e.code == code, "the other answer later is refused")
jobs.go_on(a, "ja")
check(jobs.read(a)["state"] == "done", "the same answer again changes nothing")
try:
    jobs.go_on(b, "ja")
    check(False, "src for a project that asks nothing is refused")
except LangAsked as e:
    check(e.code == "no_question", "src for a project that asks nothing is refused")

# ---- "Keep", with several reading processes; a direction the person chose stays
say({f"{i:03d}": [["kana", JA], ["kana", JA]] for i in range(1, 8)})
jobs4, _ = make("four", slots=4)
c = jobs4.create("C", [], pages_of(6), {"src": "ko", "dst": "en"})
check(until(jobs4, c, "awaiting") and jobs4.read(c)["other_lang"]["found"] == "ja", "four reading processes: asked too")
had = files(jobs4, c, "layout")
jobs4.go_on(c, "ko")
check(wait_for(lambda: jobs4.read(c)["state"] == "done", 40), "Keep: it goes on to the end")
job = jobs4.read(c)
read = [p for x in worker_log(jobs4.path(c)) if x["cmd"] == "detect" for p in x["pages"]]
check(job["options"]["src"] == "ko" and job["lang_answer"] == "ko" and not job.get("other_lang"), "the chosen language stays")
check(all(read.count(f[:-5]) == 1 for f in had) and len(had) >= 1, "the pages read before are used")
say({f"{i:03d}": [["lat", EN], ["lat", "I DON'T KNOW WHAT THAT IS"]] for i in range(1, 8)})
d = jobs4.create("D", [], pages_of(3), {"src": "ko", "dst": "de", "rtl": True})
check(until(jobs4, d, "awaiting"), "three pages of two balloons each are enough")
jobs4.go_on(d, "en")
check(wait_for(lambda: jobs4.read(d)["state"] == "done", 40) and jobs4.read(d)["options"]["src"] == "en" and jobs4.read(d)["options"]["rtl"] is True
      and jobs4.read(d)["reader"]["rtl"] is True, "a direction that was chosen stays")

# ---- a project answered, saved to its file and opened again (projfile.py) before the rest of it is read
say({f"{i:03d}": [["kana", JA], ["kana", JA]] for i in range(1, 8)})
os.environ["FAKE_WORKER_DELAY"] = "0.3"
f1 = jobs.create("F", [], pages_of(7), {"src": "ko", "dst": "en"})
check(until(jobs, f1, "awaiting") and len(files(jobs, f1, "layout")) < 7, "asked while some pages are not read yet")
os.environ["FAKE_WORKER_DELAY"] = "0"
jobs.answer_lang(f1, "ko", queue=False)
data = io.BytesIO()
projfile.write(jobs, f1, data)
f2 = projfile.open_project(jobs, data)[0]
jobs.go_on(f2)
check(until(jobs, f2, "done", "awaiting", "failed") and jobs.read(f2)["state"] == "done" and not jobs.read(f2).get("other_lang") and not looks(jobs, f2),
      f"opened, Continue reads the rest and does not ask again ({jobs.read(f2)['state']}, {jobs.read(f2).get('other_lang')})")

# ---- silent
say({**{f"{i:03d}": [["kana", JA]] * 3 for i in range(1, 8)}, "002": "own"})
e = jobs.create("E", [], pages_of(7), {"src": "ko", "dst": "en"})
check(until(jobs, e, "done", "awaiting") and jobs.read(e)["state"] == "done", "one page with a balloon in the chosen language: no question")
say({**{f"{i:03d}": [["kana", JA]] * 3 for i in range(1, 8)}, "002": "off"})
e = jobs.create("E2", [], pages_of(7), {"src": "ko", "dst": "en"})
check(until(jobs, e, "done", "awaiting", "failed") and jobs.read(e)["state"] == "done", f"a fault in the look on one page: no question, all pages are finished ({jobs.read(e)['state']})")
say({**{f"{i:03d}": [["kana", JA]] * 3 for i in range(1, 8)}, "002": "killed"})
e = jobs.create("E3", [], pages_of(3), {"src": "ko", "dst": "en"})
check(until(jobs, e, "done", "awaiting", "failed") and jobs.read(e)["state"] == "failed", f"the reading killed while it looks: the run fails ({jobs.read(e)['state']})")
jobs.go_on(e)
check(until(jobs, e, "done", "awaiting", "failed") and jobs.read(e)["state"] == "done" and len(looks(jobs, e)) == 1,
      f"… and Continue reads without the look ({jobs.read(e)['state']}, {looks(jobs, e)})")
say({"001": "own", "003": "killed"})
e = jobs.create("E4", [], pages_of(3), {"src": "ko", "dst": "en"})
check(until(jobs, e, "done", "awaiting", "failed") and jobs.read(e)["state"] == "failed" and not jobs.read(e).get("lang_off"),
      f"killed when the look was over (a page in the chosen language): not the look's doing ({jobs.read(e)['state']})")
say({"003": "own"})
jobs.go_on(e)
check(until(jobs, e, "done", "awaiting", "failed") and jobs.read(e)["state"] == "done" and not jobs.read(e).get("other_lang"),
      f"… and Continue finishes the project, without a question ({jobs.read(e)['state']})")
say({f"{i:03d}": [["kana", JA]] * 2 for i in range(1, 8)})
off, _ = make("off", ask_language=False)
f = off.create("F", [], pages_of(3), {"src": "ko", "dst": "en"})
check(until(off, f, "done", "awaiting") and off.read(f)["state"] == "done" and not looks(off, f), "switched off in the config: no look")
g = jobs.create("G", [], pages_of(3), {"src": "ko", "dst": "en"})
until(jobs, g, "awaiting")
jobs.go_on(g, "ko")
until(jobs, g, "done")
jobs.redo(g, "001", "read")
check(wait_for(lambda: jobs.read(g)["state"] == "done" and not jobs.read(g)["redo"], 40) and len(looks(jobs, g)) == 1, "a page read again later is not looked at")
say({"001": "own"})
h = jobs.create("H", [], pages_of(1), {"src": "ko", "dst": "en"})
until(jobs, h, "done", "awaiting")
say({"001": [["kana", JA]] * 4})
jobs.redo(h, "001", "read")
check(until(jobs, h, "done", "awaiting") and wait_for(lambda: not jobs.read(h)["redo"], 40) and jobs.read(h)["state"] == "done" and len(looks(jobs, h)) == 1,
      "… nor the only page of a project that was never asked")
say({f"{i:03d}": [["kana", JA]] * 2 for i in range(1, 8)})

# ---- one call, nobody there (headless)
cfg = make_cfg(os.path.join(root, "head"), fake.url)
with Session(cfg, log=lambda m: None) as s:
    jid = s.new(pages_of(3), {"src": "ko", "dst": "en"})
    check(s.run(jid)["state"] == "done", "headless: never asked, unless the caller says so")
    s.ask_language()
    jid = s.new(pages_of(3), {"src": "ko", "dst": "en"}, jid="second")
    r = s.run(jid)
    check(r["state"] == "awaiting" and r["other_lang"]["found"] == "ja", "headless with ask_language: the run rests with the question")
    r = s.answer_language(jid, "ja")
    check(r["options"]["src"] == "ja" and s.run(jid)["state"] == "done", "… and goes on with the answer")
for j in (jobs, jobs4, off):
    j.shutdown()
fake.stop()
check.done()

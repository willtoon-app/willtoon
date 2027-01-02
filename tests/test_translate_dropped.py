# SPDX-License-Identifier: AGPL-3.0-only
"""A line that lost a sentence of its piece: jobs._translate_page asks it once more (the drop check is a hard fault), keeps
a whole answer, and marks "dropped" on a line that comes back short again — the mark the lettered page's report shows and a
hand edit clears. That one question asks the line sentence by sentence and puts the answers together in the source's order. A stand-in model object (no server, no GPU). Made-up text only.
Usage: <python> tests/test_translate_dropped.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import checks, jobs as jobs_mod, translate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()


class Model:
    """Answers page requests from a list of prepared replies (the last one repeats)."""
    vision = False

    def __init__(self, replies):
        self.replies, self.asked, self.pieces = list(replies), 0, []

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        r = self.replies[min(self.asked, len(self.replies) - 1)]
        self.asked += 1
        if isinstance(r, Exception):
            raise r
        said = messages[1]["content"]
        said = said if isinstance(said, str) else "".join(x.get("text") or "" for x in said)
        self.pieces.append([json.loads(x) for x in said.split(translate.PIECES_HEAD)[1].split("\n") if x.startswith("{")])
        return json.dumps(r if isinstance(r, dict) else {"lines": r, "names": []}, ensure_ascii=False)


src_kr = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
one = "It rained at night."
whole = "It rained at night. In the morning the road was wet."
units = [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}]
short = [{"id": 1, "start": "밤에 비", "text": one}]
good = [{"id": 1, "start": "밤에 비", "text": whole}]
# the answer to the question by sentences: each sentence of the piece is a piece of its own there
apart = [{"id": 1, "start": "밤에 비", "text": one}, {"id": 2, "start": "아침에", "text": "In the morning the road was wet."}]
opts = {"src": "ko", "dst": "en", "picture": False}
root = tmp_root("translate_dropped_")
logs = []
cfg = make_cfg(root, "http://127.0.0.1:9")


def run(replies, us=None, o=None):
    global model
    model = m = Model(replies)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    res = jobs._translate_page("x", "001", us or units, {}, "", o or opts)
    return m.asked, res


# ---- a piece of one sentence cut off half-way: asked once more alone; the whole answer is taken without a mark, a second
# cut keeps the mark, and a whole page costs nothing
h_units = [{"id": 1, "kind": "text", "bubble": None, "src": "그렇게 함께 집으로 돌아가는 길."}]
h_all = [{"id": 1, "start": "그렇게", "text": "And so they walked the way home together."}]
h_cut = [{"id": 1, "start": "그렇게", "text": "And so"}]
asked, res = run([h_cut, h_all], h_units)
check(asked == 2 and res["units"]["1"]["tr"] == h_all[0]["text"] and not res["units"]["1"].get("faults"),
      f"a half sentence costs one more request and the whole one is taken, no mark ({asked}, {res['units']['1']})")
asked, res = run([h_cut, h_cut], h_units)
check(asked == 2 and res["units"]["1"].get("faults") == ["dropped"],
      f"cut again: no third request, the line carries the mark ({asked}, {res['units']['1']})")
asked, res = run([h_all], h_units)
check(asked == 1 and not res["units"]["1"].get("faults"), f"a whole one costs nothing ({asked})")

# ---- a line asked again alone that comes back with the words of a line beside it. One sentence over three captions: the first
# answer is whole, its last caption looks short, and alone the model says the first caption once more
b_units = [{"id": 1, "kind": "text", "bubble": None, "src": "새벽부터 사람들이 모이는"},
           {"id": 2, "kind": "text", "bubble": None, "src": "빵집 앞에서"},
           {"id": 3, "kind": "text", "bubble": None, "src": "줄을 서 있더라도"}]


def captions(*said, us=b_units):
    return [{"id": u["id"], "start": u["src"][:3], "text": t} for u, t in zip(us, said)]


def alone(first, second, us=b_units, n=3):
    asked, r = run([captions(*first, us=us), [{"id": n, "start": us[n - 1]["src"][:3], "text": second}]], us)
    return asked, r["units"][str(n)]["tr"], r["units"][str(n)].get("faults")


b_first = ("Even if I have to wait in line", "at the bakery", "we love,")
for _second, _why in (("even if I have to wait", "the beginning of the first caption"), ("Even if I have to wait in line", "the whole first caption"),
                      ("Even if I have to wait in line...", "the same with other marks")):
    _got = alone(b_first, _second)
    check(_got == (2, "we love,", ["dropped"]), f"beside: {_why} is no answer, the line stays and is marked ({_got})")
_got = alone(b_first, "everyone in town loves so much")
check(_got == (2, "everyone in town loves so much", None), f"beside: words of its own are taken as before ({_got})")
_got = alone((b_first[0], b_first[1], ""), "even if I have to wait")
check(_got == (2, "even if I have to wait", ["shift"]), f"beside: a line that was empty takes it, and is marked ({_got})")
_got = alone(("Even if I have to wait in line", "at the bakery", "Even if I,"), "even if I have to wait")
check(_got[0] == 2 and _got[1:] in (("even if I have to wait", ["shift"]), ("Even if I,", ["dropped"])), f"beside: never without a mark ({_got})")
_like = [{**b_units[0], "src": "빵집 앞에서 줄을 서 있더라도"}, {**b_units[1], "src": "나는 기다린다"}, b_units[2]]
_got = alone(("Even if I have to wait in line at the bakery", "I keep waiting", "we love,"), "even if I have to wait in line", us=_like)
check(_got == (2, "even if I have to wait in line", None), f"beside: two pieces that print the same words may say the same ({_got})")
# (two lines asked again at once: each is held against what the other one says in the end, not against what it said before)
_slid = [{**b_units[0], "src": "사람들이 우르르 빵집 안으로 몰려 들어갔다."}, {**b_units[1], "src": "나는 맨 뒤에 서서 빵이 나오기를 한참 기다렸다."}]
for _rows, _said, _want, _why in (
        (_slid, ("The crowd rushed into the bakery.", "I stood at the very back and waited for the bread."), (None, None), "two lines that had slid by one both come home"),
        (_slid[::-1], ("I stood at the very back and waited for the bread.", "The crowd rushed into the bakery."), (None, None), "... and the other way round"),
        (_slid, ("The crowd rushed into the bakery.", "The crowd rushed into the bakery."), (None, ["dropped"]), "the same answer for both: the first one has it, the second stays as it was")):
    _was = ("The doors,", "The crowd rushed into the bakery," if _said[0] != _said[1] else "At the back,")[::1 if _rows is _slid else -1]
    asked, res = run([captions(*_was, us=_rows), [{"id": n, "start": "", "text": t} for n, t in enumerate(_said, 1)]], [{**u, "id": n} for n, u in enumerate(_rows, 1)])
    _got = [(res["units"][k]["tr"], res["units"][k].get("faults")) for k in ("1", "2")]
    check(asked == 2 and _got == [(t if f is None else w, f) for t, f, w in zip(_said, _want, _was)], f"beside: {_why} ({_got})")
_far = [b_units[0]] + [{"id": n, "kind": "text", "bubble": None, "src": s} for n, s in ((2, "문은 아직 닫혀 있다."), (3, "눈이 온다."), (4, "손이 시리다."))] + [{**b_units[2], "id": 5}]
_got = alone((b_first[0], "The door is still closed.", "It is snowing.", "My hands are cold.", "we love,"), "even if I have to wait", us=_far, n=5)
check(_got == (2, "even if I have to wait", None), f"beside: only the lines next to it count ({_got})")
for _s, _t, _near, _yes, _why in (
        ("줄을 서 있더라도", "even if I have to wait", [("새벽부터 모이는", "Even if I have to wait in line")], True, "English"),
        ("줄을 서 있더라도", "même si j'attends", [("새벽부터 모이는", "Même si j’attends dehors")], True, "another apostrophe"),
        ("줄을 서 있더라도", "даже если ждать", [("새벽부터 모이는", "Даже если ждать у пекарни")], True, "Russian"),
        ("줄을 서 있더라도", "並んで待つとしても", [("새벽부터 모이는", "並んで待つとしても、")], True, "Japanese"),
        ("줄을 서 있더라도", "即使要排队等", [("새벽부터 모이는", "即使要排队等着买面包")], True, "Chinese"),
        ("Even if I wait", "줄을 서 있더라도", [("where people gather", "줄을 서 있더라도 나는")], True, "Korean"),
        ("줄을 서 있더라도", "ever if I have to wait", [("새벽부터 모이는", "Even if I have to wait in line")], False, "one word is another"),
        ("줄을 서 있더라도", "if I have to wait", [("새벽부터 모이는", "As if I have to waited")], False, "only whole words"),
        ("Eh? No.", "안개가 걷히면 배가 보일 거야", [("The notice at the harbour is not new.", "안개가 걷히면 배가 보일 거야.")], True, "a short piece whose letter pairs stand in the other text by chance"),
        ("그만해", "Stop it!", [("됐어", "Stop it!")], False, "two words are soon the same"),
        ("待って", "等一下！", [("ちょっと", "等一下！")], False, "three characters too"),
        ("뛰어", "Run! Run! Run!", [("달려라", "Run! Run! Run!")], False, "a chant"),
        ("하하", "ハハハハハハハ", [("크크", "ハハハハハハハ")], False, "laughter"),
        ("等我把面包拿来", "wait until I bring bread", [("等我把面包拿来吧", "Wait until I bring bread.")], False, "the same text read twice"),
        ("...", "even if I have to wait", [("새벽부터 모이는", "Even if I have to wait in line")], False, "a piece without letters"),
        ("줄을 서 있더라도", "", [("새벽부터 모이는", "Even if I have to wait in line")], False, "no line"),
        ("줄을 서 있더라도", "even if I have to wait", [], False, "nothing beside it")):
    check(checks.said_beside(_s, _t, _near) is _yes, f"beside: {_why}: {'the words of the line beside it' if _yes else 'a line of its own'} ({_t!r})")

# ---- the check itself: a line with the first sentence only is a drop; the whole line is not
check(checks.dropped(src_kr, one, "ko", "en") and not checks.dropped(src_kr, whole, "ko", "en"),
      "made-up lines: one sentence of two is a drop, both sentences are not")

# ---- a whole answer: no request is spent, no mark
asked, res = run([good])
check(asked == 1 and not res["units"]["1"].get("faults"), f"a whole line is not asked again ({asked}, {res['units']['1']})")

# ---- a short line: asked once more, the whole answer taken, the mark gone
asked, res = run([short, apart])
check(asked == 2, f"a line short of a sentence costs one more request ({asked})")
check([p["text"] for p in model.pieces[1]] == ["밤에 비가 왔다.", "아침에는 길이 젖어 있었다."],
      f"…which asks its two sentences as two pieces ({model.pieces[1]})")
check(res["units"]["1"]["tr"] == whole, f"…and the whole answer replaces the short one ({res['units']['1']['tr']!r})")
check(not res["units"]["1"].get("faults"), "…and the line carries no fault mark")

# ---- short twice: the line stays, marked "dropped"
asked, res = run([short, short])
check(asked == 2 and res["units"]["1"]["tr"] == one, f"a line still short is kept, asked once only ({asked})")
check(res["units"]["1"].get("faults") == ["dropped"], f"…and marked dropped ({res['units']['1'].get('faults')})")
check(logs and "asked again" in logs[-1], f"…the log says the line was asked again ({logs[-1] if logs else ''})")

# ---- the question by sentences, in every direction: three lines asked again together, the one in the middle cut in three;
# the sentences come back in the source's order, a line nobody split keeps its number, and nothing else on the page changes
from transapp import langs  # noqa: E402
SAID = {"ko": ("배고프지? ", "자, 이거 먹어. ", "천천히 먹어도 돼."), "ja": ("お腹すいた？", "ほら、これ食べて。", "ゆっくりでいいよ。"),
        "en": ("Are you hungry? ", "Here, eat this. ", "Take all the time you need."),
        "es": ("¿Tienes hambre? ", "Toma, come esto. ", "Puedes comer despacio."), "pt": ("Está com fome? ", "Tome, coma isto. ", "Pode comer devagar."),
        "fr": ("Tu as faim ? ", "Tiens, mange ça. ", "Prends tout ton temps."), "de": ("Hast du Hunger? ", "Hier, iss das. ", "Lass dir ruhig Zeit."),
        "it": ("Hai fame? ", "Tieni, mangia questo. ", "Mangia pure con calma."), "pl": ("Jesteś głodny? ", "Masz, zjedz to. ", "Możesz jeść powoli."),
        "ru": ("Ты голоден? ", "Вот, съешь это. ", "Можешь есть не спеша."), "id": ("Kamu lapar? ", "Ini, makanlah. ", "Makan pelan-pelan saja."),
        "uk": ("Ти голодний? ", "Ось, з'їж це. ", "Можеш їсти не поспішаючи."),
        "vi": ("Bạn đói à? ", "Này, ăn cái này đi. ", "Cứ ăn từ từ thôi nhé.")}
SAID["zh-hans"] = ("你肚子饿了吗？", "来，把这个吃了吧。", "慢慢吃就可以了，没关系。")
SAID["zh-hant"] = ("你肚子餓了嗎？", "來，把這個吃了吧。", "慢慢吃就可以了，沒關係。")
wrong, tried = [], 0
for a in langs.SRC_LANGS:
    for b in langs.LANGS:
        if a == b:
            continue
        tried += 1
        parts = [x.strip() for x in SAID[b]]
        us = [{"id": i, "kind": "text", "bubble": i, "src": s} for i, s in ((3, SAID[a][0].strip()), (7, "".join(SAID[a])), (9, SAID[a][2]))]
        first = [{"id": 3, "text": parts[0]}, {"id": 7, "text": parts[0]}, {"id": 9, "text": parts[2]}]
        n, r = run([first, [{"id": 1, "text": parts[0]}, {"id": 2, "text": parts[1]}, {"id": 3, "text": parts[2]}]], us, {**opts, "src": a, "dst": b})
        want = ("" if b in ("ja", "zh-hans", "zh-hant") else " ").join(parts)
        got = {k: v["tr"] for k, v in r["units"].items()}
        if n != 2 or got != {"3": parts[0], "7": want, "9": parts[2]} or any(v.get("faults") for v in r["units"].values()):
            wrong.append((a, b, n, got))
check(tried == 210 and not wrong, f"every direction: the short line is whole, in order, for one more question ({tried} directions; wrong: {wrong[:2]})")

# ---- a line that broke off at a pause inside its piece: asked once more, cut behind the pauses too, in every direction; the whole
# line is put together with its pause, and a line nobody split keeps its number
HELD = {"ko": ("잠깐만...", "우산을 전철에 두고 왔어"), "ja": ("ちょっと待って…", "傘を電車に忘れてきた"), "en": ("Wait...", "I left my umbrella on the train"),
        "es": ("Espera...", "me dejé el paraguas en el tren"), "pt": ("Espera...", "deixei o guarda-chuva no trem"),
        "fr": ("Attends...", "j'ai oublié mon parapluie dans le train"), "de": ("Warte...", "ich habe meinen Schirm im Zug vergessen"),
        "it": ("Aspetta...", "ho lasciato l'ombrello sul treno"), "pl": ("Czekaj...", "zostawiłem parasol w pociągu"),
        "ru": ("Подожди...", "я забыл зонт в поезде"), "id": ("Tunggu...", "payungku tertinggal di kereta"), "uk": ("Зачекай...", "я забув парасольку в поїзді"),
        "vi": ("Khoan đã...", "tôi để quên ô trên tàu rồi"), "zh-hans": ("等一下…", "我把雨伞忘在电车上了"), "zh-hant": ("等一下…", "我把雨傘忘在電車上了")}
wrong, tried = [], 0
for a in langs.SRC_LANGS:
    for b in langs.LANGS:
        if a == b:
            continue
        tried += 1
        gap, (s1, s2), (t1, t2) = "" if b in ("ja", "zh-hans", "zh-hant") else " ", HELD[a], HELD[b]
        us = [{"id": 4, "kind": "text", "bubble": 0, "src": s1 + ("" if a in ("ja", "zh-hans", "zh-hant") else " ") + s2}, {"id": 6, "kind": "text", "bubble": 1, "src": s2}]
        n, r = run([[{"id": 4, "text": t1}, {"id": 6, "text": t2}], [{"id": 1, "text": t1.rstrip(".…")}, {"id": 2, "text": t2}]], us, {**opts, "src": a, "dst": b})
        asked_for = [p["text"] for p in model.pieces[-1]]
        if n != 2 or asked_for != [checks._pause_folded(s1), s2] or [r["units"][k]["tr"] for k in "46"] != [t1 + gap + t2, t2] or any(v.get("faults") for v in r["units"].values()):
            wrong.append((a, b, n, asked_for, r["units"]))
check(tried == 210 and not wrong, f"every direction: a line that broke off at a pause is whole for one more question ({tried} directions; wrong: {len(wrong)}, {wrong[:2]})")
h_us = [{"id": 1, "kind": "text", "bubble": 0, "src": "잠깐만… 우산을 전철에 두고 왔어"}]
asked, res = run([[{"id": 1, "text": "Wait..."}], [{"id": 1, "text": "Wait..."}, {"id": 2, "text": ""}]], h_us)
check(asked == 2 and res["units"]["1"]["tr"] == "Wait..." and res["units"]["1"].get("faults") == ["dropped"], f"… its second half unanswered: the line keeps the mark ({res['units']['1']})")
asked, res = run([[{"id": 1, "text": "Wait... I left my umbrella on the train..."}]], h_us)
check(asked == 1 and not res["units"]["1"].get("faults"), "… a whole line that trails off costs nothing")
asked, res = run([[{"id": 1, "text": "Wait..."}]], [{**h_us[0], "src": "잠깐만… 우산을 전철에 두고 왔는데…"}])
check(asked == 1 and not res["units"]["1"].get("faults"), "… and a pause that really ends the piece stays a pause")
# (one word behind the last pause, a name: asked as a piece of its own, and the line has it again; unanswered, the line keeps the mark)
n_us = [{"id": 1, "kind": "text", "bubble": 0, "src": "... roti terbaik hari ini dibuat oleh... Rosa !"}]
n_cut, n_opts = "... bánh mì ngon nhất hôm nay do...", {**opts, "src": "id", "dst": "vi"}
asked, res = run([[{"id": 1, "text": n_cut}], [{"id": 1, "text": n_cut}, {"id": 2, "text": "Rosa!"}]], n_us, n_opts)
check(asked == 2 and [p["text"] for p in model.pieces[1]] == ["… roti terbaik hari ini dibuat oleh…", "Rosa !"], f"a name behind the last pause left out: asked as a piece of its own ({model.pieces[-1]})")
check(res["units"]["1"]["tr"] == n_cut + " Rosa!" and not res["units"]["1"].get("faults"), f"… the line has the name again, no mark ({res['units']['1']})")
asked, res = run([[{"id": 1, "text": n_cut}]], n_us, n_opts)
check(asked == 2 and res["units"]["1"]["tr"] == n_cut and res["units"]["1"].get("faults") == ["dropped"], f"… left out again: the line stays and carries the mark ({asked}, {res['units']['1']})")
asked, res = run([[{"id": 1, "text": n_cut + " Rosa!"}]], n_us, n_opts)
check(asked == 1 and not res["units"]["1"].get("faults"), f"… a line with its name costs nothing ({asked})")

# ---- a last sentence of a word or two left out: the length says nothing, the closing mark does (checks.end_lost). Asked once more,
# sentence by sentence, in every direction; the fuller answer is taken, and the line never gets a mark for it
E_SAID = {"ko": ("오늘 빵집 닫았어?", "아쉽다!", "내일 다시 오자."), "ja": ("今日はパン屋が閉まってるの？", "残念！", "明日また来よう。"),
          "en": ("Is the bakery closed today?", "Too bad!", "Let's come back tomorrow."),
          "es": ("¿Está cerrada hoy la panadería?", "¡Qué pena!", "Volvamos mañana."), "pt": ("A padaria está fechada hoje?", "Que pena!", "Vamos voltar amanhã."),
          "fr": ("La boulangerie est fermée aujourd'hui ?", "Dommage !", "Revenons demain."), "de": ("Ist die Bäckerei heute geschlossen?", "Schade!", "Kommen wir morgen wieder."),
          "it": ("La panetteria è chiusa oggi?", "Peccato!", "Torniamo domani."), "pl": ("Piekarnia jest dziś zamknięta?", "Szkoda!", "Wróćmy jutro."),
          "ru": ("Булочная сегодня закрыта?", "Жаль!", "Придём снова завтра."), "id": ("Toko rotinya tutup hari ini?", "Sayang sekali!", "Ayo kembali besok."),
          "uk": ("Пекарня сьогодні зачинена?", "Шкода!", "Повернімося завтра."), "vi": ("Hôm nay tiệm bánh đóng cửa à?", "Tiếc quá!", "Mai mình quay lại nhé."),
          "zh-hans": ("今天面包店关门了吗？", "真可惜！", "我们明天再来吧。"), "zh-hant": ("今天麵包店關門了嗎？", "真可惜！", "我們明天再來吧。")}


def e_join(lang, *parts):
    return ("" if lang in ("ja", "zh-hans", "zh-hant") else " ").join(parts)


def e_page(a, b, *replies, **more):
    """Two balloons, the first with a short last sentence; replies = the texts of each answer -> (requests, the two lines, marks)"""
    (s1, s2, s3), n = E_SAID[a], more.pop("n", 2)
    us = [{"id": 1, "kind": "text", "bubble": 1, "src": e_join(a, s1, s2), **more}, {"id": 2, "kind": "text", "bubble": 2, "src": s3}][:n]
    m, r = run([[{"id": i, "text": t} for i, t in enumerate(x, 1)] for x in replies], us, {**opts, "src": a, "dst": b})
    return m, [r["units"][str(u["id"])]["tr"] for u in us], [r["units"][str(u["id"])].get("faults") for u in us]


wrong, moved, tried, seen_new = [], [], 0, 0
for a in langs.SRC_LANGS:
    for b in langs.LANGS:
        if a == b:
            continue
        tried += 1
        t1, t2, t3 = E_SAID[b]
        n0, want, _f = e_page(a, b, [e_join(b, t1, t2), t3])
        n, got, marks = e_page(a, b, [t1, t3], [t1, t2])
        if (n0, n) != (1, 2) or got != want or any(marks):
            wrong.append((a, b, n0, n, got, marks))
        # the sentence at the head of the next line: both lines are asked again, and it stands once on the page
        if not checks.dropped(e_join(a, *E_SAID[a][:2]), t1, a, b):
            seen_new += 1
            n, got, marks = e_page(a, b, [t1, e_join(b, t2, t3)], [t1, t2, t3])
            if n != 2 or got != want or any(marks):
                moved.append((a, b, n, got, marks))
check(tried == 210 and not wrong, f"every direction: a short last sentence left out costs one more question and is there again; a whole line costs none ({tried}; wrong: {wrong[:2]})")
check(seen_new > 100 and not moved, f"... at the head of the next line it goes home ({seen_new} directions; wrong: {moved[:2]})")
e_en, e_es = E_SAID["en"], E_SAID["es"]
n, got, marks = e_page("en", "es", [e_es[0], e_es[2]], [e_es[0], ""])
check(n == 2 and got == [e_es[0], e_es[2]] and marks == [None, None], f"no answer for the sentence: the first line stays, no third question, no mark ({n}, {got}, {marks})")
n, got, marks = e_page("en", "es", [e_es[0], e_es[2]], [e_es[0], e_en[1]])
check(n == 2 and got == [e_es[0], e_es[2]] and marks == [None, None], f"... one left in the source's language is no answer either ({n}, {got}, {marks})")
n, got, marks = e_page("en", "es", [e_es[0], e_join("es", *e_es[1:])], [*e_es[:2], e_join("es", *e_es[1:])])
check(n == 2 and got == [e_es[0], e_join("es", *e_es[1:])] and marks == [None, None], f"the next line keeps the sentence: nothing is written twice, both stay ({n}, {got}, {marks})")
for asked_, left in (("the first line", slice(0, 2)), ("the next line", slice(2, None))):   # (a question too long for one request: a part is left out)
    model = Model([[{"id": i, "text": x} for i, x in enumerate(t, 1)] for t in ([e_es[0], e_join("es", *e_es[1:])], e_es if left.stop is None else e_es[:2])])
    model.replies[1] = [x for x in model.replies[1] if left.stop or x["id"] == 3]
    _j = Jobs(cfg, model, None, start=False, recover=False, log=logs.append)
    _j._fit_parts = lambda jid, page, items, *x, _fit=_j._fit_parts, _s=left: _fit(jid, page, items[_s], *x)
    _r = _j._translate_page("x", "001", [{"id": 1, "kind": "text", "bubble": 1, "src": e_join("en", *e_en[:2])}, {"id": 2, "kind": "text", "bubble": 2, "src": e_en[2]}],
                            {}, "", {**opts, "src": "en", "dst": "es"})
    got = [_r["units"][k]["tr"] for k in "12"]
    check(model.asked == 2 and got == [e_es[0], e_join("es", *e_es[1:])], f"only {asked_} of the two could be asked: neither changes ({model.asked}, {got})")
# the sentence stands on another line in a way the number of sentences does not tell: it is never written a second time
for name_, more_, first_, new_ in (
        ("behind a comma", [e_en[2]], ["Qué pena, volvamos mañana."], [e_es[0], e_es[1]]),
        ("the next line lost its own end", [e_en[2] + " Do you like cake?"], [e_join("es", *e_es[1:])], [e_es[0], e_es[1]]),
        ("two lines on", ["I do.", e_en[2]], ["A mí sí.", e_join("es", *e_es[1:])], [e_es[0], e_es[1]])):
    us = [{"id": i, "kind": "text", "bubble": i, "src": x} for i, x in enumerate([e_join("en", *e_en[:2]), *more_], 1)]
    n, res = run([[{"id": i, "text": x} for i, x in enumerate(t, 1)] for t in ([e_es[0], *first_], new_)], us, {**opts, "src": "en", "dst": "es"})
    got = [res["units"][str(u["id"])]["tr"] for u in us]
    check(n == 2 and got == [e_es[0], *first_], f"{name_}: it stays there, once ({n}, {got})")
us = [{"id": 1, "kind": "text", "bubble": 1, "src": e_join("en", *e_en[:2])}, {"id": 2, "kind": "text", "bubble": 2, "src": e_en[1]}]
n, res = run([[{"id": i, "text": x} for i, x in enumerate(t, 1)] for t in ([e_es[0], e_es[1]], e_es[:2])], us, {**opts, "src": "en", "dst": "es"})
got = [res["units"][k]["tr"] for k in "12"]
check(n == 2 and got == [e_join("es", *e_es[:2]), e_es[1]], f"the other piece says it too: both have it ({n}, {got})")
n, got, marks = e_page("en", "es", [e_es[0]], e_es[:2], n=1)
check(n == 2 and got == [e_join("es", *e_es[:2])], f"a line asked alone: the same ({n}, {got})")
model = Model([[{"id": 1, "text": e_es[0]}], [{"id": i, "text": x} for i, x in enumerate(e_es[:2], 1)]])
_r = Jobs(cfg, model, None, start=False, recover=False, log=logs.append)._translate_page(
    "x", "001", [{"id": 1, "kind": "text", "bubble": 1, "src": e_join("en", *e_en[:2])}], {}, "", {**opts, "src": "en", "dst": "es"}, same_page=f"{e_en[2]} -> {e_es[2]}")
check(model.asked == 2 and _r["units"]["1"]["tr"] == e_join("es", *e_es[:2]), f"a line redone by hand: the same ({model.asked}, {_r['units']['1']})")
check(e_page("en", "es", [e_es[0], e_es[2]], e_es[:2], wish={"now": e_join("es", *e_es[:2]), "note": "shorter, please"})[0] == 1,
      "a line with a reader's comment: what comes back was asked for, no second question")
check(e_page("en", "es", [e_es[0], e_es[2]], e_es[:2], kind="sfx")[0] == 1, "a sound effect: no second question")
# what is no loss: the piece's own end, two sentences drawn into one, a line without a mark, a pause
for s_, t_, lost_ in (("Is the bakery closed today? Too bad!", "¿Está cerrada hoy la panadería?", True), ("Is the bakery closed today? Too bad!", "¡Qué pena que hoy cierre la panadería!", False),
                      ("Is the bakery closed today? Too bad!", "¿Está cerrada hoy la panadería?!", False), ("Is the bakery closed today?! Too bad!", "¿Está cerrada hoy la panadería?!", False),
                      ("Is the bakery closed today? Too bad!", "¿Está cerrada hoy la panadería", False), ("Is the bakery closed today? Too bad!", "¿Está cerrada hoy la panadería...", False),
                      ("Is the bakery closed today? Too bad!", "¿Está cerrada hoy la panadería? ¡Qué pena!", False), ("Is the bakery closed today?", "¿Está cerrada hoy la panadería?", False),
                      ("Is the bakery closed today? Too bad...", "¿Está cerrada hoy la panadería?", False), ("The bakery is closed. Too bad!", "Hoy cierra la panadería.", True),
                      ("“Is the bakery closed today? Too bad!”", "«¿Está cerrada hoy la panadería?»", True), ("The bakery is closed. Too bad!", "¿Cierra hoy la panadería?", False)):
    check(checks.end_lost(s_, t_, "en", "es") is lost_, f"end_lost: {s_!r} -> {t_!r}: {lost_}")
check(not checks.took_end("", "Come in.", "Hey! Come in.", "en", "es") and not checks.took_end("Oh? Too bad!", "", "Hey!", "en", "es"), "took_end: nothing to compare is no answer")

# ---- two short lines in one question, answered with the pieces' numbers in another order: each sentence goes home
us = [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}, {"id": 2, "kind": "text", "bubble": 1, "src": "문이 천천히 열렸다. 안에는 아무도 없었다."}]
a1, a2, b1, b2 = "It rained at night.", "In the morning the road was wet.", "The door opened slowly.", "There was nobody inside."
first = [{"id": 1, "text": a1}, {"id": 2, "text": b1}]
asked, res = run([first, [{"id": 4, "text": b2}, {"id": 2, "text": a2}, {"id": 3, "text": b1}, {"id": 1, "text": a1}]], us)
check(asked == 2 and [res["units"][k]["tr"] for k in "12"] == [a1 + " " + a2, b1 + " " + b2],
      f"two lines cut in one question, answered out of order: each whole and in order ({asked}, {res['units']})")
asked, res = run([first, [{"id": 1, "start": "아침에는", "text": a2}, {"id": 2, "start": "밤에 비가", "text": a1}, {"id": 3, "text": b1}, {"id": 4, "text": b2}]], us)
check(asked == 2 and res["units"]["1"]["tr"] == a1 + " " + a2, f"two sentences that traded places are put back ({res['units']['1']})")

# ---- a sentence without an answer: half a line is never put together, the first answer and its mark stay
asked, res = run([short, [{"id": 1, "text": one}, {"id": 2, "text": ""}]])
check(asked == 2 and res["units"]["1"]["tr"] == one and res["units"]["1"].get("faults") == ["dropped"],
      f"a sentence that stayed empty: no third question, the line keeps its mark ({asked}, {res['units']['1']})")
# ---- a sentence that came back without a mark of its own is closed before the next one follows
asked, res = run([short, [{"id": 1, "text": "It rained at night"}, {"id": 2, "text": a2}]])
check(res["units"]["1"]["tr"] == whole, f"two sentences never run into one ({res['units']['1']['tr']!r})")
# ---- a piece with a part the sentence rule does not count (a number alone): asked whole, so nothing of it is left out
odd = "밤에 비가 왔다! 1234! 아침에는 길이 젖어 있었다."
got, whose = translate.by_sentence([{"id": 5, "src": odd}], {5}, "ko")
check([u["src"] for u in got] == [odd] and not whose, f"a piece that cannot be cut without loss is asked whole ({got})")

# ---- lines that slid in the question by sentences: the copied letters say which sentence a line translates; one that is
# another's is no answer, so a sentence that got none is seen and no neighbour's words come into the line
us = [{"id": 7, "kind": "text", "bubble": 0, "src": "밤에 비가 왔다. 우산은 없었다. 아침에는 길이 젖어 있었다."}, {"id": 9, "kind": "text", "bubble": 1, "src": "문이 천천히 열렸다. 안에는 아무도 없었다."}]
first = [{"id": 7, "text": a1}, {"id": 9, "text": b1}]
asked, res = run([first, [{"id": 1, "text": a1, "start": "밤에 비가"}, {"id": 2, "text": a2, "start": "아침에는"}, {"id": 3, "text": b1, "start": "문이 천천히"},
                          {"id": 4, "text": b1, "start": "문이 천천히"}, {"id": 5, "text": b2, "start": "안에는"}]], us)
check(asked == 2 and res["units"]["7"]["tr"] == a1 and res["units"]["7"].get("faults") == ["dropped"],
      f"sentences that slid onto their neighbours are not put together, the mark stays ({res['units']['7']})")
check(res["units"]["9"]["tr"] == b1 + " " + b2 and not res["units"]["9"].get("faults"), f"…and the other line, whole and in place, is taken ({res['units']['9']})")
# ---- a sentence whose part of the question was too long to be asked at all: no answer for it, so no line without it
long_src = "밤에 비가 많이 왔다. 아침에는 길이 젖어 있었다. 우리는 천천히 걸어서 학교에 갔다. 춥다."
said = ["It rained a lot during the night.", "In the morning the road was still wet all over.", "We walked to school slowly and carefully together."]
_fp = Jobs._fit_parts
Jobs._fit_parts = lambda self, jid, page, items, *a, **k: [(items[:3], _fp(self, jid, page, items[:3], *a, **k)[0][1])]
try:
    asked, res = run([[{"id": 1, "text": said[0]}], [{"id": i + 1, "text": s} for i, s in enumerate(said)]], [{"id": 1, "kind": "text", "bubble": 0, "src": long_src}])
finally:
    Jobs._fit_parts = _fp
check(asked == 2 and res["units"]["1"]["tr"] == said[0] and res["units"]["1"].get("faults") == ["dropped"],
      f"three of four sentences are no whole line: the first answer and its mark stay ({res['units']['1']})")
# ---- a line redone with the reader's comment, no other line on the page: the comment and the line so far belong to the
# whole piece, so it is asked whole (a model told to keep "now" would write the whole line for every sentence)
wish = [{**units[0], "wish": {"now": whole, "note": "bigger letters please"}}]
asked, res = run([short, good], wish)
check(asked == 2 and [p["text"] for p in model.pieces[1]] == [src_kr] and res["units"]["1"]["tr"] == whole,
      f"a line with a comment is asked again whole ({model.pieces[-1]}, {res['units']['1']['tr']!r})")

# ---- letters of a script the language never uses: asked once more, a clean answer is taken, else the line is marked
f_us = [{"id": 1, "kind": "text", "bubble": 0, "src": "비가 오네요."}, {"id": 2, "kind": "text", "bubble": 1, "src": "빨리 가요."}]
for f_dst, f_bad, f_good, f_two in (("ja", "ฝนが降ってきたね。", "雨が降ってきたね。", "早く行こう。"), ("ru", "Кажется, rain пошёл.", "Кажется, дождь пошёл.", "Идём скорее."),
                                    ("en", "The 비 is coming.", "The rain is coming.", "Let's hurry."),
                                    ("fr", "Il pleut, pero nosotros salimos.", "Il pleut, mais nous sortons.", "Allons-y vite.")):
    f_o, f_page = {**opts, "dst": f_dst}, [{"id": 1, "text": f_bad}, {"id": 2, "text": f_two}]
    asked, res = run([f_page, [{"id": 1, "text": f_good}]], f_us, f_o)
    check(asked == 2 and [p["text"] for p in model.pieces[1]] == ["비가 오네요."] and res["units"]["1"]["tr"] == f_good
          and not any(v.get("faults") for v in res["units"].values()), f"foreign letters, {f_dst}: that line asked once more, the clean one taken, no mark ({asked}, {res['units']})")
    asked, res = run([f_page, [{"id": 1, "text": f_bad}]], f_us, f_o)
    check(asked == 2 and res["units"]["1"]["tr"] == f_bad and res["units"]["1"].get("faults") == ["foreign_script"] and not res["units"]["2"].get("faults"),
          f"... still there: no third question, the line is marked ({asked}, {res['units']})")
    asked, res = run([f_page], [{**f_us[0], "keep": True}, f_us[1]], f_o)
    check(not res["units"]["1"].get("faults"), f"... a line kept as drawn is not marked ({res['units']['1']})")

# ---- ... of a line of several sentences: when a word is still left after that question, a last one, sentence by sentence
g_o = {**opts, "dst": "ja"}
g_src = "빵이 다 구워졌어요. 따뜻할 때 드세요. 내일은 쉽니다."
g_us = [{"id": 1, "kind": "text", "bubble": 0, "src": g_src}, {"id": 2, "kind": "text", "bubble": 1, "src": "빨리 가요."}]
g_two = {"id": 2, "text": "早く行こう。"}
g_bad = "パンが焼けました。따뜻할 때 드세요. 내일은 쉽니다."
g_word = "パンが焼けました。따뜻할うちにどうぞ。明日は休みです。"
g_apart = [{"id": 1, "text": "パンが焼けました。"}, {"id": 2, "text": "温かいうちにどうぞ。"}, {"id": 3, "text": "明日は休みです。"}]
g_page = [{"id": 1, "text": g_bad}, g_two]
asked, res = run([g_page, [{"id": 1, "text": g_word}], g_apart], g_us, g_o)
check(asked == 3 and [p["text"] for p in model.pieces[2]] == ["빵이 다 구워졌어요.", "따뜻할 때 드세요.", "내일은 쉽니다."]
      and res["units"]["1"]["tr"] == "パンが焼けました。温かいうちにどうぞ。明日は休みです。" and not any(v.get("faults") for v in res["units"].values()),
      f"a word still left: asked a last time by sentences, the clean line is taken, no mark ({asked}, {res['units']})")
for g_last, g_what in (([g_apart[0], {"id": 2, "text": "따뜻할うちにどうぞ。"}, g_apart[2]], "a word left there too"), (g_apart[:2], "a sentence without an answer")):
    asked, res = run([g_page, [{"id": 1, "text": g_word}], g_last], g_us, g_o)
    check(asked == 3 and res["units"]["1"]["tr"] == g_word and res["units"]["1"].get("faults") == ["foreign_script"] and not res["units"]["2"].get("faults"),
          f"... {g_what}: the answer with clearly fewer foreign letters, marked, no further question ({asked}, {res['units']})")
asked, res = run([g_page, [{"id": 1, "text": g_word}], RuntimeError("no answer")], g_us, g_o)
check(asked == 3 and res["units"]["1"]["tr"] == g_word and res["units"]["1"].get("faults") == ["foreign_script"] and res["units"]["2"]["tr"] == g_two["text"],
      f"... the last question fails: the page is kept, the line marked ({asked}, {res['units']})")
try:
    run([g_page, [{"id": 1, "text": g_word}], jobs_mod.Stopped()], g_us, g_o)
    check(False, "... a Stop there ends the page")
except jobs_mod.Stopped:
    check(True, "... a Stop there ends the page")
# (another line of the page lost a sentence: the first question has that one in sentences, this one whole)
g_long = "밤에 비가 많이 왔다. 아침에는 길이 젖어 있었다. 우리는 천천히 걸어서 학교에 갔다."
g_wet = ["夜に雨がたくさん降った。", "朝には道が濡れていた。", "私たちはゆっくり歩いて学校へ行った。"]
asked, res = run([[{"id": 1, "text": g_bad}, {"id": 2, "text": g_wet[0]}],
                  [{"id": 1, "text": g_word}] + [{"id": n + 2, "text": s} for n, s in enumerate(g_wet)], g_apart],
                 [g_us[0], {**g_us[1], "src": g_long}], g_o)
check(asked == 3 and [len(p) for p in model.pieces] == [2, 4, 3] and res["units"]["1"]["tr"] == "".join(x["text"] for x in g_apart)
      and res["units"]["2"]["tr"] == "".join(g_wet) and not any(v.get("faults") for v in res["units"].values()),
      f"... beside a line that lost a sentence: both are put right ({asked}, {[len(p) for p in model.pieces]}, {res['units']})")
asked, res = run([g_page, [{"id": 1, "text": "".join(x["text"] for x in g_apart)}]], g_us, g_o)
check(asked == 2 and not res["units"]["1"].get("faults"), f"... clean at the first question: no last one ({asked})")
asked, res = run([[{"id": 1, "text": "".join(x["text"] for x in g_apart)}, g_two]], g_us, g_o)
check(asked == 1, f"... a page without such letters: no question at all ({asked})")
asked, res = run([g_page, [{"id": 1, "text": g_word}], g_apart], [{**g_us[0], "kind": "sfx"}, g_us[1]], g_o)
check(asked == 2, f"... a sound effect: no last question ({asked})")
asked, res = run([g_page, [{"id": 1, "text": g_word}], g_apart], [{**g_us[0], "keep": True}, g_us[1]], g_o)
check(asked <= 2 and res["units"]["1"]["keep"] and not res["units"]["1"].get("faults"), f"... a line kept as drawn: no last question, no mark ({asked}, {res['units']['1']})")

# ---- ... and no clean answer at all: the first line stays unless another one is clearly better and as whole
g_none = [{"id": 1, "text": ""}, {"id": 2, "text": ""}, {"id": 3, "text": ""}]
for g_new, g_what in (("パンが焼けました。따뜻할うちにどうぞ。", "a sentence less"), ("パンが焼けました。따뜻할 때どうぞ。내일은 休みです。", "not clearly fewer"),
                      ("焼けた。따뜻할うち。休み。", "fewer letters of its own language than the first")):
    asked, res = run([g_page, [{"id": 1, "text": g_new}], g_none], g_us, g_o)
    check(res["units"]["1"]["tr"] == g_bad and res["units"]["1"].get("faults") == ["foreign_script"], f"... {g_what}: the first line stays, marked ({res['units']['1']})")
g_least = [g_apart[0], {"id": 2, "text": "温かい때にどうぞ。"}, g_apart[2]]
asked, res = run([g_page, [{"id": 1, "text": g_word}], g_least], g_us, g_o)
check(res["units"]["1"]["tr"] == "パンが焼けました。温かい때にどうぞ。明日は休みです。" and res["units"]["1"].get("faults") == ["foreign_script"],
      f"... the last answer has the fewest: that one, marked ({res['units']['1']})")
asked, res = run([[{"id": 1, "text": "비가 많이 오네요。"}, g_two], [{"id": 1, "text": "雨がたくさん오ね。"}]], [f_us[0], g_us[1]], g_o)
check(asked == 2 and res["units"]["1"]["tr"] == "雨がたくさん오ね。" and res["units"]["1"].get("faults") == ["foreign_script"],
      f"... a line of one sentence too, without a question more ({asked}, {res['units']['1']})")
asked, res = run([g_page, [{"id": 1, "text": g_word}], g_none], [{**g_us[0], "kind": "sfx"}, g_us[1]], g_o)
check(res["units"]["1"]["tr"] == g_bad, f"... a sound effect stays as it is ({res['units']['1']})")
m_us = [{"id": 1, "kind": "text", "bubble": 0, "src": "달빛제과 빵이 다 구워졌어요. 따뜻할 때 드세요. 내일은 쉽니다."}, g_us[1]]
m_first = {"lines": [{"id": 1, "text": "タルビッ製菓の" + g_bad}, g_two], "names": [{"src": "달빛제과", "tr": "タルビッ製菓"}]}
for m_names, m_want in (([{"src": "달빛제과", "tr": "タルピ製菓"}], "タルビッ製菓の" + g_word), ([], "タルビッ製菓の" + g_bad)):
    asked, res = run([m_first, {"lines": [{"id": 1, "text": "タルピ製菓の" + g_word}], "names": m_names}, g_none], m_us, g_o)
    check(res["units"]["1"]["tr"] == m_want and res["units"]["1"].get("faults") == ["foreign_script"],
          f"... with a name spelled otherwise: only with the agreed spelling in it ({res['units']['1']})")
check(not checks.fewer_foreign("雨です。", "雨です。", "ja") and checks.fewer_foreign("비가 와요.", "비가 雨です.", "ko")
      and not checks.fewer_foreign("Идёт rain.", "Идёт rain дождь.", "ru"), "fewer_foreign: nothing foreign, or none it can count: no")

# ---- ... and a clean answer that spells an agreed name its own way: taken, with the agreed spelling
n_src = "달빛제과 빵이 다 구워졌어요. 내일은 쉽니다."
n_us = [{"id": 1, "kind": "text", "bubble": 0, "src": n_src}, g_us[1]]
n_first = {"lines": [{"id": 1, "text": "タルビッ製菓のパンが焼けました。내일은 休みです。"}, g_two], "names": [{"src": "달빛제과", "tr": "タルビッ製菓"}]}
n_line = [{"id": 1, "text": "タルピ製菓のパンが焼けました。明日は休みです。"}]
asked, res = run([n_first, {"lines": n_line, "names": [{"src": "달빛제과", "tr": "タルピ製菓"}]}], n_us, g_o)
check(asked == 2 and res["units"]["1"]["tr"] == "タルビッ製菓のパンが焼けました。明日は休みです。" and not res["units"]["1"].get("faults")
      and res["names"].get("달빛제과") == "タルビッ製菓", f"a clean answer with the name spelled otherwise: taken, the agreed spelling in it ({asked}, {res})")
asked, res = run([n_first, {"lines": n_line, "names": []}], n_us, g_o)
check(res["units"]["1"]["tr"] == n_first["lines"][0]["text"] and res["units"]["1"].get("faults") == ["foreign_script"],
      f"... the answer does not say which words are the name: the line stays, marked ({asked}, {res['units']['1']})")
from transapp.names import respelled  # noqa: E402
for r_text, r_was, r_now, r_dst, r_want in (
        ("タルピ製菓です。", "タルピ製菓", "タルビッ製菓", "ja", "タルビッ製菓です。"),
        ("アンナとアン。", "アン", "アンヌ", "ja", "アンナとアンヌ。"),                    # not inside a longer word
        ("미나가 왔다.", "미나", "민아", "ko", "민아가 왔다."), ("미나가 왔다.", "미나", "민안", "ko", "미나가 왔다."),   # the particle would be wrong
        ("I met an Orlan and Orlando.", "Orlan", "Orlen", "en", "I met an Orlen and Orlando."),
        ("I met an Orlan.", "Orlan", "Torlan", "en", "I met an Orlan.")):
    r_got = respelled(r_text, ["name:X"], {"X": r_was}, {"X": r_now}, r_dst)
    check(r_got == r_want, f"respelled, {r_dst}: {r_want!r} ({r_got!r})")
check(respelled("タルピ", ["source_script"], {"X": "タルピ"}, {"X": "タルビ"}, "ja") == "タルピ", "respelled: nothing without a name fault")

# ---- the mark reaches the lettered page's report (add_trans_faults copies the trans file's marks) and is cleared again
from transapp import jobs as _j  # noqa: E402
tp = os.path.join(root, "trans", "001.json")
fp = os.path.join(root, "out", "001_fit.json")
os.makedirs(os.path.dirname(tp), exist_ok=True)
os.makedirs(os.path.dirname(fp), exist_ok=True)
with open(tp, "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": src_kr, "tr": one, "faults": ["dropped"]}}}, f, ensure_ascii=False)
with open(fp, "w", encoding="utf-8") as f:
    json.dump({"1": {"text": one}}, f, ensure_ascii=False)
_j.add_trans_faults(tp, fp)
fit = json.load(open(fp, encoding="utf-8"))
check(fit["1"].get("faults") == ["dropped"], f"the lettered page's report shows the drop mark ({fit['1'].get('faults')})")
with open(tp, "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": src_kr, "tr": whole}}}, f, ensure_ascii=False)
_j.add_trans_faults(tp, fp)
fit = json.load(open(fp, encoding="utf-8"))
check("faults" not in fit["1"], f"a hand edit that puts the sentence back clears it ({fit['1'].get('faults')})")
check("foreign_script" in _j.TRANS_FAULTS and "foreign_script" in _j.LETTERED_FAULTS, "so is foreign_script, and a line kept as drawn loses it")
check("dropped" in _j.TRANS_FAULTS, "dropped is a fault the trans file owns (so a stale mark is cleared)")

# ---- the retry asks with the reason named (the model is told a sentence may be missing)
m = Model([short, apart])
jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
seen = []
_orig = m.complete
def _spy(messages, **kw):
    seen.append(messages)
    return _orig(messages, **kw)
m.complete = _spy
jobs._translate_page("x", "001", units, {}, "", opts)
check(any("left out" in str(mm).lower() for mm in seen), "the retry tells the model a sentence may have been left out")

# ---- a page whose lines moved is a shift, not a drop: the piece that reads short there carries no drop mark (the page
# re-ask is the repair, then the pieces in question alone; a line retry for the same disorder would answer the wrong piece)
two = [{"id": 1, "kind": "text", "bubble": 0, "src": "오후 2:15"},
       {"id": 2, "kind": "text", "bubble": 1, "src": src_kr}]
# each line copies its own piece's start (so the neighbour check sees nothing) but holds the other piece's words
shifted = [{"id": 1, "start": "오후 2", "text": one},
           {"id": 2, "start": "밤에 비", "text": "2:15 PM"}]
asked, res = run([shifted, shifted], two)
marks = {k: (res["units"][k].get("faults") or []) for k in ("1", "2")}
check("shift" in marks["1"], f"a line holding a neighbour's words carries the shift mark ({marks})")
check(not any("dropped" in v for v in marks.values()),
      f"…and a page that moved carries no drop mark on its short pieces ({marks})")
check(asked == 4, f"…and its repair is the page re-ask, then each of the two pieces alone, once ({asked})")

# ---- the redo path: a line redone by hand is asked again on its own; a whole answer clears its mark, a short one keeps it
from tests.fake_llm import page_png  # noqa: E402

def redo(replies, tr_text, marks=("dropped",)):
    """A project with one laid-out page, its trans file holding `tr_text` marked for a redo, run through _translate_lines."""
    jobs = Jobs(cfg, Model(replies), None, start=False, recover=False, log=logs.append)
    jid = jobs.create("redo", [], [("1.png", page_png())], opts)
    for sub, obj in (("layout", {"units": [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}]}),
                     ("trans", {"units": {"1": {"src": src_kr, "tr": tr_text, "faults": list(marks), "redo": True}}})):
        d = jobs.path(jid, sub)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "001.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
    jobs._translate_lines(jid, "001")
    with open(os.path.join(jobs.path(jid, "trans"), "001.json"), encoding="utf-8") as f:
        return json.load(f)["units"]["1"]

_e = redo([short, apart], one)
check(_e["tr"] == whole and not _e.get("faults"), f"a redone line that comes back whole clears its drop mark ({_e})")
_e = redo([short, short], one)
check(_e["tr"] == one and _e.get("faults") == ["dropped"], f"a redone line still short keeps the mark ({_e})")
_alien = whole.replace("road", "ถนน")
_e = redo([[{"id": 1, "text": _alien}]], whole)
check(_e["tr"] == _alien and _e.get("faults") == ["foreign_script"], f"a redone line with foreign letters is marked ({_e})")
_e = redo([good], _alien, ["foreign_script"])
check(_e["tr"] == whole and not _e.get("faults"), f"... and one that comes back clean loses the mark ({_e})")

# ---- the switch BREAKS: a piece of several blocks with nothing printed between them is shown to the model with a line break
# there; the stored text and the checks do not change, and a page without such a place sends the same request as before
z_blocks = [{"id": 1, "src": "真奇怪"}, {"id": 2, "src": "你的鞋子都濕了"}, {"id": 3, "src": "果然是走河邊來的"}, {"id": 4, "src": "快進來。"},
            {"id": 5, "src": "外面很冷"}, {"id": 6, "src": "轟轟"}, {"id": 7, "src": "隆隆"}]
z_units = [{"id": 1, "kind": "text", "bubble": 1, "blocks": [1, 2, 3], "src": "真奇怪你的鞋子都濕了果然是走河邊來的"},
           {"id": 2, "kind": "text", "bubble": 1, "blocks": [4, 5], "src": "快進來。外面很冷"},
           {"id": 3, "kind": "sfx", "bubble": None, "blocks": [6, 7], "src": "轟轟隆隆"},
           {"id": 4, "kind": "text", "bubble": 1, "blocks": [5], "src": "外面很冷"}]
z_said = "真奇怪\n你的鞋子都濕了\n果然是走河邊來的"
z_opts = {"src": "zh-hant", "dst": "en", "picture": False}
check(translate.BREAKS is True, "breaks: switched on")
translate.BREAKS = False
_off = translate.user_text(z_units, "zh-hant", "en")
check(translate.with_breaks(z_units, z_blocks, "zh-hant") is z_units,
      "breaks: switched off, the pieces go on as they are")
translate.BREAKS = True
_was = json.dumps(z_units, ensure_ascii=False)
_b = translate.with_breaks(z_units, z_blocks, "zh-hant")
check([u.get("shown") for u in _b] == [z_said, None, None, None],
      f"breaks: only where nothing is printed between two blocks, no sound effect, no single block ({[u.get('shown') for u in _b]})")
check(json.dumps(z_units, ensure_ascii=False) == _was and [u["src"] for u in _b] == [u["src"] for u in z_units],
      "breaks: the page's own pieces and their stored text are not touched")
_t = translate.user_text(_b, "zh-hant", "en")
check(json.dumps(z_said, ensure_ascii=False) in _t and translate.BREAKS_HEAD in _t and "\\n" in translate.BREAKS_HEAD
      and translate.BREAKS_HEAD not in _off, "breaks: the request shows the break and says what it is")
_k = [{**_b[0], "wish": {"now": "How odd.\nYour shoes are wet.", "note": "kinder"}}]
check(translate.BREAKS_HEAD + translate.BREAKS_KEEP in translate.user_text(_k, "zh-hant", "en") and translate.BREAKS_KEEP not in _t
      and not any(translate.BREAKS_KEEP in translate.user_text(x, "zh-hant", "en") for x in (
          [{**_k[0], "wish": {"now": "How odd. Your shoes are wet.", "note": "kinder"}}], [{**_k[0], "shown": None}])),
      "breaks: asked again with a comment, a line with a typed break: the request says to keep it, and only then")
for _s, _p, _yes in (("ko", ["등장인물의 키", "하나: 162cm", "민호: 178cm"], True), ("ja", ["ステータス", "名前：ハナ", "レベル：5"], True),
                    ("ja", ["時刻は", "10:30"], False), ("ko", ["이상하네", "신발이 젖었잖아"], False)):
    _x = (" " if _s == "ko" else "").join(_p)
    _x = translate.with_breaks([{"id": 1, "kind": "text", "bubble": 1, "blocks": list(range(len(_p))), "src": _x}],
                               [{"id": i, "src": p} for i, p in enumerate(_p)], _s)
    _x = translate.user_text(_x, _s, "en")
    check((translate.BREAKS_HEAD + translate.BREAKS_LIST in _x) is _yes and (translate.BREAKS_LIST in _x) is _yes and translate.BREAKS_HEAD in _x,
          f"breaks: the request says to keep the rows only where a piece is a list ({_s}, {_p[0]}, {_yes})")
check(translate.BREAKS_LIST not in _t + _off, "breaks: a page without a list sends the same request")
check(translate.user_text(translate.with_breaks(z_units[1:], z_blocks, "zh-hant"), "zh-hant", "en")
      == translate.user_text(z_units[1:], "zh-hant", "en"), "breaks: a page without such a place sends the same request")


def seen(text, parts, lang="zh-hant"):
    u = [{"id": 1, "kind": "text", "bubble": 1, "blocks": list(range(1, len(parts) + 1)), "src": text}]
    return translate.with_breaks(u, [{"id": n, "src": p} for n, p in enumerate(parts, 1)], lang)[0].get("shown")


check(seen("비가 온다 어서 들어와", ["비가 온다", "어서 들어와"], "ko") == "비가 온다\n어서 들어와",
      "breaks: Korean, the space between two blocks becomes the break")
check(seen("雨だ早く入って", ["雨だ", "早く入って"], "ja") == "雨だ\n早く入って", "breaks: Japanese")
check(seen("It rains come in", ["It rains", "come in"], "en") is None, "breaks: a source written with marks is left alone")
for _m in "，、…～！。":
    check(seen("下雨了" + _m + "快進來", ["下雨了" + _m, "快進來"]) is None, f"breaks: something is printed there ({_m})")
check(seen("下兩了我們快進來吧", ["下雨了", "我們快進來吧"]) == "下兩了\n我們快進來吧",
      "breaks: a newer reading that differs elsewhere keeps the place")
check(seen("下雨子我們快進來吧", ["下雨了", "我們快進來吧"]) is None, "breaks: none where the letters at the place differ")
check(seen("下雨了我們快進來吧", ["下雨了", "快進來吧"]) is None, "breaks: none where the newer reading has words in between")
check(seen("完全不同的一句話", ["下雨了", "快進來吧"]) is None, "breaks: none in a text typed anew")
check(seen("雨" * 401, ["雨" * 200, "雨" * 201]) is None, "breaks: a very long piece is sent as it is")
check(seen("下雨了快進來", ["下雨了", None, "", "快進來"]) == "下雨了\n快進來", "breaks: a block without text is no place")
check(translate.with_breaks(z_units, None, "zh-hant") == z_units, "breaks: no layout, no break")
check(not translate.misplaced([{"id": 1, "start": "真奇怪\n你的", "text": "x"}, {"id": 2, "start": "快進來", "text": "y"}], _b),
      "breaks: a copied start that runs over the break is still the piece's own")
_cut, _whose = translate.by_sentence(translate.with_breaks(
    [{"id": 7, "kind": "text", "bubble": 1, "blocks": [1, 2, 4, 5], "src": "真奇怪你的鞋子都濕了。快進來。外面很冷"}],
    [{"id": 1, "src": "真奇怪"}, {"id": 2, "src": "你的鞋子都濕了。"}] + z_blocks[3:5], "zh-hant"), {7}, "zh-hant")
check([json.loads(p)["text"] for p in translate.pieces(_cut)] == ["真奇怪你的鞋子都濕了。", "快進來。", "外面很冷"],
      f"breaks: a piece asked sentence by sentence shows each sentence alone ({translate.pieces(_cut)})")
# through a page's translation: the model is shown the break, the stored line has the text without it
z_reply = [{"id": 1, "start": "真奇怪", "text": "How strange. Your shoes are all wet. So you did come along the river."},
           {"id": 2, "start": "快進來", "text": "Come in, quick. It's cold outside."}, {"id": 3, "start": "轟轟", "text": "RUMBLE"},
           {"id": 4, "start": "外面", "text": "It's cold outside."}]
_m = Model([z_reply])
_j = Jobs(cfg, _m, None, start=False, recover=False, log=logs.append)
os.makedirs(_j.path("brk", "layout"), exist_ok=True)
with open(os.path.join(_j.path("brk", "layout"), "001.json"), "w", encoding="utf-8") as f:
    json.dump({"blocks": z_blocks, "units": z_units}, f, ensure_ascii=False)
_r = _j._translate_page("brk", "001", z_units, {}, "", z_opts)
check(_m.asked == 1 and [p["text"] for p in _m.pieces[0]] == [u["src"] for u in z_units] and _r["units"]["1"]["src"] == z_units[0]["src"]
      and not {"shown", "seams"} & set(_r["units"]["1"]) and _r["units"]["1"]["tr"] == z_reply[0]["text"],
      f"breaks: a whole line: one request, without the break ({_m.pieces[0][0]}, {_r['units']['1']})")


# a line that looks a sentence short where two blocks meet without a mark: asked once more alone, the breaks shown
def page(replies, units=None, blocks=None, o=None, **more):
    m = Model(replies)
    m.texts = []
    ask = m.complete
    m.complete = lambda messages, *a, **k: (m.texts.append(messages[1]["content"] if isinstance(messages[1]["content"], str) else
                                                           "".join(x.get("text") or "" for x in messages[1]["content"])), ask(messages, *a, **k))[1]
    j = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    with open(os.path.join(j.path("brk", "layout"), "001.json"), "w", encoding="utf-8") as f:
        json.dump({"blocks": blocks or z_blocks, "units": units or z_units}, f, ensure_ascii=False)
    return m, j._translate_page("brk", "001", units or z_units, {}, "", o or z_opts, **more)


z_short = [{**z_reply[0], "text": "How strange. Your shoes are all wet..."}, *z_reply[1:]]
z_alone = [{"id": 1, "start": "真奇怪", "text": z_reply[0]["text"]}]
_m, _r = page([z_short, z_alone])
check(_m.asked == 2 and [p["text"] for p in _m.pieces[1]] == [z_said] and translate.BREAKS_HEAD in _m.texts[1]
      and translate.BREAKS_HEAD not in _m.texts[0] and _r["units"]["1"]["tr"] == z_reply[0]["text"] and not _r["units"]["1"].get("faults"),
      f"seams: a line without its last sentence is asked once more, alone and with the breaks, and the whole answer is taken ({_m.pieces[1:]}, {_r['units']['1']})")
check([_r["units"][str(n)]["tr"] for n in (2, 3, 4)] == [x["text"] for x in z_reply[1:]], "seams: the page's other lines stay as they are")
_m, _r = page([z_short, [{**z_alone[0], "text": "How strange, wet shoes."}]])
check(_m.asked == 2 and _r["units"]["1"]["tr"] == z_short[0]["text"] and not _r["units"]["1"].get("faults"),
      f"seams: an answer that is no fuller is not taken, nothing is asked a third time, and the line gets no mark ({_r['units']['1']})")
_m, _r = page([[{**z_reply[0], "text": "How strange."}, *z_reply[1:]], [{**z_alone[0], "text": "How strange. Wet shoes."}]])
check(_m.asked == 2 and _r["units"]["1"]["tr"] == "How strange. Wet shoes.", f"seams: of two short ones the one with more sentences ({_r['units']['1']})")
_m, _r = page([z_short[:1], z_alone], units=z_units[:1], same_page="快進來。 -> Come in.")
check(_m.asked == 2 and _r["units"]["1"]["tr"] == z_reply[0]["text"], f"seams: a line redone by hand has the same second question ({_m.asked}, {_r['units']['1']})")
# a fault weighs more than a seam: a line that came back empty or untranslated takes the second answer, also one that looks short
for _first, _why in (("", "empty"), (z_units[0]["src"], "untranslated")):
    _m, _r = page([[{**z_reply[0], "text": _first}, *z_reply[1:]], z_short[:1]])
    check(_m.asked == 2 and _r["units"]["1"]["tr"] == z_short[0]["text"], f"seams: a line that was {_why} is not kept for a short one ({_r['units']['1']})")
_m, _r = page([z_short, [{**z_alone[0], "text": z_units[0]["src"]}]])
check(_m.asked == 2 and _r["units"]["1"]["tr"] == z_short[0]["text"], f"seams: ... and a short one not for an untranslated one ({_r['units']['1']})")
# a line redone with a comment: a whole line that comes back short is what was asked for; one that was short before is asked once more
for _now, _n, _tr in ((z_reply[0]["text"], 1, z_short[0]["text"]), (z_short[0]["text"], 2, z_reply[0]["text"])):
    _m, _r = page([z_short[:1], z_alone], units=[{**z_units[0], "wish": {"now": _now, "note": "shorter, please"}}], same_page="快進來。 -> Come in.")
    check(_m.asked == _n and _r["units"]["1"]["tr"] == _tr, f"seams: a comment on the line {_now!r}: {_n} question(s) ({_m.asked}, {_r['units']['1']})")
translate.BREAKS = False
_m, _r = page([z_short, z_alone])
check(_m.asked == 1, "seams: switched off, no second question")
translate.BREAKS = True
# a list and a line whose own breaks a person set are shown with them at once
_lu = [{"id": 1, "kind": "text", "bubble": None, "blocks": [1, 2], "src": "하나: 162cm 민호: 178cm"}]
_lb = [{"id": 1, "src": "하나: 162cm"}, {"id": 2, "src": "민호: 178cm"}]
_m, _r = page([[{"id": 1, "start": "하나", "text": "Hana: 162 cm\nMinho: 178 cm"}]], units=_lu, blocks=_lb, o=opts)
check(_m.asked == 1 and _m.pieces[0][0]["text"] == "하나: 162cm\n민호: 178cm" and _r["units"]["1"]["tr"] == "Hana: 162 cm\nMinho: 178 cm",
      f"seams: a list is shown with its rows in the first request ({_m.pieces[0]}, {_r['units']['1']})")
_h = translate.held(translate.with_breaks([{**z_units[0], "wish": {"now": "How odd.\nYour shoes are wet.", "note": "kinder"}}, z_units[0]], z_blocks, "zh-hant"))
check([(u.get("shown"), u.get("seams")) for u in _h] == [(z_said, None), (None, z_said)], f"seams: a person's own breaks are shown at once ({_h})")
# which line looks short: only where a sentence can end at the seam, and only when it is too short for what is there
for _s, _d, _p, _t, _yes in (
        ("zh-hant", "en", z_said, "How strange. Your shoes are all wet...", True),
        ("zh-hant", "en", z_said, z_reply[0]["text"], False),
        ("zh-hant", "en", z_said, "How strange, your shoes are all wet, so you did come along the river after all.", False),
        ("ko", "en", "이상하네\n신발이 다 젖었잖아\n역시 강가로 왔구나", "How strange.", True),
        ("ko", "en", "이상하네\n신발이 다 젖었잖아\n역시 강가로 왔구나", "How strange. Your shoes are all wet. So you did come along the river.", False),
        ("ko", "en", "반복적으로\n상대방에게", "Repeatedly", False), ("ja", "en", "猫が\nまさか", "A cat?!", False),
        ("ja", "ko", "変だな\n靴がびしょ濡れだよ\nやっぱり川沿いを来たんだね", "이상하네.", True)):
    _u = {"id": 1, "kind": "text", "bubble": 1, "src": _p.replace("\n", " " if _s == "ko" else ""), "seams": _p}
    check(translate.seam_lost(_u, _t, _s, _d) is _yes, f"seams: {_s} -> {_d}, {_t!r}: {'short' if _yes else 'whole'}")
check(not translate.seam_lost({**z_units[0]}, "How strange.", "zh-hant", "en") and not translate.seam_lost({**z_units[0], "seams": z_said}, "", "zh-hant", "en"),
      "seams: no seam or no line, no question")
_cut, _whose = translate.by_sentence([{**z_units[1], "shown": "x\ny", "seams": "x\ny"}], {2}, "zh-hant")
check(len(_cut) == 2 and not any(u.get("shown") or u.get("seams") for u in _cut), "seams: a sentence asked alone has none")
os.makedirs(_j.path("brk", "layout"), exist_ok=True)
with open(os.path.join(_j.path("brk", "layout"), "001.json"), "w", encoding="utf-8") as f:
    json.dump({"blocks": z_blocks, "units": z_units}, f, ensure_ascii=False)
translate.BREAKS = False
_m = Model([z_reply])
_j = Jobs(cfg, _m, None, start=False, recover=False, log=logs.append)
_j._translate_page("brk", "001", z_units, {}, "", z_opts)
check(_m.pieces[0][0]["text"] == z_units[0]["src"], "breaks: switched off, the same page is sent as it is stored")
translate.BREAKS = True

# ---- a line break the model wrote in its answer: the line is stored as one line. The letterer takes a break in a line as a
# fixed new line, and only a person sets one. A space in a language written with spaces, nothing in one without
Z = [{"id": 1, "kind": "text", "bubble": 1, "src": "真奇怪你的鞋子都濕了"}]


def stored(text, dst, src="zh-hant"):
    return translate.collect({"lines": [{"id": 1, "text": text, "start": "真奇怪"}]}, Z, {"src": src, "dst": dst})["units"]["1"]["tr"]


for _l in langs.LANGS:
    _a, _b, _c = (x.strip() for x in SAID[_l])
    for _nl in ("\n", "\r\n", " \n ", "\n\n", "\u2028"):
        _t = stored(_a + _nl + _b + _nl + _c, _l, "ko" if _l == "zh-hant" else "zh-hant")
        check(_t == stored("".join(SAID[_l]), _l, "ko" if _l == "zh-hant" else "zh-hant") and len(_t.splitlines()) == 1,
              f"one line: {_l}, {_nl!r} ({_t!r})")
check(stored("I told you\nnot to stomp around!", "en") == "I told you not to stomp around!", "one line: inside a sentence, a space")
check(stored("繰り返し\nメッセージを送る", "ja") == "繰り返しメッセージを送る", "one line: inside a Japanese sentence, nothing")
check(stored("合言葉は\nOPEN\nDOOR\nだよ", "ja") == "合言葉はOPEN DOORだよ", "one line: two Latin words stay two words")
check(stored("\nHow strange.\n", "en") == "How strange.", "one line: a break before or after the line is nothing")
check(stored("How strange. Your shoes are wet.", "en") == "How strange. Your shoes are wet.", "one line: a line without a break is untouched")
# a list keeps its rows: run together they read as one sentence
for _t, _l in (("*Heights\nAnna: 172cm\nMaria: 163cm", "en"), ("STATUS\nName: Anna\nLevel 5: “Mage”", "en"), ("• Sword\n• Shield", "fr"), ("- Рис\n- Соль", "ru"),
               ("※身長\nアンナ：172cm\nマリア：163cm", "ja"), ("이름: 안나\n직업: 마법사", "ko")):
    check(stored(_t, _l, "ko" if _l != "ko" else "zh-hant") == _t, f"a list keeps its rows ({_l}, {stored(_t, _l, 'ko' if _l != 'ko' else 'zh-hant')!r})")
for _t in ("Listen:\ncome home.", "At 10:30\nor at 11:30\nshe comes.", "…Yes\n…No", "-- Well\n-- no", "Bye :)\nSee you :)", "He said: no\nand left."):
    check("\n" not in stored(_t, "en"), f"no list: one line ({stored(_t, 'en')!r})")
check(stored("・・・そう\n・・・だね", "ja").count("\n") == 0, "no list: dots of a pause")

# ... but two sentences never run together: where a sentence ends without a mark, Japanese and Chinese get a full stop. Only where
# the text as shown and the answer both say so; a row the model merely wrapped, a mark that is there, any doubt: nothing
def two(src, dst, shown, answer):
    u = [{"id": 1, "kind": "text", "bubble": 1, "src": shown.replace("\n", " " if src == "ko" else ""), "shown": shown}]
    return translate.collect({"lines": [{"id": 1, "text": answer}]}, u, {"src": src, "dst": dst})["units"]["1"]["tr"]


for _s, _d, _shown, _said, _why in (
        ("ko", "ja", "커다란 시계탑이 있었다\n종소리는 바다까지 닿았다", "大きな時計塔があった\n鐘の音は海まで届いた", "told"),
        ("ko", "ja", "방금 들었어\n지붕 위에서 났어", "今、聞こえたわ\n屋根の上から", "spoken"),
        ("ko", "ja", "이상하네\n신발이 젖었잖아\n강가로 왔구나", "変だな\n靴が濡れてるじゃないか\n川沿いを来たんだな", "three sentences"),
        ("ko", "ja", "할머니가 그러셨어\n시계탑 열쇠는 고양이가 갖고 있다고", "おばあちゃんが言ってたんだ\n時計塔の鍵は猫が持ってるって", "the next begins with a word for a clock"),
        ("ko", "ja", "어서 들어와\n밖은 추우니까", "早く入って\n外は寒いから", "a request and its reason"),
        ("ko", "ja", "여기 앉아 주세요\n차를 가져올게요", "ここに座って\nお茶を持ってくるね", "a request in both"),
        ("zh-hans", "ja", "钥匙在我这里\n你在哪里找到它", "鍵は私が持っています\nどこで見つけたの", "a polite form"),
        ("ko", "zh-hans", "커다란 시계탑이 있었다\n종소리는 바다까지 닿았다", "那里有一座很高的钟楼\n钟声一直传到海边", "into Simplified Chinese"),
        ("ko", "zh-hant", "창문으로 들어가자\n문이 잠겼어", "從窗戶進去吧\n門鎖上了", "into Traditional Chinese"),
        ("ja", "zh-hans", "この鍵は私のです\nどこで見つけたの", "这把钥匙是我自己带来\n你在哪里找到它", "a polite form as the source")):
    _t = two(_s, _d, _shown, _said)
    check(_t == _said.replace("\n", "。"), f"two sentences: a full stop between them, {_why}: {_s} to {_d} ({_t!r})")
for _s, _d, _shown, _said, _why in (
        ("ko", "ja", "커다란 시계탑이 있었던\n마을에는 고양이가 있다", "大きな時計塔があった\n村には猫がいる", "a verb before its noun"),
        ("ko", "ja", "내가 어제 산\n빨간 우산을\n누가 가져갔어", "私が昨日買った\n赤い傘を\n誰が持っていったの", "a verb before its noun, an object"),
        ("ko", "ja", "문을 열어\n밖을 보았다", "ドアを開けて\n外を見た", "one thing after the other"),
        ("ko", "ja", "도망가 버리니까\n살며시 창문을 열어", "逃げちゃうから\nそっと窓を開けて", "a reason first"),
        ("ko", "ja", "하나도 먹지\n않았어", "一つも食べ\nなかったよ", "inside a word"),
        ("ko", "ja", "왠지\n졸려", "なんだか\n眠いな", "a word for how"),
        ("ko", "ja", "비가 그쳤다고\n말했어", "雨が止んだ\nと言ってたよ", "what was said"),
        ("ko", "ja", "커다란 시계탑이 있었다 종소리는 바다까지 닿았다", "大きな時計塔があった\n鐘の音は海まで届いた", "shown without a break: doubt"),
        ("ko", "ja", "옛날에\n커다란 시계탑이 있었다\n종소리도 들렸다", "昔、大きな時計塔があった\n鐘の音も聞こえた", "another number of rows: doubt"),
        ("ja", "zh-hans", "百年も生きてる\n猫に会った", "我遇见了一只\n活了一百年的猫", "a Japanese verb can stand before its noun: doubt"),
        ("ko", "zh-hans", "커다란 시계탑이 있었다\n고 한다", "据说那里有一座\n很高的钟楼", "inside a Chinese sentence"),
        ("ko", "zh-hant", "창밖에는\n검은 고양이가 있었다", "窗外有\n一隻黑貓", "a place first"),
        # words that only look like an end: at last, how long, your, early, please, till here
        ("ko", "ja", "드디어\n만났네", "ようやく\n会えたね", "드디어 and ようやく"),
        ("ko", "ja", "드디어\n시작이다", "いよいよ\n始まるぞ", "드디어 and いよいよ"),
        ("ko", "ja", "왠지\n졸려", "なんとなく\n眠い", "왠지 and なんとなく"),
        ("ko", "ja", "얼마나\n기다렸어", "どれくらい\n待ったの", "얼마나 and どれくらい"),
        ("ko", "ja", "어젯밤 네\n목소리를 들었어", "昨夜あなたの\n声を聞いたよ", "네 and あなたの"),
        ("ko", "ja", "이게 다\n너 때문이야", "これもぜんぶ\nお前のせいだ", "다 and ぜんぶ"),
        ("ko", "ja", "너무 오래\n기다렸지", "あまりに長く\n待ったね", "오래 and 長く"),
        ("ko", "ja", "여기까지\n왔으니까", "ここまで\n来たんだから", "까지 before a reason"),
        ("ko", "ja", "어제 산 바지\n어디 있어", "昨日買った\nズボンどこ", "a noun in 지"),
        ("ko", "ja", "밤새 울어\n서 눈이 부었어", "一晩中泣いた\nせいで目が腫れた", "an ending cut from its verb"),
        ("ko", "zh-hans", "누구나\n알고 있어", "每个人\n都知道", "누구나"),
        ("ko", "zh-hans", "비가 온다\n던데", "听说\n要下雨", "온다 던데"),
        ("ja", "zh-hans", "いよいよ\n始まる", "终于\n开始了", "いよいよ"),
        ("ja", "zh-hans", "どうぞ\nお入りください", "请\n进来", "どうぞ"),
        ("ja", "zh-hans", "わかりません\nでした", "我当时\n不明白", "ません でした"),
        ("ja", "zh-hans", "明日も来ます\nよね", "你明天也来\n对吧", "ます よね"),
        ("zh-hans", "ja", "请\n进来坐", "どうぞ\nお入りください", "请 and どうぞ")):
    _t = two(_s, _d, _shown, _said)
    check(_t == _said.replace("\n", ""), f"one sentence or doubt: nothing between the rows, {_why}: {_s} to {_d} ({_t!r})")
for _d, _a, _b in (("ja", "大きな時計塔があった", "鐘の音は海まで届いた"), ("zh-hans", "那里有一座很高的钟楼", "钟声一直传到海边"), ("zh-hant", "那裡有一座很高的鐘樓", "鐘聲一直傳到海邊")):
    for _m in "。！？…」』":
        _t, _want = (two("ko", _d, "커다란 시계탑이 있었다\n종소리는 바다까지 닿았다", _a + _m + _x + _b) for _x in ("\n", ""))
        check(_t == _want, f"a row that ends with {_m} gets no full stop ({_t!r})")
    check(not two("ko", _d, "커다란 시계탑이 있었다\n종소리는 바다까지 닿았다", _a + "\n" + _b).endswith("。"), f"none at the end of the line ({_d})")
check(two("ko", "en", "커다란 시계탑이 있었다\n종소리는 바다까지 닿았다", "There was a big clock tower\nIts bell was heard at sea") == "There was a big clock tower Its bell was heard at sea",
      "a language with spaces: a space, as before")

# a break written into the JSON as it is, not escaped (a model that answers without the JSON grammar): the answer is read all the same
_raw = json.dumps({"lines": [{"id": 1, "text": "How strange.\nYour shoes are wet.", "start": "真奇怪"},
                             {"id": 2, "text": "Come in.", "start": "快進來"}], "names": []}, ensure_ascii=False).replace("\\n", "\n")
for _what, _r in (("whole", _raw), ("with words round it", "Here it is:\n" + _raw + "\nDone."), ("cut off", _raw[:_raw.index('"names"')] + '"na')):
    _d = translate.parse_reply(_r)
    check(_d and [x["text"] for x in _d["lines"]] == ["How strange.\nYour shoes are wet.", "Come in."], f"a raw break, {_what}: every line is read ({_d})")

# the whole way of a page: its first answer, and the second question sentence by sentence
_n = [{"id": 1, "start": "밤에 비", "text": "It rained\nat night.\nIn the morning\nthe road was wet."}]
asked, res = run([_n])
check(asked == 1 and res["units"]["1"] == {"src": src_kr, "tr": whole, "keep": False}, f"a page's answer with breaks: one line, no mark, no second question ({asked}, {res['units']['1']})")
_n = [{"id": 1, "start": "밤에 비", "text": "It rained\nat night."}, {"id": 2, "start": "아침에", "text": "In the morning\nthe road was wet."}]
asked, res = run([short, _n])
check(asked == 2 and res["units"]["1"]["tr"] == whole and not res["units"]["1"].get("faults"),
      f"the second question sentence by sentence, breaks in its answers: one line ({asked}, {res['units']['1']})")
# a break a person typed is theirs: also when the line is asked again with a comment (the model is shown the line so far)
_w = lambda now: [{**Z[0], "wish": {"now": now, "note": "a little kinder, please"}}]   # noqa: E731
_say = {"lines": [{"id": 1, "text": "How odd.\nYour shoes are wet, dear.", "start": "真奇怪"}]}
for _now, _want in (("How strange.\nYour shoes are wet.", "How odd.\nYour shoes are wet, dear."), ("How strange. Your shoes are wet.", "How odd. Your shoes are wet, dear.")):
    _t = translate.collect(_say, _w(_now), {"src": "zh-hant", "dst": "en"})["units"]["1"]["tr"]
    check(_t == _want, f"asked again with a comment: a break stays only where the line so far has one ({_t!r})")
for _l, _a, _b in (("ja", "お腹すいた？", "これ食べて"), ("zh-hans", "你肚子饿了", "把这个吃了吧"), ("zh-hant", "你肚子餓了", "……把這個吃了吧"), ("ko", "배고프지?", "이거 먹어")):
    _t = translate.collect({"lines": [{"id": 1, "text": _a + "\n" + _b}]}, _w(_a + "\n" + _b), {"src": "en", "dst": _l})["units"]["1"]["tr"]
    check(_t == _a + "\n" + _b, f"... in {_l} too ({_t!r})")
for _l, _t in (("ja", "身長\nアンナ：高い\nマリア：低い"), ("zh-hans", "身高\n安娜：很高\n玛丽：很矮"), ("zh-hant", "身高\n安娜：很高\n瑪麗：很矮")):
    check(stored(_t, _l, "ko") == _t, f"a list without Latin letters keeps its rows ({_l}, {stored(_t, _l, 'ko')!r})")
check(translate.strip_tag("How strange.\nYour shoes are wet.") == "How strange.\nYour shoes are wet.", "a typed break stays")

check.done()

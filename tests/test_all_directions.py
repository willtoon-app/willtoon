# SPDX-License-Identifier: AGPL-3.0-only
"""Every direction the app offers (langs.pairs(): 15 sources, 14 targets each) through every place of the engine that looks
something up by language: all checks of checks.py, the request to the translator, a direction's rules, the page step
itself (jobs._translate_page) and the letterer. A language left out of a table breaks here, not in a person's project
(an English page into French, Indonesian, Italian, Polish or Vietnamese once ended the whole project).

A new check in checks.py is run here by itself: its parameters are filled in by name (VALUES below); a name this test does
not know fails it, so whoever adds one says what it is. Made-up text only; no model, no GPU.
Usage: <python> tests/test_all_directions.py"""
import inspect
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import checks, langs, page_lang, presets, translate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.worker import fonts, letter_h, letter_spec, letter_v, typeset  # noqa: E402

check = Check()

# the same nine pieces of a made-up story in every language: a caption, balloons of two or three sentences, a name with a
# title, a clock, a very short one, one with a heart, a sound effect
KINDS = ('caption', 'bubble', 'bubble', 'bubble', 'bubble', 'bubble', 'bubble', 'bubble', 'sfx')
TEXTS = {
    "en": [
        "Autumn had come to the harbor. The whole street smelled of warm bread.",
        "You're soaked! Come inside before you catch a cold.",
        "I counted the steps. There are ninety-two. We're only halfway up.",
        "Captain Orlo! Mr. Bell is looking for you.",
        "Dr. Haas left at 7:30. He won't be back until Monday.",
        "Don't worry. I have matches. Hold my hand and count to ten.",
        "Huh? No.",
        "I love this cake ♥ Can I have another piece? ♥",
        "CREAK",
    ],
    "de": [
        "Der Herbst war im Hafen angekommen. Die ganze Straße roch nach warmem Brot.",
        "Du bist klitschnass! Komm rein, bevor du dich erkältest.",
        "Ich hab die Stufen gezählt. Es sind zweiundneunzig. Wir sind erst halb oben.",
        "Kapitän Orlo! Herr Bell sucht Sie.",
        "Doktor Haas ist um 7:30 los. Er kommt erst Montag zurück.",
        "Keine Angst. Ich hab Streichhölzer. Halt meine Hand und zähl bis zehn.",
        "Hä? Nein.",
        "Ich liebe diesen Kuchen ♥ Krieg ich noch ein Stück? ♥",
        "KNARRR",
    ],
    "es": [
        "El otoño había llegado al puerto. Toda la calle olía a pan caliente.",
        "¡Estás empapado! Pasa antes de que te resfríes.",
        "Conté los escalones. Hay noventa y dos. Apenas vamos por la mitad.",
        "¡Capitán Orlo! El señor Bell lo busca.",
        "El doctor Haas se fue a las 7:30. No vuelve hasta el lunes.",
        "No te preocupes. Tengo cerillas. Tómame de la mano y cuenta hasta diez.",
        "¿Eh? No.",
        "Me encanta este pastel ♥ ¿Me das otro trozo? ♥",
        "CRIIIC",
    ],
    "fr": [
        "L'automne était arrivé au port. Toute la rue sentait le pain chaud.",
        "Tu es trempé ! Rentre avant d'attraper froid.",
        "J'ai compté les marches. Il y en a quatre-vingt-douze. On est seulement à la moitié.",
        "Capitaine Orlo ! Monsieur Bell vous cherche.",
        "Le docteur Haas est parti à 7:30. Il ne rentre pas avant lundi.",
        "T'inquiète pas. J'ai des allumettes. Tiens-moi la main et compte jusqu'à dix.",
        "Hein ? Non.",
        "J'adore ce gâteau ♥ Je peux en avoir une autre part ? ♥",
        "CRIIIC",
    ],
    "id": [
        "Musim gugur telah tiba di pelabuhan. Sepanjang jalan berbau roti hangat.",
        "Kamu basah kuyup! Masuk dulu sebelum masuk angin.",
        "Aku hitung anak tangganya. Ada sembilan puluh dua. Kita baru setengah jalan.",
        "Kapten Orlo! Tuan Bell mencari Anda.",
        "Dokter Haas berangkat jam 7:30. Beliau baru kembali hari Senin.",
        "Jangan khawatir. Aku punya korek api. Pegang tanganku dan hitung sampai sepuluh.",
        "Hah? Nggak.",
        "Aku suka banget kue ini ♥ Boleh minta sepotong lagi? ♥",
        "KRIIIT",
    ],
    "it": [
        "L'autunno era arrivato al porto. Tutta la strada profumava di pane caldo.",
        "Sei fradicio! Entra prima di prenderti un raffreddore.",
        "Ho contato i gradini. Sono novantadue. Siamo solo a metà.",
        "Capitano Orlo! Il signor Bell la cerca.",
        "Il dottor Haas è partito alle 7:30. Non tornerà prima di lunedì.",
        "Non preoccuparti. Ho i fiammiferi. Dammi la mano e conta fino a dieci.",
        "Eh? No.",
        "Adoro questa torta ♥ Posso averne un'altra fetta? ♥",
        "SCRIIK",
    ],
    "ja": [
        "港に秋がやって来た。通りじゅうが焼きたてのパンの匂いに包まれていた。",
        "びしょ濡れじゃない！風邪ひく前に中に入って。",
        "階段を数えたよ。九十二段ある。まだ半分だよ。",
        "オルロ船長！ベルさんがお呼びですよ。",
        "ハース先生は7:30に出たよ。月曜日まで戻らないって。",
        "心配しないで。マッチ持ってるから。手をつないで、十まで数えて。",
        "えっ？ううん。",
        "このケーキ大好き ♥ もう一つもらっていい？ ♥",
        "ギイイ",
    ],
    "ko": [
        "항구에 가을이 찾아왔다. 거리마다 따뜻한 빵 냄새가 가득했다.",
        "흠뻑 젖었잖아! 감기 걸리기 전에 들어와.",
        "계단을 세어 봤어. 아흔두 칸이야. 아직 절반밖에 못 올라왔어.",
        "올로 선장님! 벨 씨가 찾으세요.",
        "닥터 하스는 7:30에 떠나셨어. 월요일 전엔 안 돌아오셔.",
        "걱정 마. 나한테 성냥 있어. 내 손 잡고 열까지 세.",
        "어? 아니.",
        "이 케이크 너무 맛있어 ♥ 하나 더 먹어도 돼? ♥",
        "끼이익",
    ],
    "pl": [
        "Do portu przyszła jesień. Cała ulica pachniała ciepłym chlebem.",
        "Cały przemokłeś! Wchodź, zanim się przeziębisz.",
        "Policzyłem schody. Jest ich dziewięćdziesiąt dwa. Jesteśmy dopiero w połowie.",
        "Kapitanie Orlo! Szuka pana pan Bell.",
        "Doktor Haas wyjechał o 7:30. Wróci dopiero w poniedziałek.",
        "Nie martw się. Mam zapałki. Złap mnie za rękę i licz do dziesięciu.",
        "Hę? Nie.",
        "Uwielbiam to ciasto ♥ Mogę jeszcze kawałek? ♥",
        "SKRZYP",
    ],
    "pt": [
        "O outono chegou ao porto. A rua inteira cheirava a pão quentinho.",
        "Você tá encharcado! Entra antes que pegue um resfriado.",
        "Eu contei os degraus. São noventa e dois. Ainda estamos na metade.",
        "Capitão Orlo! O senhor Bell tá procurando o senhor.",
        "O doutor Haas saiu às 7:30. Ele só volta na segunda.",
        "Não se preocupa. Eu tenho fósforos. Segura a minha mão e conta até dez.",
        "Hã? Não.",
        "Eu amo esse bolo ♥ Posso pegar outro pedaço? ♥",
        "CRÉÉÉC",
    ],
    "ru": [
        "Осень пришла в гавань. Вся улица пахла тёплым хлебом.",
        "Ты весь промок! Заходи, пока не простудился.",
        "Я посчитал ступеньки. Их девяносто две. Мы только на полпути.",
        "Капитан Орло! Вас ищет мистер Белл.",
        "Доктор Хаас уехал в 7:30. Он вернётся только в понедельник.",
        "Не бойся. У меня есть спички. Возьми меня за руку и считай до десяти.",
        "А? Нет.",
        "Обожаю этот торт ♥ Можно ещё кусочек? ♥",
        "СКРИП",
    ],
    "uk": [
        "У гавань прийшла осінь. Уся вулиця пахла теплим хлібом.",
        "Ти геть промок! Заходь, поки не застудився.",
        "Я порахував сходинки. Їх дев'яносто дві. Ми лише на півдорозі.",
        "Капітане Орло! Вас шукає містер Белл.",
        "Лікар Хаас поїхав о 7:30. Він повернеться лише в понеділок.",
        "Не хвилюйся. У мене є сірники. Тримай мене за руку й рахуй до десяти.",
        "Га? Ні.",
        "Обожнюю цей торт ♥ Можна ще шматочок? ♥",
        "РИП",
    ],
    "vi": [
        "Mùa thu đã về nơi bến cảng. Cả con phố thơm mùi bánh mì ấm nóng.",
        "Cậu ướt sũng rồi kìa! Vào nhà đi kẻo cảm lạnh đấy.",
        "Tớ đếm bậc thang rồi. Có chín mươi hai bậc. Bọn mình mới đi được nửa đường.",
        "Thuyền trưởng Orlo! Ông Bell đang tìm ông.",
        "Bác sĩ Haas đi lúc 7:30 rồi. Thứ Hai bác ấy mới về.",
        "Đừng lo. Tớ có diêm đây. Nắm tay tớ rồi đếm đến mười nhé.",
        "Hả? Không.",
        "Tớ mê bánh này lắm ♥ Cho tớ thêm miếng nữa được không? ♥",
        "KÉÉÉT",
    ],
    "zh-hans": [
        "秋天来到了港口。整条街都飘着热面包的香味。",
        "你全身都湿透了！快进来，别着凉了。",
        "我数了台阶。一共九十二级。我们才爬了一半。",
        "奥洛船长！贝尔先生找您。",
        "哈斯医生7:30就走了。要到星期一才回来。",
        "别怕。我有火柴。拉着我的手，数到十。",
        "啊？没有。",
        "这个蛋糕好好吃 ♥ 能再给我一块吗？ ♥",
        "嘎吱",
    ],
    "zh-hant": [
        "秋天來到了港口。整條街都飄著熱麵包的香味。",
        "你全身都濕透了！快進來，別感冒了。",
        "我數了階梯。總共九十二階。我們才爬到一半。",
        "奧洛船長！貝爾先生在找您。",
        "哈斯醫生7:30就走了。要到禮拜一才會回來。",
        "別擔心。我有火柴。牽著我的手，數到十。",
        "蛤？沒有。",
        "這個蛋糕好好吃 ♥ 可以再給我一塊嗎？ ♥",
        "嘎吱",
    ],
}
ALL = [(s, d) for s in langs.LANGS for d in langs.LANGS if s != d]
LATIN = [c for c in langs.LANGS if langs.target(c).script == "latin"]
# one plain sentence each, left as it was in a line of another language
LEFT = {
    "en": "The road is long and you are late",
    "de": "Der Weg ist lang und wir sind müde",
    "es": "El niño está muy cansado pero quiere seguir",
    "fr": "Nous sommes dans une rue très sombre",
    "id": "Aku tidak tahu siapa yang datang dengan kamu",
    "it": "Questa strada è molto lunga e noi siamo stanchi",
    "pl": "Nie wiem, gdzie jest moja siostra",
    "pt": "O caminho é muito longo e você está com fome",
    "vi": "Tôi không biết anh ấy đang ở đâu",
}


def same(a, b):
    """The same words in both languages ("¿Eh? No." / "Eh? No.", CRAC): the check asks once more, which is no fault here."""
    return checks._norm(a) == checks._norm(b)


def broken(fn, over):
    """{"KeyError 'fr'": [what, …]} of the calls that raised."""
    out = {}
    for x in over:
        try:
            fn(*x)
        except Exception as e:      # noqa: BLE001  (any error here ends a project)
            out.setdefault(f"{type(e).__name__} {e}", []).append(">".join(str(v) for v in x[:2]))
    return out


def said(out):
    return "; ".join(f"{k}: {len(v)} times ({', '.join(sorted(set(v))[:24])})" for k, v in out.items())


check(sorted(ALL) == sorted(langs.pairs()) and set(TEXTS) == set(langs.LANGS) and len({len(v) for v in TEXTS.values()}) == 1,
      f"every direction the app offers has its text here ({len(ALL)})")

# ---- 1. the tables every language must be in
for name in ("NAMES", "NATIVE", "SOURCES", "TARGETS"):
    lacks = [c for c in langs.LANGS if c not in getattr(langs, name)]
    check(not lacks, f"langs.{name} holds every language {lacks or ''}")
lacks = [c for c in LATIN if not checks._STOP.get(c)]
check(not lacks, f"checks._STOP: a word list for every language in Latin letters {lacks or ''}")

# ---- 2. every check of checks.py, every direction, every piece
PIECES = [{"id": i, "kind": "sfx" if k == "sfx" else "text", "bubble": i if k == "bubble" else None, "caption": k == "caption"}
          for i, k in enumerate(KINDS, 1)]


def values(s, d, i, tr):
    """What each parameter of a check is, by its name."""
    src, kind = TEXTS[s][i], KINDS[i]
    u = dict(PIECES[i], src=src)
    both = [(a, b) for a, b in zip(TEXTS[s], TEXTS[d])]
    return {
        "src": src, "tr": tr, "was": src, "text": tr, "line": tr, "after": TEXTS[s][(i + 1) % len(TEXTS[s])], "src_lang": s, "dst_lang": d, "dst": d, "lang": d, "honorifics": "drop",
        "glossary": {TEXTS[s][3]: TEXTS[d][3]}, "locked": (), "held": (TEXTS[d][3],), "bubble": kind == "bubble", "sfx": kind == "sfx",
        "pairs": both, "near": both, "pieces": TEXTS[s], "script": langs.target(d).script, "c": checks.counts(tr), "faults": ["dropped"],
        "u": u, "entry": {"src": src, "tr": tr, "keep": kind == "sfx"}, "opts": {"src": s, "dst": d, "sfx": True},
        "finder": src, "now": src[:len(src) // 2], "reader": src, "big": src, "small": src[:4], "where": None, "inner": [0, 0, 9, 9], "outer": [0, 0, 99, 99], "vertical": False,
        "rows": [], "key": "h", "but": None, "copy": src[:len(src) // 2], "parts": [src[:len(src) // 2], src[len(src) // 2:]],
        "finders": [src[:len(src) // 2], src[len(src) // 2:]], "copies": [src[:len(src) // 3], src[len(src) // 3:]],
        "sep": langs.source(s).joiner, "others": [(checks._read_letters(x), checks._read_letters(x), n % 2 == 0) for n, x in enumerate(TEXTS[s]) if n != i],
        "page": {n: (checks._read_letters(x), *[checks._read_letters(TEXTS[s][n - 1] if n == i else x)] * 2, []) for n, x in enumerate(TEXTS[s])},
    }


mine = [(n, f) for n, f in vars(checks).items() if inspect.isfunction(f) and f.__module__ == checks.__name__ and not n.startswith("_")]
known = set(values("en", "ko", 0, ""))
new = {f"{n}({p})" for n, f in mine for p in inspect.signature(f).parameters if p not in known}
check(not new, f"every parameter of a check is known here {sorted(new) or ''}")
for name, f in mine:
    take = [p for p in inspect.signature(f).parameters if p in known]

    def one(s, d, i):
        # the honest line, the source given back as it was, and half of the line
        for tr in (TEXTS[d][i], TEXTS[s][i], TEXTS[d][i][:len(TEXTS[d][i]) // 2]):
            v = values(s, d, i, tr)
            f(**{p: v[p] for p in take})
            if "lang" in take:
                v["lang"] = s
                f(**{p: v[p] for p in take})
    out = broken(one, [(s, d, i) for s, d in ALL for i in range(len(KINDS))] if {"src_lang", "dst_lang"} <= set(take)
                 else [(s, "ko" if s != "ko" else "en", i) for s in langs.LANGS for i in range(len(KINDS))]
                 + [("en" if d != "en" else "ko", d, i) for d in langs.LANGS for i in range(len(KINDS))])
    check(not out, f"checks.{name}: every language {said(out)}")
wrong = [(s, d, i) for s, d in ALL for i in range(len(KINDS)) if checks.fewer_foreign(TEXTS[s][i], TEXTS[d][i], d)]
check(not wrong, f"checks.fewer_foreign: every direction: the piece's own text is never better than its translation {wrong[:3] or ''}")

# (two texts in one balloon: a copy that holds both stays as it is, one that holds only one of them gets the other back)
wrong = []
for s in langs.LANGS:
    one, two, sep = TEXTS[s][1], TEXTS[s][5], langs.source(s).joiner
    whole = sep.join((one, two))
    for copy in (whole, one, two):
        got = checks.nothing_lost(copy, whole, [one, two], sep)
        if got.split() != whole.split():
            wrong.append((s, copy == whole, got))
check(not wrong, f"checks.nothing_lost: every language: the text left out comes back, nothing else is touched {wrong[:3] or ''}")
# (two or three letters left out of a line: they come back in their place, or the copy stays as it is; never a third text)
wrong, back = [], {}
for s in langs.LANGS:
    sep = langs.source(s).joiner
    for text in TEXTS[s]:
        bits = text.split() if sep else list(text)
        for n in (1, 2, 3) if len(checks._read_letters(text)) > 3 else ():
            for i in range(len(bits) - n + 1):
                gone = sep.join(bits[i:i + n])
                if not (2 <= len(checks._read_letters(gone)) <= 3 and gone.replace(" ", "").isalnum()):
                    continue
                copy = sep.join(bits[:i] + bits[i + n:])
                got = checks.nothing_lost(copy, text, (), sep)
                back.setdefault(s, []).append(got == text)
                if checks._read_letters(got) not in (checks._read_letters(copy), checks._read_letters(text)):
                    wrong.append((s, copy, got))
check(not wrong, f"checks.nothing_lost: every language: a few letters left out come back in their place, or nothing changes {wrong[:3] or ''}")
few = {s: f"{sum(v)}/{len(v)}" for s, v in back.items()}
check(sum(map(sum, back.values())) > 0.85 * sum(map(len, back.values())), f"checks.nothing_lost: … and most lines are again as they were, marks and all {few}")

# (two balloons side by side: a copy that took the other one's words along loses them, a right copy stays as it is)
wrong = []
for s in langs.LANGS:
    sep = langs.source(s).joiner
    for i, k in ((1, 5), (5, 1), (6, 0), (3, 2)):
        own, other = TEXTS[s][i], TEXTS[s][k]
        rest = [(checks._read_letters(x), checks._read_letters(x), n == k) for n, x in enumerate(TEXTS[s]) if n != i]
        for copy in (own, sep.join((own, other)), sep.join((other, own))):
            got = checks.only_its_own(copy, own, rest, sep)
            if got != own:
                wrong.append((s, i, k, copy == own, got))
check(not wrong, f"checks.only_its_own: every language: the other balloon's words go, nothing else is touched {wrong[:3] or ''}")

# (the page's texts one piece too far, or two exchanged: each piece gets its own again; right copies stay)
wrong = []
for s in langs.LANGS:
    own = [checks._read_letters(x) for x in TEXTS[s]]
    for order in ([*range(1, len(own)), 0], [len(own) - 1, *range(len(own) - 1)], [5, 1, 2, 3, 4, 0, 6, 7, 8], [0, 1, 4, 3, 2, 5, 6, 7, 8], list(range(len(own)))):
        got = checks.in_the_wrong_piece({n: (own[n], own[k], own[k], []) for n, k in enumerate(order)})
        if got != {n: order.index(n) for n, k in enumerate(order) if n != k}:
            wrong.append((s, order, got))
check(not wrong, f"checks.in_the_wrong_piece: every language: every text back at its own piece, right ones stay {wrong[:3] or ''}")

# (a line beside the others of its page: its own words are never taken for theirs; the words of another piece are, whole or without their end;
# not asked of a piece of five letters or fewer: most of them may stand in a long text by chance, and then nothing changes)
wrong, missed = [], []
for s, d in ALL:
    page = list(zip(TEXTS[s], TEXTS[d]))
    for i, (src, line) in enumerate(page):
        rest = page[:i] + page[i + 1:]
        if checks.said_beside(src, line, rest):
            wrong.append((s, d, i))
        for k in (1, 2, 5):
            other = TEXTS[d][k]
            if i != k and len(checks._read_letters(src)) > 5 and not all(checks.said_beside(src, x, rest) for x in (other, other[:3 * len(other) // 4].rsplit(" ", 1)[0])):
                missed.append((s, d, i, k))
check(not wrong, f"checks.said_beside: every direction: an honest line is its own {wrong[:3] or ''}")
check(not missed, f"checks.said_beside: every direction: another piece's line, also without its end, is seen {len(missed)} {missed[:6] or ''}")

# ---- 3. what the line check says: nothing hard about an honest line, "source_lang" or "echo" about the source given back
wrong, missed = [], []
for s, d in ALL:
    for i, k in enumerate(KINDS):
        try:
            f = checks.line_faults(TEXTS[s][i], TEXTS[d][i], s, d, "drop", bubble=k == "bubble", sfx=k == "sfx")
        except KeyError:
            continue        # (told above)
        if checks.hard(f) and not same(TEXTS[s][i], TEXTS[d][i]):
            wrong.append((s, d, i, f))
check(not wrong, f"no hard fault on an honest line {wrong[:6] or ''}")
for s in LATIN:
    for d in LATIN:
        if s == d:
            continue
        try:
            seen = checks.echo("x", LEFT[s], s, d) == "source_lang"
            bad = [t for t in TEXTS[d] + [LEFT[d]] if checks.echo("x", t, s, d)]
        except KeyError:
            continue        # (told above)
        if not seen or bad:
            missed.append((s, d, seen, bad))
check(set(LEFT) == set(LATIN) and not missed, f"a line left in the source language is seen in every Latin-to-Latin direction, an honest one never {missed[:6] or ''}")
# laughter, a song, a shout: one word said again and again is no sign of the source language
again = [(t, s, d) for t in ("Ha ha ha!", "La la la...", "No, no, no!", "Ja, ja, ja!", "Da, da, da!", "Au, au, au!", "Ai, ai, ai!") for s in LATIN for d in LATIN
         if s != d and checks.echo("x", t, s, d)]
check(not again, f"one word said three times is never taken for the source language {again[:6] or ''}")
kept = checks._STOP.pop("fr", None)
try:
    out = broken(lambda s, d: checks.line_faults(TEXTS[s][1], TEXTS[d][1], s, d, "drop"), [p for p in ALL if "fr" in p])
finally:
    if kept:
        checks._STOP["fr"] = kept
check(not out, f"a language without a word list is not judged; it never ends a project {said(out)}")

# ---- 4. the request, the direction's rules, the tidying after it
US = {s: [dict(p, src=TEXTS[s][i]) for i, p in enumerate(PIECES)] for s in langs.LANGS}


def request(s, d):
    for hon in ("drop", "keep", "translate"):
        o = {"src": s, "dst": d, "honorifics": hon, "picture": False}
        t = translate.system_prompt(s, d, o)
        assert langs.NAMES[s] in t and langs.NAMES[d] in t and "{" + "src" + "}" not in t, "names"
        translate.page_messages(US[s], s, d, o, {TEXTS[s][3]: TEXTS[d][3]})
        translate.estimate_tokens(US[s], s, d, o)
        presets.prompt_part(s, d, hon)
        for t in TEXTS[d]:
            assert presets.polish(t, d, hon).strip(), "polish"


out = broken(request, ALL)
check(not out, f"the request to the translator in every direction {said(out)}")
KIND = {"hangul": "hang", "kana": "kana", "han": "han", "cyrillic": "cyr", "latin": "lat"}
taken = {c: page_lang.language(KIND[langs.target(c).script], TEXTS[c]) for c in langs.LANGS}
check(all(v in (c, "") for c, v in taken.items()), f"the language of a page is never taken for another one {taken}")
out = broken(lambda c, _x: (translate.read_system(c), page_lang.own_scripts(c), langs.source(c), checks.sentences(TEXTS[c][2], c)), [(c, "") for c in langs.LANGS])
check(not out, f"reading a page of every language {said(out)}")


# ---- 5. the page step itself, as a project runs it: an honest answer is taken at once, nothing asked twice, nothing lost
class Model:
    vision = False

    def __init__(self, s, d):
        self.asked = 0
        self.lines = [{"id": i, "start": TEXTS[s][i - 1][:6], "text": TEXTS[d][i - 1]} for i in range(1, len(KINDS) + 1)]

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        self.asked += 1
        return json.dumps({"lines": self.lines, "names": []}, ensure_ascii=False)


cfg = make_cfg(tmp_root("all_directions_"), "http://127.0.0.1:9")
again = []


def page(s, d):
    m = Model(s, d)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=lambda *_a: None)
    res = jobs._translate_page("x", "001", US[s], {}, "", {"src": s, "dst": d, "picture": False, "sfx": True})
    lost = [i for i, k in enumerate(KINDS, 1) if k != "sfx" and not res["units"][str(i)]["tr"]]
    twice = any(same(a, b) for a, b in zip(TEXTS[s], TEXTS[d]))
    if m.asked > 1 + twice or lost:
        again.append((s, d, m.asked, lost, {k: v.get("faults") for k, v in res["units"].items() if v.get("faults")}))


out = broken(page, ALL)
check(not out, f"a page of ordinary lines is translated in every direction {said(out)}")
check(not again, f"… with one request and every line there {again[:4] or ''}")


# ---- 6. the letterer: a face, the breaking of words, a floor for the size, every line whole
def bare(t):
    return "".join(c for c in t if c.isalnum())


def letter(c, _x):
    key = langs.default_font(c)
    assert fonts.font_file(key, c), "no face"
    assert not fonts.missing("".join(TEXTS[c]).replace("♥", ""), fonts.covering("".join(TEXTS[c]), key, c), c), "letters without a face"
    assert typeset.readable_floor(c, 1200) > 0
    letter_spec.lang_col(c)
    for t in TEXTS[c]:
        f = letter_h.fit(t, np.ones((260, 260), bool), key, c, 30, 9, phases=[(False, 9), (True, 9)], hyph=True)
        assert f and bare("".join(f["lines"])) == bare(t), "across: letters lost"
        for w in t.split():
            letter_h.between(w, c)
        if langs.target(c).script in ("kana", "han"):
            f = letter_v.fit(t, np.ones((400, 300), bool), key, c, 30, 9, phases=[(False, 9), (True, 9)])
            assert f, "down"


out = broken(letter, [(c, "") for c in langs.LANGS])
check(not out, f"lettering in every language {said(out)}")

check.done()

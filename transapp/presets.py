# SPDX-License-Identifier: AGPL-3.0-only
"""Translator presets per direction (3 sources x 8 targets = 24 pairs): the rules that depend on BOTH languages and a few
worked examples in the request's own form. The writing model is small, so what a good human translator of that pair knows
has to be said: how forms of address and speech levels map, who the dropped subject is, how names and numbers are written,
what a sound effect becomes, how long a line may get. Rules that depend on one language only stay in langs.py
(TARGETS[dst].rules, SOURCES[src].hint).

    PAIRS[(src, dst)] -> Pair(rules, examples, longer)
"""
import re
import unicodedata
from dataclasses import dataclass

from . import langs


@dataclass(frozen=True)
class Pair:
    rules: tuple        # lines of the system prompt for this direction
    examples: tuple     # (kind, source text, translation): the style wanted, shown in the request's own JSON form
    longer: float       # how many times the source's character count a line may reach before it no longer fits its bubble


# Said for every direction (after the shared rules of translate.SHARED)
COMMON = (
    "Sound effects: translate the sound or the feeling, not the letters; keep how strong it is (repeated letters, !!). "
    "Write the sound of what the picture shows making it (a wheel, a door, wind, a blow), not the nearest familiar word.",
    "A piece that starts or ends with a few meaningless letters is an OCR slip from the drawing next to it: translate "
    "the real line and leave those letters out. A word that makes no sense where it stands is an OCR slip too: take the "
    "nearest word (a letter or a stroke away) that fits the sentence and the picture, never translate the nonsense. A "
    "piece the reading cut short (it stops on a particle or half a word) becomes a whole line when the picture makes "
    "the end clear; never end a line on a dangling particle.",
    "Numbers exactly as printed: never add, complete or change a digit, and a vague amount (many, numerous) stays "
    "vague. Never join parts of a piece with \" | \" or "
    "bullets it does not have.",
    "Narration (a box that tells the reader the time, the place or what happens, with nobody speaking: \"Later…\", "
    "\"Meanwhile…\", \"When the guard had gone…\") keeps the project's one narration style, also when it is given as a "
    "bubble.",
    "Keep each piece's own words: each id is one bubble, never merged with another or left out, and its line translates "
    "what that piece says, whole, nothing from its neighbours. Only when a piece stops in the middle of a sentence that "
    "the next id finishes does its line end open (… or a comma) for the next to go on; every word of the piece is still "
    "translated in its own line, none moved to another id, nothing said twice. Only neighbours of the same kind go on like this: a speech or thought bubble is "
    "what a character says or thinks, never the rest of a caption.",
    "A piece that ends its own sentence (its own ending, ! or ?: a shout, a question, a cheer) is translated whole in "
    "its own line, which ends there too: nothing of it goes on in the next id, and it is never the rest of another "
    "piece's sentence, also when it stands between two halves of one (then that sentence goes on in the piece after "
    "it). Only a piece that stops mid-sentence is split, so that each half reads as natural words of the target "
    "language on its own (\"Late at night, keeping the neighbours\" / \"from getting any sleep.\"), never a fragment "
    "such as \"The act of\".",
    "A credit line (story / art, 글 / 그림, 作 / 画) keeps every role and every name in it; a name is kept by its sound "
    "even when it is short, odd or looks cut off.",
)

PAIRS = {
    ("ja", "ko"): Pair(
        rules=(
            "Address: さん -> 씨 (님 for customers and superiors); ちゃん / くん / no suffix -> the name alone, or with 아 / 야 "
            "between friends; 先輩 -> 선배; 先生 -> 선생님; お兄ちゃん / お姉ちゃん -> 오빠 / 형 / 언니 / 누나 by who is "
            "speaking (see the picture). Never write 상, 짱, 쿤, 사마.",
            "Speech level: です / ます -> 존댓말 (해요체; 합니다체 only in formal scenes), and one level for each speaker "
            "on every page; plain form -> 반말. Narration (it tells the reader, no character speaks) -> plain written "
            "style (-다), also when its box is given as a bubble.",
            "Sentence-final よ / ね / ぞ / わ / かな become Korean endings (-야, -지, -네, -거든, -려나), not extra words.",
            "Interjections: おい / こら -> 야 / 이봐; まって -> 거기 서 / 기다려; へえ -> 오 / 그래?; ぶつぶつ -> 중얼중얼 (음냐음냐 "
            "only for sleep talk). Who does what in a line without a subject comes from the picture, not from the speaker.",
            "Numbers in Arabic digits; punctuation ! ? ... ; quotes ' ' or \" \", never 「」 、 。.",
            "Keep every part of a piece: a repeated name, a short cry, a side word, a question, a \"don't worry\"; add "
            "no noun the source does not have and never say one thing twice.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "어, 진짜? 그럼 내일 또 올게!"),
            ("bubble", "あっ、ふうせんをはなしちゃった！", "앗, 풍선을 놓쳐 버렸어!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "야, 오랜만이야. 잘 지냈어? 자, 들어와."),
            ("bubble", "山田さん、お疲れ様です。", "야마다 씨, 수고하셨습니다."),
            ("bubble", "先輩…あの、これ…", "선배... 저기, 이거..."),
            ("bubble", "ふざけんな！！", "웃기지 마!!"),
            ("bubble", "こら、まって！どこへいくの", "얘, 거기 서! 어디 가!"),
            ("bubble", "あっ、まどがあいてる！", "앗, 창문이 열려 있어!"),
            ("bubble", "へへん、ぼくにまかせてよ", "헤헤, 나한테 맡겨."),
            ("bubble", "おじさん、だれですか？", "아저씨, 누구세요?"),
            ("caption", "それから三年が過ぎた。", "그로부터 3년이 흘렀다."),
            ("sfx", "ドキドキ", "두근두근"),
            ("sfx", "ドン！！", "쾅!!"),
            ("sfx", "ガラッ", "드르륵"),
        ), longer=1.3),
    ("ja", "en"): Pair(
        rules=(
            "Japanese leaves out the subject: supply I / you / he / she / they / we from the picture and the lines around; "
            "do not write \"it\" where a person is meant. \"I\" is not the default: in a scolding, an order or a mocking "
            "(…するな, …しろ, …め) the one who acts is the listener; surprise or praise (…には驚いた) is mostly about "
            "someone else's deed; a character reading a file, a letter or a sign aloud says its words, in the third person "
            "(a closing と… or か… marks it; \"…は初めて\" read from a file is about that person: \"new to …\", no "
            "\"my\"). In a scolding the clause before it (…するのに, …するたびに, …する時) has the same actor as the "
            "scolded act: the listener. When neither the picture nor the lines show who acts, name nobody wrongly: "
            "an order, \"you\" for the listener, or a noun (\"every time there's a test\"), never \"I\" by default.",
            "Set phrases and idioms by what they mean, never word by word (顔が広い = knows everyone; 手を焼く = can't "
            "handle; 気が気でない = worried sick); check that the English words do not make another English idiom with "
            "another meaning.",
            "Sentence-final よ / ね / ぞ / わ / かな become tone and word choice, not \"you know\" on every line.",
            "Interjections: えっ -> Huh? / What?; あの -> Um; うん -> Yeah; ううん -> No; はい -> Yes / Right / Okay by "
            "context; おい / こら -> Hey; まって -> Wait / Stop; へえ -> Oh?; ぶつぶつ -> mumble mumble. Stutters: "
            "W-wait..., I... I didn't...",
            "みんな / 全部 is everyone or all of it: choose by what the picture shows. Keep every part of a piece: a repeated "
            "name, a short cry, a side word.",
            "Narration captions in the past tense. Japanese is compact: say it in few English words, cut filler first.",
            "Names in the Japanese order only if the glossary has them so; numbers in digits; punctuation ! ? ... \" \".",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "Wait, really? Then I'll come back tomorrow!"),
            ("bubble", "お疲れ様です。", "Good work today."),
            ("bubble", "あの…これ…", "Um... this is..."),
            ("bubble", "ふざけんな！！", "Don't mess with me!!"),
            ("bubble", "しょうがないなあ", "Guess I've got no choice."),
            ("bubble", "ミスするたびにあやまるなよ", "Stop apologizing every time you slip up."),
            ("bubble", "このいじわるめ！", "You big meanie!"),
            ("bubble", "趣味は釣り…独身…ふむ", "Hobby: fishing... single... hmm."),
            ("bubble", "前職は運送会社…この町は初めて、と……", "Used to work for a delivery firm... new to this town... I see..."),
            ("bubble", "料理のたびに文句ばっかり言うな！", "Quit griping every time you cook!"),
            ("bubble", "テストのたびに泣くなって", "Quit crying every time there's a test."),
            ("bubble", "あっ、ふうせんをはなしちゃった！", "Oh no, I let go of the balloon!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "Hey, long time no see. How've you been? Come on in."),
            ("bubble", "こら、まって！", "Hey, wait!"),
            ("caption", "それから三年が過ぎた。", "Three years passed."),
            ("sfx", "ドキドキ", "THUMP THUMP"),
            ("sfx", "ドン！！", "BOOM!!"),
            ("sfx", "シャーッ", "WHOOSH"),
        ), longer=2.8),
    ("ko", "ja"): Pair(
        rules=(
            "Address: 씨 -> さん; 님 -> さん / 様, or the title alone (부장님 -> 部長, 선생님 -> 先生); 선배 -> 先輩; "
            "오빠 / 형 / 누나 / 언니 to a real brother or sister -> お兄ちゃん / 兄さん / お姉ちゃん / 姉さん, to anyone else -> "
            "the name with さん, or 先輩; the calling 아 / 야 after a name is dropped; a job title after a name (김 대리, "
            "박 과장) -> キム代理, パク課長.",
            "Speech level: 존댓말 (-요, -습니다) -> です・ます on every line of that speaker (no だよ in between); 반말 -> "
            "plain form. Narration captions (-다) -> plain style (だ / である / た).",
            "-아 / -어 드리다 (드릴게요, 해 드릴까요) = the speaker does it for the listener: してあげる / いたします / お〜します, "
            "never くれる. 'X 선물이야' said while handing X over = X is the present for the listener (Xをプレゼント).",
            "First person: a girl or a woman -> わたし / あたし; a child or a speaker you cannot tell -> leave the word out "
            "or わたし; 僕 / 俺 only for a boy or a man.",
            "Korean names in katakana by sound, family name first (김민수 -> キム・ミンス); a Korean place in katakana or its "
            "usual kanji alone, never with a reading in brackets.",
            "Everyday Korean is not taken word by word: a bill or fee that 많이 나오다 is high (高い); 인형 or 탈 worn by a "
            "person is a costume (着ぐるみ); 마트 -> スーパー.",
            "ㅋㅋ / ㅎㅎ -> ははは / ふふ (ｗ in a chat screen); ㅠㅠ / ㅜㅜ -> うう… / (泣); 헐 -> えっ / うそ; 대박 -> すごい / やばい.",
            "우리 before a noun means our / my (우리 엄마 -> うちの母さん, 우리 학교 -> うちの学校): never ウリ. Loanwords "
            "in their usual Japanese form (TV -> テレビ, 컴퓨터 -> パソコン, 아파트 -> マンション); 화이팅 / 파이팅 -> ファイト / "
            "頑張って. Set phrases by their meaning, not word by word.",
            "우리 X(들) at the start of a clause is its subject or owner (우리 애들 … = うちの子たち …), not the one spoken "
            "to; the one spoken to is shown by 아 / 야 / 여러분 or a name before a comma. In a chain of nouns the picture "
            "says who gives what to whom.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "えっ、ほんと？じゃあ明日また来るね！"),
            ("bubble", "생일 축하해! 고양이 쿠션 선물이야", "誕生日おめでとう！ネコのクッションをプレゼント！"),
            ("bubble", "우리 애들 학교 끝나기 전에 빨리 집에 가자!", "うちの子たちの学校が終わる前に、早く帰ろう！"),
            ("bubble", "조용히 좀 하라니까!!", "静かにしろって言ってるだろ！！"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "よし！じゃあ雨が降る前に早く帰ろう！！"),
            ("bubble", "출발~", "出発〜！"),
            ("bubble", "민수 씨, 수고하셨습니다.", "ミンスさん、お疲れ様でした。"),
            ("bubble", "선배... 저기, 이거...", "先輩…あの、これ…"),
            ("bubble", "웃기지 마!!", "ふざけんな！！"),
            ("bubble", "헐… 대박.", "うそ…すごっ。"),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "今月は電気代が高かったの。"),
            ("caption", "그로부터 3년이 흘렀다.", "それから三年が過ぎた。"),
            ("sfx", "두근두근", "ドキドキ"),
            ("sfx", "쾅!!", "ドン！！"),
        ), longer=1.3),
    ("ko", "en"): Pair(
        rules=(
            "Korean leaves out the subject: supply I / you / he / she / they / we from the picture and the lines around.",
            "Speech level (존댓말 / 반말) becomes word choice (sir, ma'am, please, formal or casual phrasing); never write "
            "\"-yo\" or \"-nim\".",
            "A job title after a name (김 대리, 박 과장님) -> Mr. / Ms. Kim, or the title once (Manager Park).",
            "Korean names romanised as usually written, family name first (김민수 -> Kim Min-su).",
            "ㅋㅋ / ㅎㅎ -> Haha / Hehe (lol in a chat screen); ㅠㅠ / ㅜㅜ -> Sob... (T_T in a chat screen); 헐 -> What?! / "
            "No way; 대박 -> Awesome / Whoa.",
            "우리 before a noun means my / our (우리 엄마 -> my mom); 화이팅 / 파이팅 -> Let's go! / You can do it! / Good "
            "luck! by the scene, never \"Fighting!\".",
            "'X 선물이야' said while handing X over = here's X, a present for you (X is the gift, not who gets it); -아 / -어 "
            "드리다 = the speaker does it for the listener (I'll explain it for you).",
            "Everyday Korean is not taken word by word: a bill or fee that 많이 나오다 is high / huge; 인형 or 탈 worn by a "
            "person is a costume (mascot suit), not a doll; 마트 -> supermarket. A Korean ~ at a line end is a playful tone: "
            "say it with words or !, never with ~.",
            "Narration captions (-다) in the past tense; numbers in digits; punctuation ! ? ... \" \".",
            "A label or list item keeps every noun it has (what is sent, to whom, where, by what means): '…하는 행위' "
            "(the act of …) in a list of acts -> '…ing …' with its object. 우리 X(들) at the start of a clause is its "
            "subject or owner (my / our X), not the one spoken to. In a chain of nouns the picture says who gives what "
            "to whom.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "Huh? Really? Then I'll come back tomorrow!"),
            ("bubble", "생일 축하해! 고양이 쿠션 선물이야", "Happy birthday! Here's a cat cushion, just for you!"),
            ("bubble", "우리 애들 학교 끝나기 전에 빨리 집에 가자!", "Let's hurry home before the kids get out of school!"),
            ("caption", "밤늦게 전화를 거는 행위", "Making phone calls late at night"),
            ("caption", "보호자 없는 어린이 수영장 이용 금지", "No pool use for children without a guardian"),
            ("caption", "글: 김하나 그림: 이두", "Story: Kim Ha-na / Art: Lee Du"),
            ("bubble", "조용히 좀 하라니까!!", "I said keep it down!!"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "Okay! Then let's hurry home before it rains!!"),
            ("bubble", "출발~", "Let's go!"),
            ("bubble", "수고하셨습니다.", "Good work today."),
            ("bubble", "헐… 대박.", "No way... that's crazy."),
            ("bubble", "웃기지 마!!", "Don't make me laugh!!"),
            ("bubble", "또 늦었네", "Late again, huh."),
            ("caption", "그로부터 3년이 흘렀다.", "Three years passed."),
            ("sfx", "두근두근", "THUMP THUMP"),
            ("sfx", "쾅!!", "BOOM!!"),
        ), longer=2.6),
    ("en", "ko"): Pair(
        rules=(
            "English does not mark politeness: choose 존댓말 or 반말 for each speaker from the relationship in the picture "
            "and the text (strangers, customers, bosses, elders -> 존댓말; friends, family, children, enemies -> 반말) and "
            "keep it for that pair of characters on every page: an adviser, an officer or a clerk talking to a president, "
            "a general, a boss or a customer always uses 존댓말 (해요체 / 합니다체), also when he calls him by a nickname "
            "or first name. One speaker keeps one level within a line and on a page: never 하게체 or 존댓말 and 반말 "
            "in the same line.",
            "Narration captions -> plain written style (-다); a narrator who explains to the reader (educational comics) "
            "-> 합니다체. One style for the whole project: the page before shows which one, and every later caption "
            "keeps that ending (-다 stays -다, -습니다 stays -습니다).",
            "you -> the name, the title or nothing, rarely 당신; he / she -> the name or nothing, rarely 그 / 그녀.",
            "Names in Hangul by sound, in the usual Korean spelling (Smith -> 스미스, Boeing -> 보잉), all in Hangul (never "
            "Latin letters inside a Hangul name); a roman numeral after a name stays that number (Henry I -> 헨리 1세); "
            "well-known people, places and bodies in their usual Korean form (United States -> 미국, Soviet Union -> 소련); "
            "Mr. / Mrs. -> 씨 or the title; sir / ma'am -> a fitting title (선생님, 손님, 각하 …) or simply 존댓말. "
            "Well-known abbreviations may stay (NATO, FBI).",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or !.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "어, 진짜? 그럼 내일 또 올게!"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "좋은 아침입니다, 스미스 씨. 보고서 준비됐습니다."),
            ("bubble", "DON'T MESS WITH ME!!", "나 건드리지 마!!"),
            ("bubble", "RELAX, TEDDY. THE GENERALS CAN WAIT AN HOUR.", "진정하십시오, 테디. 장군들은 한 시간쯤 기다려도 됩니다."),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "뭔가 이상해... 느낌이 와."),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "해적들보다 먼저 섬에 도착할 거야!"),
            ("caption", "THE CITY NEVER SLEPT.", "도시는 결코 잠들지 않았다."),
            ("caption", "THREE YEARS LATER...", "3년 후..."),
            ("sfx", "WHAM!", "쾅!"),
            ("sfx", "CLICK", "찰칵"),
        ), longer=1.0),
    ("en", "ja"): Pair(
        rules=(
            "English does not mark politeness or role: for each speaker choose です・ます or plain form from the "
            "relationship in the picture and the text, a first-person word (俺 / 僕 / 私 / あたし / わし) and endings that "
            "fit age and character, and keep them on every page: an adviser, an officer or a clerk talking to a president, "
            "a general, a boss or a customer uses です・ます, also when he calls him by a nickname.",
            "Narration captions -> plain style (だ / である / た); a narrator who explains to the reader (educational "
            "comics) -> です・ます. One style for the whole project.",
            "you -> the name with さん, the title, or nothing; rarely あなた / お前 / 君 by relationship; he / she -> the name, "
            "彼 / 彼女 sparingly. わ / かしら / のよ only for a speaker the picture shows to be a woman.",
            "Names in katakana by sound with ・ between given and family name (John Smith -> ジョン・スミス), by the English "
            "pronunciation and not letter by letter (Chloe -> クロエ, Sean -> ショーン, Chemical -> ケミカル), the whole name "
            "(never cut short, never Latin letters inside it); a hero's or a project's name keeps its sound (Night Hawk -> "
            "ナイトホーク); a roman numeral after a name stays that number (Henry I -> ヘンリー１世); well-known people, "
            "places, firms and bodies in their usual Japanese form (United States -> アメリカ, Soviet Union -> ソ連, Boeing "
            "-> ボーイング); Mr. / Mrs. -> さん / 氏; sir -> a fitting title (閣下, 先生, 隊長 …) or simply polite speech.",
            "Numbers: full-width digits (１９５７年), small counts in kanji (三人); abbreviations in full-width capitals "
            "(ＮＡＴＯ) or their Japanese name.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or ！.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "えっ、ほんと？じゃあ明日また来るね！"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "DON'T MESS WITH ME!!", "ふざけるな！！"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "何かがおかしい……感じるんだ。"),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "海賊より先に島に着いてやる！"),
            ("caption", "THE CITY NEVER SLEPT.", "その街は決して眠らなかった。"),
            ("caption", "THREE YEARS LATER...", "三年後……"),
            ("sfx", "WHAM!", "ドカッ！"),
            ("sfx", "CLICK", "カチッ"),
        ), longer=1.0),
    # ================================================================ into Spanish (neutral Latin-American)
    ("ja", "es"): Pair(
        rules=(
            "Address: さん / くん / ちゃん -> the name alone, or Señor / Señora + family name for a stranger or an elder; "
            "先生 (teacher, doctor) -> profesor / doctor; 先輩 -> the name alone or señor; a job title after a name -> the "
            "title after the name (Tanaka, jefe).",
            "tú / usted: friends, family and children -> tú; strangers, elders, bosses, customers -> usted. Keep one choice "
            "for each pair of characters on every page; a character who is polite to a superior keeps usted also when angry.",
            "Japanese leaves out the subject: supply yo / tú / él / ella / ellos / nosotros from the picture and the lines "
            "around; do not write a subject the Spanish sentence does not need.",
            "Names in Hepburn romanisation (Kenta, Sakura, Tanaka), the family name last in Spanish text (Yamada Kenta -> "
            "Kenta Yamada); a place or a firm in its usual Spanish form (Tokio, Estados Unidos).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (¿eh?, ¿verdad?, ¡vaya!), not extra words on every line; "
            "interjections: えっ -> ¿Eh? / ¿Qué?; あの -> Este...; うん -> Sí; はい -> Sí / Claro; おい / こら -> ¡Oye!",
            "Punctuation half-width, with the opening marks the language needs: ¿...? and ¡...! around a question or an "
            "exclamation, also when the source has none; , . ... and quotes “ ” (or straight \" \").",
            "Spanish runs longer than Japanese: cut filler first (muy, realmente), never a fact, a name or a call; keep the "
            "line about as short as a Spanish letterer would set it.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "¿En serio? Entonces vuelvo mañana."),
            ("bubble", "お疲れ様です。", "Buen trabajo hoy."),
            ("bubble", "あの…これ…", "Este... esto..."),
            ("bubble", "ふざけんな！！", "¡No te pases!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "Hola, tanto tiempo. ¿Cómo has estado? Pasa."),
            ("bubble", "田中さん、お疲れ様です。", "Señor Tanaka, buen trabajo hoy."),
            ("bubble", "先輩…あの、これ…", "Oye... este... esto es para ti."),
            ("bubble", "こら、まって！どこへいくの", "¡Oye, espera! ¿Adónde vas?"),
            ("bubble", "おじさん、だれですか？", "Señor, ¿quién es usted?"),
            ("caption", "それから三年が過ぎた。", "Pasaron tres años."),
            ("sfx", "ドキドキ", "PUM PUM"),
            ("sfx", "ドン！！", "¡BUM!"),
            ("sfx", "ガラッ", "¡CLANC!"),
        ), longer=2.7),
    ("ko", "es"): Pair(
        rules=(
            "Speech level: 존댓말 (-요, -습니다) -> usted or a polite tú with please / señor by the relationship; 반말 -> tú "
            "with short, direct Spanish. Choose ustedeo or tuteo for each pair of characters and keep it on every page.",
            "A job title after a name (김 대리, 박 과장) -> the title after the name (Kim, jefe) or Señor Kim; 선배 -> the "
            "name alone; 오빠 / 형 / 누나 / 언니 to a real brother or sister -> hermano mayor / hermana mayor, to anyone else "
            "the name alone.",
            "Korean leaves out the subject: supply it from the picture, and drop the pronoun where Spanish does not need it.",
            "Names in Revised Romanisation, the given name first in Spanish text (김민수 -> Min-su Kim, 박지호 -> Ji-ho Park); places "
            "and firms in their usual Spanish form.",
            "ㅋㅋ / ㅎㅎ -> Jaja / Jeje (jajaja in a chat screen); ㅠㅠ / ㅜㅜ -> Snif... ; 헐 -> ¿¡Qué?! / No puede ser; 대박 -> "
            "¡Increíble! / ¡Qué fuerte!",
            "Everyday Korean is not taken word by word: a bill that 많이 나오다 is high (la cuenta sale cara); 인형 or 탈 worn by "
            "a person is a costume (disfraz); 마트 -> supermercado.",
            "Punctuation half-width, with ¿...? and ¡...! around a question or an exclamation, also when the source has none; "
            ", . ... and quotes “ ” (or straight \" \").",
            "Spanish runs longer than Korean: cut filler first, never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "¿Eh? ¿En serio? Entonces vuelvo mañana."),
            ("bubble", "조용히 좀 하라니까!!", "¡He dicho que te calles!"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "¡Bien! ¡Vamos rápido a casa antes de que llueva!"),
            ("bubble", "수고하셨습니다.", "Buen trabajo hoy."),
            ("bubble", "헐… 대박.", "No... ¡Qué locura!"),
            ("bubble", "민수 씨, 수고하셨습니다.", "Min-su, buen trabajo."),
            ("bubble", "선배... 저기, 이거...", "Oye... esto... esto es para ti."),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "Este mes la luz salió carísima."),
            ("caption", "그로부터 3년이 흘렀다.", "Pasaron tres años."),
            ("sfx", "두근두근", "PUM PUM"),
            ("sfx", "쾅!!", "¡BUM!"),
        ), longer=2.7),
    ("en", "es"): Pair(
        rules=(
            "English does not mark politeness: choose tú or usted for each speaker from the relationship in the picture "
            "(friends, family, children -> tú; strangers, elders, bosses, customers -> usted) and keep it for that pair of "
            "characters on every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation: write "
            "normal Spanish capitals and punctuation.",
            "Names as a Spanish reader knows them: Mr. / Mrs. -> Sr. / Sra. / Srta. + family name; sir / ma'am -> señor / "
            "señora; first names unchanged (John, Mary), well-known people and places in their usual Spanish form (Estados "
            "Unidos, Nueva York, Tokio).",
            "you -> tú or usted (never the English word); he / she -> the name or él / ella only where the sentence needs it.",
            "Questions and exclamations carry their opening marks: ¿...? and ¡...!, also when the English line has only the "
            "closing mark; a full stop inside a spoken line stays a full stop.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or !.",
            "Spanish runs longer than English: cut filler first (muy, realmente), never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "¡Espera! ¿En serio? Entonces vuelvo mañana."),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "DON'T MESS WITH ME!!", "¡No me provoques!"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "Algo va mal... lo presiento."),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "THE CITY NEVER SLEPT.", "La ciudad nunca dormía."),
            ("caption", "THREE YEARS LATER...", "Tres años después..."),
            ("sfx", "WHAM!", "¡ZAS!"),
            ("sfx", "CLICK", "CLIC"),
        ), longer=1.25),
    # ================================================================ into Brazilian Portuguese
    ("ja", "pt"): Pair(
        rules=(
            "Address: さん / くん / ちゃん -> the name alone, or Sr. / Sra. + family name for a stranger or an elder; "
            "先生 (teacher, doctor) -> professor / doutor; 先輩 -> the name alone or senhor; a job title after a name -> the "
            "title after the name (Tanaka, chefe).",
            "você / o senhor: friends, family and children -> você; elders, customers, superiors -> o senhor / a senhora. "
            "Keep one choice for each pair of characters on every page.",
            "Japanese leaves out the subject: supply eu / você / ele / ela / eles / nós from the picture and the lines around; "
            "drop the pronoun where Brazilian Portuguese does not need it.",
            "Names in Hepburn romanisation (Kenta, Sakura, Tanaka), the family name last in Portuguese text; a place or a "
            "firm in its usual Brazilian form (Tóquio, Estados Unidos).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (né?, hein?, nossa!), not extra words on every line; "
            "interjections: えっ -> Hã? / Sério?; あの -> É...; うん -> É; はい -> Sim; おい / こら -> Ei!",
            "Punctuation half-width: , . ! ? ... and quotes “ ” (or straight \" \"); no full-width 。 、 ！ ？ and no Japanese 〜.",
            "Portuguese runs longer than Japanese: cut filler first (muito, realmente), never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "Hã? Sério? Então eu volto amanhã!"),
            ("bubble", "お疲れ様です。", "Bom trabalho hoje."),
            ("bubble", "あの…これ…", "É... isso..."),
            ("bubble", "ふざけんな！！", "Não brinca comigo!!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "Oi, quanto tempo. Como você está? Entra."),
            ("bubble", "田中さん、お疲れ様です。", "Sr. Tanaka, bom trabalho hoje."),
            ("bubble", "こら、まって！どこへいくの", "Ei, espera! Aonde você vai?"),
            ("bubble", "おじさん、だれですか？", "Senhor, quem é você?"),
            ("caption", "それから三年が過ぎた。", "Três anos se passaram."),
            ("sfx", "ドキドキ", "TUM TUM"),
            ("sfx", "ドン！！", "CABRUM!!"),
            ("sfx", "ガラッ", "TREC!"),
        ), longer=2.7),
    ("ko", "pt"): Pair(
        rules=(
            "Speech level: 존댓말 (-요, -습니다) -> o senhor / a senhora or a polite você with por favor by the relationship; "
            "반말 -> você with short, direct Portuguese. Keep one choice for each pair of characters on every page.",
            "A job title after a name (김 대리, 박 과장) -> the title after the name (Kim, chefe) or Sr. Kim; 선배 -> the name "
            "alone; 오빠 / 형 / 누나 / 언니 to a real brother or sister -> irmão mais velho / irmã mais velha, to anyone else "
            "the name alone.",
            "Korean leaves out the subject: supply it from the picture, and drop the pronoun where Portuguese does not need it.",
            "Names in Revised Romanisation, the given name first in Portuguese text (김민수 -> Min-su Kim); places and firms in "
            "their usual Brazilian form.",
            "ㅋㅋ / ㅎㅎ -> Haha / Hehe (hahaha in a chat screen); ㅠㅠ / ㅜㅜ -> Buá... ; 헐 -> Quê?! / Não acredito; 대박 -> "
            "Que demais! / Nossa!",
            "Everyday Korean is not taken word by word: a bill that 많이 나오다 is high (a conta veio alta); 인형 or 탈 worn by "
            "a person is a costume (fantasia); 마트 -> supermercado.",
            "Punctuation half-width: , . ! ? ... and quotes “ ” (or straight \" \"); no full-width 。 、 ！ ？.",
            "Portuguese runs longer than Korean: cut filler first, never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "Hã? Sério? Então eu volto amanhã!"),
            ("bubble", "조용히 좀 하라니까!!", "Eu já disse pra ficar quieto!!"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "Boa! Então vamos correndo pra casa antes da chuva!!"),
            ("bubble", "수고하셨습니다.", "Bom trabalho hoje."),
            ("bubble", "헐… 대박.", "Quê... que demais."),
            ("bubble", "민수 씨, 수고하셨습니다.", "Min-su, bom trabalho."),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "Este mês a conta de luz veio alta."),
            ("bubble", "웃기지 마!!", "Não me faz rir!!"),
            ("caption", "그로부터 3년이 흘렀다.", "Três anos se passaram."),
            ("sfx", "두근두근", "TUM TUM"),
            ("sfx", "쾅!!", "CABRUM!!"),
        ), longer=2.7),
    ("en", "pt"): Pair(
        rules=(
            "English does not mark politeness: choose você or o senhor / a senhora for each speaker from the relationship in "
            "the picture (friends, family, children -> você; elders, customers, superiors -> o senhor / a senhora) and keep "
            "it for that pair of characters on every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation: write "
            "normal Portuguese capitals and punctuation.",
            "Names as a Brazilian reader knows them: Mr. / Mrs. -> Sr. / Sra. / Srta. + family name; sir / ma'am -> senhor / "
            "senhora; first names unchanged (John, Mary), well-known people and places in their usual Brazilian form "
            "(Estados Unidos, Nova York, Tóquio).",
            "you -> você or o senhor / a senhora (never the English word); he / she -> the name or ele / ela only where the "
            "sentence needs it.",
            "Punctuation half-width: , . ! ? ... and quotes “ ” (or straight \" \"); no full-width 。 、 ！ ？ and no Japanese 〜.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or !.",
            "Portuguese runs longer than English: cut filler first (muito, realmente), never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "DON'T MESS WITH ME!!", "Não me provoca!!"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "Tem algo errado... eu sinto."),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "THE CITY NEVER SLEPT.", "A cidade nunca dormia."),
            ("caption", "THREE YEARS LATER...", "Três anos depois..."),
            ("sfx", "WHAM!", "CABRUM!"),
            ("sfx", "CLICK", "CLIQUE"),
        ), longer=1.25),
    # ================================================================ into German
    ("ja", "de"): Pair(
        rules=(
            "Address: さん / くん / ちゃん -> the name alone, or Herr / Frau + family name for a stranger or an elder; 先生 "
            "(teacher, doctor) -> Lehrer / Doktor or Herr + name; 先輩 -> the name alone; a job title after a name -> the "
            "title after the name (Tanaka, Chef).",
            "du / Sie: friends, family and children -> du; strangers, elders, bosses, customers -> Sie. Keep one choice for "
            "each pair of characters on every page, also when a character is angry.",
            "Japanese leaves out the subject: supply ich / du / er / sie / wir from the picture and the lines around; drop "
            "the pronoun where German word order makes it clear.",
            "Names in Hepburn romanisation (Kenta, Sakura, Tanaka), family name last in German text; a place or a firm in "
            "its usual German form (Tokio, USA).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (oder?, nicht wahr?, Mensch!), not extra words on every line; "
            "interjections: えっ -> Was? / Echt?; あの -> Ähm...; うん -> Ja; はい -> Ja; おい / こら -> Hey!",
            "German nouns are capitalised; write ß where the word has it (the capitals option writes SS).",
            "Punctuation half-width: , . ! ? ... and quotes „ “ (or » «); no full-width 。 、 ！ ？ and no Japanese 〜.",
            "German compounds are long: use the compound a German would use, but a compound that does not fit the bubble "
            "gives way to a short phrase before any fact is dropped; German runs longer than Japanese, so cut filler first.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "Echt? Dann komme ich morgen wieder!"),
            ("bubble", "お疲れ様です。", "Gute Arbeit heute."),
            ("bubble", "あの…これ…", "Ähm... das hier..."),
            ("bubble", "ふざけんな！！", "Mach keine Witze!!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "Hey, lange nicht gesehen. Wie geht's? Komm rein."),
            ("bubble", "田中さん、お疲れ様です。", "Herr Tanaka, gute Arbeit heute."),
            ("bubble", "こら、まって！どこへいくの", "Hey, warte! Wo gehst du hin?"),
            ("bubble", "おじさん、だれですか？", "Entschuldigung, wer sind Sie?"),
            ("caption", "それから三年が過ぎた。", "Drei Jahre vergingen."),
            ("sfx", "ドキドキ", "BUMM BUMM"),
            ("sfx", "ドン！！", "WUMMS!!"),
            ("sfx", "ガラッ", "KLIRR"),
        ), longer=2.6),
    ("ko", "de"): Pair(
        rules=(
            "Speech level: 존댓말 (-요, -습니다) -> Sie (or a polite du with bitte by the relationship); 반말 -> du with short, "
            "direct German. Keep one choice for each pair of characters on every page.",
            "A job title after a name (김 대리, 박 과장) -> the title after the name (Kim, Chef) or Herr Kim; 선배 -> the name "
            "alone; 오빠 / 형 / 누나 / 언니 to a real brother or sister -> großer Bruder / große Schwester, to anyone else the "
            "name alone.",
            "Korean leaves out the subject: supply it from the picture, and drop the pronoun where German word order makes it "
            "clear.",
            "Names in Revised Romanisation, the given name first in German text (김민수 -> Min-su Kim); places and firms in "
            "their usual German form.",
            "ㅋㅋ / ㅎㅎ -> Haha / Hehe (hahaha in a chat screen); ㅠㅠ / ㅜㅜ -> Schnief... ; 헐 -> Was?! / Unglaublich; 대박 -> "
            "Wahnsinn! / Krass!",
            "Everyday Korean is not taken word by word: a bill that 많이 나오다 is high (die Rechnung ist hoch); 인형 or 탈 worn "
            "by a person is a costume (Kostüm); 마트 -> Supermarkt.",
            "German nouns are capitalised; write ß where the word has it (the capitals option writes SS).",
            "Punctuation half-width: , . ! ? ... and quotes „ “ (or » «); no full-width 。 、 ！ ？.",
            "German runs longer than Korean: cut filler first, and a long compound gives way to a short phrase before any "
            "fact is dropped.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "Echt? Dann komme ich morgen wieder!"),
            ("bubble", "조용히 좀 하라니까!!", "Ich sagte, sei leise!!"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "Okay! Dann schnell nach Hause, bevor es regnet!!"),
            ("bubble", "수고하셨습니다.", "Gute Arbeit heute."),
            ("bubble", "헐… 대박.", "Was... Wahnsinn."),
            ("bubble", "민수 씨, 수고하셨습니다.", "Min-su, gute Arbeit."),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "Diesen Monat war die Stromrechnung hoch."),
            ("bubble", "웃기지 마!!", "Mach keine Witze!!"),
            ("caption", "그로부터 3년이 흘렀다.", "Drei Jahre vergingen."),
            ("sfx", "두근두근", "BUMM BUMM"),
            ("sfx", "쾅!!", "WUMMS!!"),
        ), longer=2.6),
    ("en", "de"): Pair(
        rules=(
            "English does not mark politeness: choose du or Sie for each speaker from the relationship in the picture "
            "(friends, family, children -> du; strangers, elders, bosses, customers -> Sie) and keep it for that pair of "
            "characters on every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation: write "
            "normal German capitals and punctuation.",
            "Names as a German reader knows them: Mr. / Mrs. -> Herr / Frau + family name; sir / ma'am -> mein Herr / gnädige "
            "Frau or the polite Sie; first names unchanged (John, Mary), well-known people and places in their usual German "
            "form (USA, New York, Tokio).",
            "you -> du or Sie (never the English word); he / she -> the name or er / sie only where the sentence needs it.",
            "Long compounds: use the compound a German would use, but a compound that does not fit the bubble gives way to a "
            "short phrase before any fact is dropped.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or !.",
            "German runs longer than English: cut filler (sehr, wirklich, einfach) first, never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "DON'T MESS WITH ME!!", "Lass mich in Ruhe!!"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "THE CITY NEVER SLEPT.", "Die Stadt schlief nie."),
            ("caption", "THREE YEARS LATER...", "Drei Jahre später..."),
            ("sfx", "WHAM!", "WUMMS!"),
            ("sfx", "CLICK", "KLICK"),
        ), longer=1.15),
    # ================================================================ into Russian
    ("ja", "ru"): Pair(
        rules=(
            "Address: さん / くん / ちゃん -> the name alone, or господин / госпожа + family name for a stranger or an elder; "
            "先生 (teacher, doctor) -> учитель / доктор; 先輩 -> the name alone; a job title after a name -> the title after "
            "the name (Танака, шеф).",
            "ты / вы: friends, family and children -> ты; strangers, elders, bosses, customers, and more than one person -> "
            "вы. Keep one choice for each pair of characters on every page, also when a character is angry.",
            "Japanese leaves out the subject: supply я / ты / он / она / мы from the picture and the lines around; the verb's "
            "aspect shows one act or a repeated one.",
            "Names by the Polivanov system in Cyrillic (Кэнта, Сакура, Танака), the family name last in Russian text; a place "
            "or a firm in its usual Russian form (Токио, США).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (да?, а?, вот как!), not extra words on every line; "
            "interjections: えっ -> А? / Правда?; あの -> Эм...; うん -> Да; はい -> Да; おい / こら -> Эй!",
            "Punctuation: half-width , . ! ? ... ; quotes « » („ “ inside them); the dialogue dash — is for prose, never "
            "inside a balloon; no full-width 。 、 ！ ？ and no Japanese 〜.",
            "Russian runs longer than Japanese: cut filler first (очень, просто), never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "А? Правда? Тогда я завтра приду!"),
            ("bubble", "お疲れ様です。", "Спасибо за работу."),
            ("bubble", "あの…これ…", "Эм... это..."),
            ("bubble", "ふざけんな！！", "Хватит издеваться!!"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "Привет, давно не виделись. Как ты? Заходи."),
            ("bubble", "田中さん、お疲れ様です。", "Танака, спасибо за работу."),
            ("bubble", "こら、まって！どこへいくの", "Эй, подожди! Куда ты?"),
            ("bubble", "おじさん、だれですか？", "Простите, вы кто?"),
            ("caption", "それから三年が過ぎた。", "Прошло три года."),
            ("sfx", "ドキドキ", "ТУК-ТУК"),
            ("sfx", "ドン！！", "БАМ!!"),
            ("sfx", "ガラッ", "СКРИП"),
        ), longer=2.7),
    ("ko", "ru"): Pair(
        rules=(
            "Speech level: 존댓말 (-요, -습니다) -> вы (or a polite ты with пожалуйста by the relationship); 반말 -> ты with "
            "short, direct Russian. Keep one choice for each pair of characters on every page.",
            "A job title after a name (김 대리, 박 과장) -> the title after the name (Ким, шеф) or господин Ким; 선배 -> the "
            "name alone; 오빠 / 형 / 누나 / 언니 to a real brother or sister -> старший брат / старшая сестра, to anyone else "
            "the name alone.",
            "Korean leaves out the subject: supply it from the picture, and the verb's aspect shows one act or a repeated one.",
            "Names by the Kontsevich system in Cyrillic (Ким Минсу, Пак Чихо), family name last in Russian text; places and "
            "firms in their usual Russian form.",
            "ㅋㅋ / ㅎㅎ -> Ха-ха / Хе-хе; ㅠㅠ / ㅜㅜ -> Хнык... ; 헐 -> Что?! / Не может быть; 대박 -> Вот это да! / Круто!",
            "Everyday Korean is not taken word by word: a bill that 많이 나오다 is high (счёт большой); 인형 or 탈 worn by a "
            "person is a costume (костюм); 마트 -> супермаркет.",
            "Punctuation: half-width , . ! ? ... ; quotes « »; the dialogue dash — is for prose, never inside a balloon; no "
            "full-width 。 、 ！ ？.",
            "Russian runs longer than Korean: cut filler first, never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "А? Правда? Тогда я завтра приду!"),
            ("bubble", "조용히 좀 하라니까!!", "Я сказал, тихо!!"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "Ладно! Тогда скорее домой, пока не пошёл дождь!!"),
            ("bubble", "수고하셨습니다.", "Спасибо за работу."),
            ("bubble", "헐… 대박.", "Да ладно... вот это да."),
            ("bubble", "민수 씨, 수고하셨습니다.", "Минсу, спасибо за работу."),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "В этом месяце счёт за свет большой."),
            ("bubble", "웃기지 마!!", "Не смеши меня!!"),
            ("caption", "그로부터 3년이 흘렀다.", "Прошло три года."),
            ("sfx", "두근두근", "ТУК-ТУК"),
            ("sfx", "쾅!!", "БАМ!!"),
        ), longer=2.7),
    ("en", "ru"): Pair(
        rules=(
            "English does not mark politeness: choose ты or вы for each speaker from the relationship in the picture "
            "(friends, family, children -> ты; strangers, elders, bosses, customers, more than one person -> вы) and keep it "
            "for that pair of characters on every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation: write "
            "normal Russian capitals and punctuation.",
            "Names as a Russian reader knows them: Mr. / Mrs. -> мистер / миссис + family name; sir / ma'am -> сэр / "
            "госпожа or the polite вы; first names in their usual Russian form (Джон, Мэри), well-known people and places "
            "too (США, Нью-Йорк, Токио).",
            "you -> ты or вы (never the English word); he / she -> the name or он / она only where the sentence needs it.",
            "Punctuation: half-width , . ! ? ... ; quotes « » („ “ inside them); the dialogue dash — is for prose, never "
            "inside a balloon; no full-width 。 、 ！ ？.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or !.",
            "Russian runs longer than English: cut filler first (очень, просто, вообще), never a fact, a name or a call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "DON'T MESS WITH ME!!", "Не связывайся со мной!!"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "Что-то не так... я чувствую."),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "THE CITY NEVER SLEPT.", "Город никогда не спал."),
            ("caption", "THREE YEARS LATER...", "Три года спустя..."),
            ("sfx", "WHAM!", "БАМ!"),
            ("sfx", "CLICK", "ЩЁЛК"),
        ), longer=1.15),
    # ================================================================ into Chinese, Simplified (mainland)
    ("ja", "zh-hans"): Pair(
        rules=(
            "Chinese has no kana and no Japanese kanji forms where a Chinese character differs: write the Simplified "
            "character a mainland reader uses (学 not 學, 说 not 說, 门 not 門); never leave kana in a line.",
            "Address: さん / くん / ちゃん -> the name alone, or 先生 / 女士 + surname for a stranger or an elder; 先輩 -> the "
            "name alone or 前辈; 先生 (teacher, doctor) -> 老师 / 医生; a job title after a name (田中部长) keeps the title.",
            "Japanese leaves out the subject: supply 我 / 你 / 他 / 她 / 我们 from the picture and the lines around; Chinese "
            "drops the pronoun where the sentence makes it clear.",
            "Names in the usual Chinese characters (田中, 山田, 铃木), the surname first; a Japanese given name without a usual "
            "Chinese form in its usual kanji, or by sound when it has no likely one (ケンタ -> 健太, ミーナ -> 米娜); a place or a firm in its usual Chinese form (东京, "
            "美国).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (啊, 吧, 呢, 哦), not extra words on every line; "
            "interjections: えっ -> 啊？ / 什么？; あの -> 那个……; うん -> 嗯; はい -> 是; おい / こら -> 喂！",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes “ ”; no half-width , . ! ? and no Japanese 〜 ー or ・; no spaces "
            "between Chinese characters.",
            "Chinese is shorter than Japanese: keep the line whole and short, one sentence or one call; never a written-style "
            "sentence where a character speaks.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "咦，真的吗？那我明天再来！"),
            ("bubble", "お疲れ様です。", "辛苦了。"),
            ("bubble", "あの…これ…", "那个……这个……"),
            ("bubble", "ふざけんな！！", "开什么玩笑！！"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "哟，好久不见。最近好吗？来，进来吧。"),
            ("bubble", "田中さん、お疲れ様です。", "田中，辛苦了。"),
            ("bubble", "こら、まって！どこへいくの", "喂，等一下！你要去哪儿？"),
            ("bubble", "おじさん、だれですか？", "叔叔，你是谁？"),
            ("caption", "それから三年が過ぎた。", "三年过去了。"),
            ("sfx", "ドキドキ", "咚咚"),
            ("sfx", "ドン！！", "砰！！"),
            ("sfx", "ガラッ", "哗啦"),
        ), longer=1.1),
    ("ko", "zh-hans"): Pair(
        rules=(
            "Chinese has no Hangul: write every word in Simplified Chinese characters (mainland forms); never leave a Hangul "
            "syllable or a Korean particle in a line.",
            "Speech level: 존댓말 (-요, -습니다) -> 您 / 请 / polite wording; 반말 -> 你 with short, direct Chinese. Keep one "
            "choice for each pair of characters on every page.",
            "A job title after a name (金代理, 朴科长) keeps the title after the name; 선배 -> 前辈 or the name alone; 오빠 / 형 / "
            "누나 / 언니 to a real brother or sister -> 哥哥 / 姐姐, to anyone else the name alone.",
            "Korean leaves out the subject: supply it from the picture; Chinese drops the pronoun where the sentence makes it "
            "clear.",
            "Names: a Korean name that has usual Chinese characters keeps them (金敏秀, 朴智浩), surname first; a name without "
            "one by sound in Chinese characters; a place or a firm in its usual Chinese form (首尔, 韩国).",
            "ㅋㅋ / ㅎㅎ -> 哈哈 / 嘿嘿; ㅠㅠ / ㅜㅜ -> 呜呜……; 헐 -> 啊？ / 不会吧; 대박 -> 太厉害了 / 厉害.",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes “ ”; no half-width , . ! ? and no Japanese 〜 ー or ・; no spaces "
            "between Chinese characters.",
            "Chinese is shorter than Korean: keep the line whole and short, one sentence or one call.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "咦？真的吗？那我明天再来！"),
            ("bubble", "조용히 좀 하라니까!!", "我说了安静点！！"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "好！那就在下雨前赶紧回家吧！！"),
            ("bubble", "수고하셨습니다.", "辛苦了。"),
            ("bubble", "헐… 대박.", "天啊……厉害了。"),
            ("bubble", "민수 씨, 수고하셨습니다.", "敏秀，辛苦了。"),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "这个月电费很贵。"),
            ("bubble", "웃기지 마!!", "别开玩笑了！！"),
            ("caption", "그로부터 3년이 흘렀다.", "三年过去了。"),
            ("sfx", "두근두근", "咚咚"),
            ("sfx", "쾅!!", "砰！！"),
        ), longer=1.1),
    ("en", "zh-hans"): Pair(
        rules=(
            "English does not mark politeness: choose 你 or 您 for each speaker from the relationship in the picture (friends, "
            "family, children -> 你; strangers, elders, bosses, customers -> 您) and keep it for that pair of characters on "
            "every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation or English "
            "word order.",
            "Names as a mainland reader knows them: Mr. / Mrs. -> 先生 / 女士 + surname; sir / ma'am -> 先生 / 女士, or 您; "
            "first names by their usual Chinese form (约翰, 玛丽), well-known people and places too (美国, 纽约, 东京); a "
            "made-up name by sound in Chinese characters.",
            "you -> 你 or 您 (never the English word); he / she -> the name or 他 / 她 only where the sentence needs it.",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes “ ”; no half-width , . ! ? and no Japanese 〜 ー or ・; no spaces "
            "between Chinese characters; Arabic digits stay as printed.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or ！.",
            "Chinese is much shorter than English in characters: keep the whole line, drop filler, never a fact, a name or a "
            "call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "等等，真的吗？那我明天再来！"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "DON'T MESS WITH ME!!", "别惹我！！"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "有点不对劲……我感觉到了。"),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "我们要赶在海盗之前到岛上！"),
            ("caption", "THE CITY NEVER SLEPT.", "这座城市从未入睡。"),
            ("caption", "THREE YEARS LATER...", "三年后……"),
            ("sfx", "WHAM!", "砰！"),
            ("sfx", "CLICK", "咔哒"),
        ), longer=0.6),
    # ================================================================ into Chinese, Traditional (Taiwan)
    ("ja", "zh-hant"): Pair(
        rules=(
            "Chinese has no kana and no Japanese kanji forms where a Chinese character differs: write the Traditional "
            "character a Taiwan reader uses (學 not 学, 說 not 说, 門 not 门); never leave kana in a line.",
            "Address: さん / くん / ちゃん -> the name alone, or 先生 / 女士 + surname for a stranger or an elder; 先輩 -> the "
            "name alone or 前輩; 先生 (teacher, doctor) -> 老師 / 醫生; a job title after a name (田中部長) keeps the title.",
            "Japanese leaves out the subject: supply 我 / 你 / 他 / 她 / 我們 from the picture and the lines around; Chinese "
            "drops the pronoun where the sentence makes it clear.",
            "Names in the usual Chinese characters (田中, 山田, 鈴木), the surname first; a Japanese given name without a usual "
            "Chinese form in its usual kanji, or by sound when it has no likely one (ケンタ -> 健太, ミーナ -> 米娜); a place or a firm in its usual Taiwan form (東京, "
            "美國).",
            "Sentence-final よ / ね / ぞ / わ / かな become tone (啊, 吧, 呢, 哦), not extra words on every line; "
            "interjections: えっ -> 啊？ / 什麼？; あの -> 那個……; うん -> 嗯; はい -> 是; おい / こら -> 喂！",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes 「 」 (『 』 inside them); no half-width , . ! ? and no Japanese "
            "〜 ー; no spaces between Chinese characters.",
            "Chinese is shorter than Japanese: keep the line whole and short, one sentence or one call.",
        ),
        examples=(
            ("bubble", "えっ、ほんとに？じゃあ明日また来るね！", "咦，真的嗎？那我明天再來！"),
            ("bubble", "お疲れ様です。", "辛苦了。"),
            ("bubble", "あの…これ…", "那個……這個……"),
            ("bubble", "ふざけんな！！", "開什麼玩笑！！"),
            ("bubble", "やあ、ひさしぶり。げんきだったかい？さあ、おはいり", "喲，好久不見。最近好嗎？來，進來吧。"),
            ("bubble", "田中さん、お疲れ様です。", "田中，辛苦了。"),
            ("bubble", "こら、まって！どこへいくの", "喂，等一下！你要去哪裡？"),
            ("bubble", "おじさん、だれですか？", "叔叔，你是誰？"),
            ("caption", "それから三年が過ぎた。", "三年過去了。"),
            ("sfx", "ドキドキ", "咚咚"),
            ("sfx", "ドン！！", "砰！！"),
            ("sfx", "ガラッ", "嘩啦"),
        ), longer=1.1),
    ("ko", "zh-hant"): Pair(
        rules=(
            "Chinese has no Hangul: write every word in Traditional Chinese characters (Taiwan forms); never leave a Hangul "
            "syllable or a Korean particle in a line.",
            "Speech level: 존댓말 (-요, -습니다) -> 您 / 請 / polite wording; 반말 -> 你 with short, direct Chinese. Keep one "
            "choice for each pair of characters on every page.",
            "A job title after a name (金代理, 朴科長) keeps the title after the name; 선배 -> 前輩 or the name alone; 오빠 / 형 / "
            "누나 / 언니 to a real brother or sister -> 哥哥 / 姊姊, to anyone else the name alone.",
            "Korean leaves out the subject: supply it from the picture; Chinese drops the pronoun where the sentence makes it "
            "clear.",
            "Names: a Korean name that has usual Chinese characters keeps them (金敏秀, 朴智浩), surname first; a name without "
            "one by sound in Chinese characters; a place or a firm in its usual Taiwan form (首爾, 韓國).",
            "ㅋㅋ / ㅎㅎ -> 哈哈 / 嘿嘿; ㅠㅠ / ㅜㅜ -> 嗚嗚……; 헐 -> 啊？ / 不會吧; 대박 -> 太厲害了 / 厲害.",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes 「 」 (『 』 inside them); no half-width , . ! ? and no Japanese "
            "〜 ー; no spaces between Chinese characters.",
            "Chinese is shorter than Korean: keep the line whole and short, one sentence or one call.",
        ),
        examples=(
            ("bubble", "어? 진짜? 그럼 내일 또 올게!", "咦？真的嗎？那我明天再來！"),
            ("bubble", "조용히 좀 하라니까!!", "我說安靜點！！"),
            ("bubble", "좋아! 그럼 비 오기 전에 얼른 집에 가자!!", "好！那就在下雨前趕緊回家吧！！"),
            ("bubble", "수고하셨습니다.", "辛苦了。"),
            ("bubble", "헐… 대박.", "天啊……厲害了。"),
            ("bubble", "민수 씨, 수고하셨습니다.", "敏秀，辛苦了。"),
            ("bubble", "이번 달 전기세가 많이 나왔어.", "這個月電費很貴。"),
            ("bubble", "웃기지 마!!", "別開玩笑了！！"),
            ("caption", "그로부터 3년이 흘렀다.", "三年過去了。"),
            ("sfx", "두근두근", "咚咚"),
            ("sfx", "쾅!!", "砰！！"),
        ), longer=1.1),
    ("en", "zh-hant"): Pair(
        rules=(
            "English does not mark politeness: choose 你 or 您 for each speaker from the relationship in the picture (friends, "
            "family, children -> 你; strangers, elders, bosses, customers -> 您) and keep it for that pair of characters on "
            "every page.",
            "Narration captions in the past tense, one voice for the whole project; do not keep English capitalisation or English "
            "word order.",
            "Names as a Taiwan reader knows them: Mr. / Mrs. -> 先生 / 女士 + surname; sir / ma'am -> 先生 / 女士, or 您; "
            "first names by their usual Chinese form (約翰, 瑪麗), well-known people and places too (美國, 紐約, 東京); a "
            "made-up name by sound in Chinese characters.",
            "you -> 你 or 您 (never the English word); he / she -> the name or 他 / 她 only where the sentence needs it.",
            "Punctuation full-width: ， 。 ！ ？ 、 …… and quotes 「 」 (『 』 inside); no half-width , . ! ? and no Japanese 〜 ー; "
            "no spaces between Chinese characters; Arabic digits stay as printed.",
            "A word split by a hyphen at a line end is one word; bold or underlined stress becomes word choice or ！.",
            "Chinese is much shorter than English in characters: keep the whole line, drop filler, never a fact, a name or a "
            "call.",
        ),
        examples=(
            ("bubble", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!", "等等，真的嗎？那我明天再來！"),
            ("bubble", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY.", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "DON'T MESS WITH ME!!", "別惹我！！"),
            ("bubble", "SOME- THING'S WRONG... I CAN FEEL IT.", "有點不對勁……我感覺到了。"),
            ("bubble", "WE'LL BEAT THE PIRATES TO THE ISLAND!", "我們要趕在海盜之前到島上！"),
            ("caption", "THE CITY NEVER SLEPT.", "這座城市從未入睡。"),
            ("caption", "THREE YEARS LATER...", "三年後……"),
            ("sfx", "WHAM!", "砰！"),
            ("sfx", "CLICK", "咔噠"),
        ), longer=0.6),


    # ---- the six new sources: 48 directions (each new source x the eight other targets). Each direction's first rule
    # is the reading fact of its source (what the OCR of that script does); the second how the source's forms of address and
    # its way of saying a sentence meet the target. The target's own rules come from langs.TARGETS[dst].rules, the shared
    # rules from COMMON, and the examples are made up in the nine languages alike, so one scene can be read side by side.
    ("es", "en"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "English has no tú / usted: write you, or a name, an order, sir / ma'am, where the Spanish chose by relationship.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "¡No te metas conmigo!", "DON'T MESS WITH ME!!"),
            ("bubble", "Algo va mal... lo presiento.", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "La ciudad nunca dormía.", "THE CITY NEVER SLEPT."),
            ("caption", "Tres años después...", "THREE YEARS LATER..."),
            ("sfx", "¡ZAS!", "WHAM!"),
            ("sfx", "CLIC", "CLICK"),
            ("bubble", "El camino es largo y llegas tarde.", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "Dijo que volvería antes del anochecer.", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "¿Vienes conmigo?", "ARE YOU COMING WITH ME?"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=1.0),
    ("es", "ja"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish politeness has no Japanese form: tú / usted becomes the speaker's own way of talking (plain or です・ます), one per speaker.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "¡No te metas conmigo!", "ふざけんな！！"),
            ("bubble", "Algo va mal... lo presiento.", "なにかがおかしい…そう感じる。"),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "海賊より先に島に着くぞ！"),
            ("caption", "La ciudad nunca dormía.", "街は眠らなかった。"),
            ("caption", "Tres años después...", "それから三年後…"),
            ("sfx", "¡ZAS!", "ドン！"),
            ("sfx", "CLIC", "カチッ"),
            ("bubble", "El camino es largo y llegas tarde.", "道は長いのに、遅刻だぞ。"),
            ("bubble", "Dijo que volvería antes del anochecer.", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "¿Vienes conmigo?", "一緒に来る？"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=0.6),
    ("es", "ko"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish tú / usted becomes the Korean speech level (반말 / 존댓말), one per speaker; never write usted or tú.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "¡No te metas conmigo!", "웃기지 마!!"),
            ("bubble", "Algo va mal... lo presiento.", "뭔가 이상해... 느껴져."),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "La ciudad nunca dormía.", "도시는 잠들지 않았다."),
            ("caption", "Tres años después...", "그로부터 3년 후..."),
            ("sfx", "¡ZAS!", "쾅!"),
            ("sfx", "CLIC", "딸깍"),
            ("bubble", "El camino es largo y llegas tarde.", "길은 멀고 너는 늦었어."),
            ("bubble", "Dijo que volvería antes del anochecer.", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "¿Vienes conmigo?", "나랑 같이 갈래?"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=0.6),
    ("es", "pt"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish and Portuguese are close enough to be confused: tú / usted and você / o senhor are the two languages' own words, and the Portuguese line must read as Portuguese, not as Spanish with its words changed.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "¡No te metas conmigo!", "Não se meta comigo!"),
            ("bubble", "Algo va mal... lo presiento.", "Tem algo errado... eu sinto."),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "La ciudad nunca dormía.", "A cidade nunca dormia."),
            ("caption", "Tres años después...", "Três anos depois..."),
            ("sfx", "¡ZAS!", "PÁ!"),
            ("sfx", "CLIC", "CLIQUE"),
            ("bubble", "El camino es largo y llegas tarde.", "A estrada é longa e você está atrasado."),
            ("bubble", "Dijo que volvería antes del anochecer.", "Ele disse que voltaria antes do anoitecer."),
            ("bubble", "¿Vienes conmigo?", "Você vem comigo?"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "Tenho doze moedas de prata e três mapas."),
        ), longer=1.0),
    ("es", "de"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish tú / usted becomes du / Sie, one per speaker; the Spanish opening ¿ ¡ never appear in a German line.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "¡No te metas conmigo!", "Lass das!"),
            ("bubble", "Algo va mal... lo presiento.", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "La ciudad nunca dormía.", "Die Stadt schlief nie."),
            ("caption", "Tres años después...", "Drei Jahre später..."),
            ("sfx", "¡ZAS!", "WUMMS!"),
            ("sfx", "CLIC", "KLICK"),
            ("bubble", "El camino es largo y llegas tarde.", "Der Weg ist weit, und du kommst zu spät."),
            ("bubble", "Dijo que volvería antes del anochecer.", "Er sagte, er käme vor Einbruch der Dunkelheit zurück."),
            ("bubble", "¿Vienes conmigo?", "Kommst du mit?"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "Ich habe zwölf Silbermünzen und drei Karten."),
        ), longer=1.0),
    ("es", "ru"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish tú / usted becomes ты / вы, one per speaker; the Spanish opening ¿ ¡ never appear in a Russian line.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "¡No te metas conmigo!", "Не лезь!!"),
            ("bubble", "Algo va mal... lo presiento.", "Что-то не так... я чувствую."),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "La ciudad nunca dormía.", "Город никогда не спал."),
            ("caption", "Tres años después...", "Три года спустя..."),
            ("sfx", "¡ZAS!", "БАМ!"),
            ("sfx", "CLIC", "ЩЁЛК"),
            ("bubble", "El camino es largo y llegas tarde.", "Дорога длинная, а ты опоздал."),
            ("bubble", "Dijo que volvería antes del anochecer.", "Он сказал, что вернётся до заката."),
            ("bubble", "¿Vienes conmigo?", "Ты идёшь со мной?"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "У меня двенадцать серебряных монет и три карты."),
        ), longer=1.0),
    ("es", "zh-hans"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish tú / usted becomes 你 / 您, one per speaker; the Spanish opening ¿ ¡ never appear in a Chinese line.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "等等，真的吗？那我明天再来！"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "¡No te metas conmigo!", "别惹我！！"),
            ("bubble", "Algo va mal... lo presiento.", "有点不对劲……我感觉到了。"),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "我们要赶在海盗之前到岛上！"),
            ("caption", "La ciudad nunca dormía.", "这座城市从未入睡。"),
            ("caption", "Tres años después...", "三年后……"),
            ("sfx", "¡ZAS!", "砰！"),
            ("sfx", "CLIC", "咔哒"),
            ("bubble", "El camino es largo y llegas tarde.", "路很远，你来晚了。"),
            ("bubble", "Dijo que volvería antes del anochecer.", "他说他会在天黑前回来。"),
            ("bubble", "¿Vienes conmigo?", "你跟我一起去吗？"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "我有十二枚银币和三张地图。"),
        ), longer=0.6),
    ("es", "zh-hant"): Pair(
        rules=(
            "The Spanish was read by OCR: a word that makes no sense is usually the accented word one mark away (esta / está, ano / año); read it, never translate the slip.",
            "Spanish tú / usted becomes 你 / 您, one per speaker; the Spanish opening ¿ ¡ never appear in a Chinese line.",
        ),
        examples=(
            ("bubble", "Espera, ¿en serio? ¡Entonces vuelvo mañana!", "等等，真的嗎？那我明天再來！"),
            ("bubble", "Buenos días, Sr. Smith. Su informe está listo.", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "¡No te metas conmigo!", "別惹我！！"),
            ("bubble", "Algo va mal... lo presiento.", "有點不對勁……我感覺到了。"),
            ("bubble", "¡Llegaremos a la isla antes que los piratas!", "我們要趕在海盜之前到島上！"),
            ("caption", "La ciudad nunca dormía.", "這座城市從未入睡。"),
            ("caption", "Tres años después...", "三年後……"),
            ("sfx", "¡ZAS!", "砰！"),
            ("sfx", "CLIC", "喀噠"),
            ("bubble", "El camino es largo y llegas tarde.", "路很遠，你來晚了。"),
            ("bubble", "Dijo que volvería antes del anochecer.", "他說他會在天黑前回來。"),
            ("bubble", "¿Vienes conmigo?", "你跟我一起去嗎？"),
            ("bubble", "Tengo doce monedas de plata y tres mapas.", "我有十二枚銀幣和三張地圖。"),
        ), longer=0.6),
    ("pt", "en"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese has no você / o senhor split in English: write you, or a name, an order, sir / ma'am, where the Portuguese chose by relationship.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "Não se meta comigo!", "DON'T MESS WITH ME!!"),
            ("bubble", "Tem algo errado... eu sinto.", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "A cidade nunca dormia.", "THE CITY NEVER SLEPT."),
            ("caption", "Três anos depois...", "THREE YEARS LATER..."),
            ("sfx", "PÁ!", "WHAM!"),
            ("sfx", "CLIQUE", "CLICK"),
            ("bubble", "A estrada é longa e você está atrasado.", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "Você vem comigo?", "ARE YOU COMING WITH ME?"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=1.0),
    ("pt", "ja"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese politeness has no Japanese form: você / o senhor becomes the speaker's own way of talking (plain or です・ます), one per speaker.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "Não se meta comigo!", "ふざけんな！！"),
            ("bubble", "Tem algo errado... eu sinto.", "なにかがおかしい…そう感じる。"),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "海賊より先に島に着くぞ！"),
            ("caption", "A cidade nunca dormia.", "街は眠らなかった。"),
            ("caption", "Três anos depois...", "それから三年後…"),
            ("sfx", "PÁ!", "ドン！"),
            ("sfx", "CLIQUE", "カチッ"),
            ("bubble", "A estrada é longa e você está atrasado.", "道は長いのに、遅刻だぞ。"),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "Você vem comigo?", "一緒に来る？"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=0.6),
    ("pt", "ko"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese você / o senhor becomes the Korean speech level (반말 / 존댓말), one per speaker; never write você.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "Não se meta comigo!", "웃기지 마!!"),
            ("bubble", "Tem algo errado... eu sinto.", "뭔가 이상해... 느껴져."),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "A cidade nunca dormia.", "도시는 잠들지 않았다."),
            ("caption", "Três anos depois...", "그로부터 3년 후..."),
            ("sfx", "PÁ!", "쾅!"),
            ("sfx", "CLIQUE", "딸깍"),
            ("bubble", "A estrada é longa e você está atrasado.", "길은 멀고 너는 늦었어."),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "Você vem comigo?", "나랑 같이 갈래?"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=0.6),
    ("pt", "es"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese and Spanish are close enough to be confused: você / o senhor and tú / usted are the two languages' own words, and the Spanish line must read as Spanish, not as Portuguese with its words changed (não -> no, mas -> pero, muito -> muy).",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "Espera, ¿en serio? ¡Entonces vuelvo mañana!"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "Não se meta comigo!", "¡No te metas conmigo!"),
            ("bubble", "Tem algo errado... eu sinto.", "Algo va mal... lo presiento."),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "A cidade nunca dormia.", "La ciudad nunca dormía."),
            ("caption", "Três anos depois...", "Tres años después..."),
            ("sfx", "PÁ!", "¡ZAS!"),
            ("sfx", "CLIQUE", "CLIC"),
            ("bubble", "A estrada é longa e você está atrasado.", "El camino es largo y llegas tarde."),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "Dijo que volvería antes del anochecer."),
            ("bubble", "Você vem comigo?", "¿Vienes conmigo?"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "Tengo doce monedas de plata y tres mapas."),
        ), longer=1.0),
    ("pt", "de"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese você / o senhor becomes du / Sie, one per speaker; the Portuguese marks (ã, õ, ç) never appear in a German line.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "Não se meta comigo!", "Lass das!"),
            ("bubble", "Tem algo errado... eu sinto.", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "A cidade nunca dormia.", "Die Stadt schlief nie."),
            ("caption", "Três anos depois...", "Drei Jahre später..."),
            ("sfx", "PÁ!", "WUMMS!"),
            ("sfx", "CLIQUE", "KLICK"),
            ("bubble", "A estrada é longa e você está atrasado.", "Der Weg ist weit, und du kommst zu spät."),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "Er sagte, er käme vor Einbruch der Dunkelheit zurück."),
            ("bubble", "Você vem comigo?", "Kommst du mit?"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "Ich habe zwölf Silbermünzen und drei Karten."),
        ), longer=1.0),
    ("pt", "ru"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese você / o senhor becomes ты / вы, one per speaker; the Portuguese marks (ã, õ, ç) never appear in a Russian line.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "Não se meta comigo!", "Не лезь!!"),
            ("bubble", "Tem algo errado... eu sinto.", "Что-то не так... я чувствую."),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "A cidade nunca dormia.", "Город никогда не спал."),
            ("caption", "Três anos depois...", "Три года спустя..."),
            ("sfx", "PÁ!", "БАМ!"),
            ("sfx", "CLIQUE", "ЩЁЛК"),
            ("bubble", "A estrada é longa e você está atrasado.", "Дорога длинная, а ты опоздал."),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "Он сказал, что вернётся до заката."),
            ("bubble", "Você vem comigo?", "Ты идёшь со мной?"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "У меня двенадцать серебряных монет и три карты."),
        ), longer=1.0),
    ("pt", "zh-hans"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese você / o senhor becomes 你 / 您, one per speaker.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "等等，真的吗？那我明天再来！"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "Não se meta comigo!", "别惹我！！"),
            ("bubble", "Tem algo errado... eu sinto.", "有点不对劲……我感觉到了。"),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "我们要赶在海盗之前到岛上！"),
            ("caption", "A cidade nunca dormia.", "这座城市从未入睡。"),
            ("caption", "Três anos depois...", "三年后……"),
            ("sfx", "PÁ!", "砰！"),
            ("sfx", "CLIQUE", "咔哒"),
            ("bubble", "A estrada é longa e você está atrasado.", "路很远，你来晚了。"),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "他说他会在天黑前回来。"),
            ("bubble", "Você vem comigo?", "你跟我一起去吗？"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "我有十二枚银币和三张地图。"),
        ), longer=0.6),
    ("pt", "zh-hant"): Pair(
        rules=(
            "The Portuguese was read by OCR: a word that makes no sense is usually the marked word one sign away (nao / não, e / é); read it, never translate the slip.",
            "Portuguese você / o senhor becomes 你 / 您, one per speaker.",
        ),
        examples=(
            ("bubble", "Espera, sério? Então eu volto amanhã!", "等等，真的嗎？那我明天再來！"),
            ("bubble", "Bom dia, Sr. Smith. Seu relatório está pronto.", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "Não se meta comigo!", "別惹我！！"),
            ("bubble", "Tem algo errado... eu sinto.", "有點不對勁……我感覺到了。"),
            ("bubble", "Vamos chegar à ilha antes dos piratas!", "我們要趕在海盜之前到島上！"),
            ("caption", "A cidade nunca dormia.", "這座城市從未入睡。"),
            ("caption", "Três anos depois...", "三年後……"),
            ("sfx", "PÁ!", "砰！"),
            ("sfx", "CLIQUE", "喀噠"),
            ("bubble", "A estrada é longa e você está atrasado.", "路很遠，你來晚了。"),
            ("bubble", "Ele disse que voltaria antes do anoitecer.", "他說他會在天黑前回來。"),
            ("bubble", "Você vem comigo?", "你跟我一起去嗎？"),
            ("bubble", "Tenho doze moedas de prata e três mapas.", "我有十二枚銀幣和三張地圖。"),
        ), longer=0.6),
    ("de", "en"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes English you plus word choice (a name, an order, sir / ma'am, please); keep the Sie formality in how people address each other.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "Lass das!", "DON'T MESS WITH ME!!"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "Die Stadt schlief nie.", "THE CITY NEVER SLEPT."),
            ("caption", "Drei Jahre später...", "THREE YEARS LATER..."),
            ("sfx", "WUMMS!", "WHAM!"),
            ("sfx", "KLICK", "CLICK"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "Kommst du mit?", "ARE YOU COMING WITH ME?"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=1.0),
    ("de", "ja"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes the speaker's own way of talking in Japanese (plain or です・ます), one per speaker; the Sie formality is not lost.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "Lass das!", "ふざけんな！！"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "なにかがおかしい…そう感じる。"),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "海賊より先に島に着くぞ！"),
            ("caption", "Die Stadt schlief nie.", "街は眠らなかった。"),
            ("caption", "Drei Jahre später...", "それから三年後…"),
            ("sfx", "WUMMS!", "ドン！"),
            ("sfx", "KLICK", "カチッ"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "道は長いのに、遅刻だぞ。"),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "Kommst du mit?", "一緒に来る？"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=0.6),
    ("de", "ko"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes the Korean speech level (반말 / 존댓말), one per speaker.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "Lass das!", "웃기지 마!!"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "뭔가 이상해... 느껴져."),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "Die Stadt schlief nie.", "도시는 잠들지 않았다."),
            ("caption", "Drei Jahre später...", "그로부터 3년 후..."),
            ("sfx", "WUMMS!", "쾅!"),
            ("sfx", "KLICK", "딸깍"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "길은 멀고 너는 늦었어."),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "Kommst du mit?", "나랑 같이 갈래?"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=0.6),
    ("de", "es"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes tú / usted, one per speaker; German's long compounds are split into words before they are translated.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "Espera, ¿en serio? ¡Entonces vuelvo mañana!"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "Lass das!", "¡No te metas conmigo!"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "Algo va mal... lo presiento."),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "Die Stadt schlief nie.", "La ciudad nunca dormía."),
            ("caption", "Drei Jahre später...", "Tres años después..."),
            ("sfx", "WUMMS!", "¡ZAS!"),
            ("sfx", "KLICK", "CLIC"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "El camino es largo y llegas tarde."),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "Dijo que volvería antes del anochecer."),
            ("bubble", "Kommst du mit?", "¿Vienes conmigo?"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "Tengo doce monedas de plata y tres mapas."),
        ), longer=1.0),
    ("de", "pt"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes você / o senhor, one per speaker; German's long compounds are split into words before they are translated.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "Lass das!", "Não se meta comigo!"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "Tem algo errado... eu sinto."),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "Die Stadt schlief nie.", "A cidade nunca dormia."),
            ("caption", "Drei Jahre später...", "Três anos depois..."),
            ("sfx", "WUMMS!", "PÁ!"),
            ("sfx", "KLICK", "CLIQUE"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "A estrada é longa e você está atrasado."),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "Ele disse que voltaria antes do anoitecer."),
            ("bubble", "Kommst du mit?", "Você vem comigo?"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "Tenho doze moedas de prata e três mapas."),
        ), longer=1.0),
    ("de", "ru"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes ты / вы, one per speaker; German's long compounds are split into words before they are translated.",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "Lass das!", "Не лезь!!"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "Что-то не так... я чувствую."),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "Die Stadt schlief nie.", "Город никогда не спал."),
            ("caption", "Drei Jahre später...", "Три года спустя..."),
            ("sfx", "WUMMS!", "БАМ!"),
            ("sfx", "KLICK", "ЩЁЛК"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "Дорога длинная, а ты опоздал."),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "Он сказал, что вернётся до заката."),
            ("bubble", "Kommst du mit?", "Ты идёшь со мной?"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "У меня двенадцать серебряных монет и три карты."),
        ), longer=1.0),
    ("de", "zh-hans"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes 你 / 您, one per speaker; a German compound that names one thing stays one word in Chinese when Chinese has one (Haustür -> 大门).",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "等等，真的吗？那我明天再来！"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "Lass das!", "别惹我！！"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "有点不对劲……我感觉到了。"),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "我们要赶在海盗之前到岛上！"),
            ("caption", "Die Stadt schlief nie.", "这座城市从未入睡。"),
            ("caption", "Drei Jahre später...", "三年后……"),
            ("sfx", "WUMMS!", "砰！"),
            ("sfx", "KLICK", "咔哒"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "路很远，你来晚了。"),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "他说他会在天黑前回来。"),
            ("bubble", "Kommst du mit?", "你跟我一起去吗？"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "我有十二枚银币和三张地图。"),
        ), longer=0.6),
    ("de", "zh-hant"): Pair(
        rules=(
            "The German was read by OCR: a compound split at a line end or by a gap is one word (Haus- / tür = Haustür); join it before translating.",
            "German du / Sie becomes 你 / 您, one per speaker; a German compound that names one thing stays one word in Chinese when Chinese has one (Haustür -> 大門).",
        ),
        examples=(
            ("bubble", "Warte, echt? Dann komme ich morgen wieder!", "等等，真的嗎？那我明天再來！"),
            ("bubble", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig.", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "Lass das!", "別惹我！！"),
            ("bubble", "Irgendwas stimmt nicht... ich spüre es.", "有點不對勁……我感覺到了。"),
            ("bubble", "Wir sind vor den Piraten auf der Insel!", "我們要趕在海盜之前到島上！"),
            ("caption", "Die Stadt schlief nie.", "這座城市從未入睡。"),
            ("caption", "Drei Jahre später...", "三年後……"),
            ("sfx", "WUMMS!", "砰！"),
            ("sfx", "KLICK", "喀噠"),
            ("bubble", "Der Weg ist weit, und du kommst zu spät.", "路很遠，你來晚了。"),
            ("bubble", "Er sagte, er käme vor Einbruch der Dunkelheit zurück.", "他說他會在天黑前回來。"),
            ("bubble", "Kommst du mit?", "你跟我一起去嗎？"),
            ("bubble", "Ich habe zwölf Silbermünzen und drei Karten.", "我有十二枚銀幣和三張地圖。"),
        ), longer=0.6),
    ("ru", "en"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes English you plus word choice (a name, an order, sir / ma'am, please); keep the вы formality between people in how they address each other.",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "Не лезь!!", "DON'T MESS WITH ME!!"),
            ("bubble", "Что-то не так... я чувствую.", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "Город никогда не спал.", "THE CITY NEVER SLEPT."),
            ("caption", "Три года спустя...", "THREE YEARS LATER..."),
            ("sfx", "БАМ!", "WHAM!"),
            ("sfx", "ЩЁЛК", "CLICK"),
            ("bubble", "Дорога длинная, а ты опоздал.", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "Он сказал, что вернётся до заката.", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "Ты идёшь со мной?", "ARE YOU COMING WITH ME?"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=1.0),
    ("ru", "ja"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes the speaker's own way of talking in Japanese (plain or です・ます), one per speaker.",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "Не лезь!!", "ふざけんな！！"),
            ("bubble", "Что-то не так... я чувствую.", "なにかがおかしい…そう感じる。"),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "海賊より先に島に着くぞ！"),
            ("caption", "Город никогда не спал.", "街は眠らなかった。"),
            ("caption", "Три года спустя...", "それから三年後…"),
            ("sfx", "БАМ!", "ドン！"),
            ("sfx", "ЩЁЛК", "カチッ"),
            ("bubble", "Дорога длинная, а ты опоздал.", "道は長いのに、遅刻だぞ。"),
            ("bubble", "Он сказал, что вернётся до заката.", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "Ты идёшь со мной?", "一緒に来る？"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=0.6),
    ("ru", "ko"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes the Korean speech level (반말 / 존댓말), one per speaker.",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "Не лезь!!", "웃기지 마!!"),
            ("bubble", "Что-то не так... я чувствую.", "뭔가 이상해... 느껴져."),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "Город никогда не спал.", "도시는 잠들지 않았다."),
            ("caption", "Три года спустя...", "그로부터 3년 후..."),
            ("sfx", "БАМ!", "쾅!"),
            ("sfx", "ЩЁЛК", "딸깍"),
            ("bubble", "Дорога длинная, а ты опоздал.", "길은 멀고 너는 늦었어."),
            ("bubble", "Он сказал, что вернётся до заката.", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "Ты идёшь со мной?", "나랑 같이 갈래?"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=0.6),
    ("ru", "es"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes tú / usted, one per speaker; a Russian name is written as the Spanish reader knows it (Иван -> Iván).",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "Espera, ¿en serio? ¡Entonces vuelvo mañana!"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "Не лезь!!", "¡No te metas conmigo!"),
            ("bubble", "Что-то не так... я чувствую.", "Algo va mal... lo presiento."),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "Город никогда не спал.", "La ciudad nunca dormía."),
            ("caption", "Три года спустя...", "Tres años después..."),
            ("sfx", "БАМ!", "¡ZAS!"),
            ("sfx", "ЩЁЛК", "CLIC"),
            ("bubble", "Дорога длинная, а ты опоздал.", "El camino es largo y llegas tarde."),
            ("bubble", "Он сказал, что вернётся до заката.", "Dijo que volvería antes del anochecer."),
            ("bubble", "Ты идёшь со мной?", "¿Vienes conmigo?"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "Tengo doce monedas de plata y tres mapas."),
        ), longer=1.0),
    ("ru", "pt"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes você / o senhor, one per speaker; a Russian name is written as the Portuguese reader knows it (Иван -> Ivan).",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "Не лезь!!", "Não se meta comigo!"),
            ("bubble", "Что-то не так... я чувствую.", "Tem algo errado... eu sinto."),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "Город никогда не спал.", "A cidade nunca dormia."),
            ("caption", "Три года спустя...", "Três anos depois..."),
            ("sfx", "БАМ!", "PÁ!"),
            ("sfx", "ЩЁЛК", "CLIQUE"),
            ("bubble", "Дорога длинная, а ты опоздал.", "A estrada é longa e você está atrasado."),
            ("bubble", "Он сказал, что вернётся до заката.", "Ele disse que voltaria antes do anoitecer."),
            ("bubble", "Ты идёшь со мной?", "Você vem comigo?"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "Tenho doze moedas de prata e três mapas."),
        ), longer=1.0),
    ("ru", "de"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes du / Sie, one per speaker; a Russian name keeps its usual German form (Иван -> Iwan, Наташа -> Natascha).",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "Не лезь!!", "Lass das!"),
            ("bubble", "Что-то не так... я чувствую.", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "Город никогда не спал.", "Die Stadt schlief nie."),
            ("caption", "Три года спустя...", "Drei Jahre später..."),
            ("sfx", "БАМ!", "WUMMS!"),
            ("sfx", "ЩЁЛК", "KLICK"),
            ("bubble", "Дорога длинная, а ты опоздал.", "Der Weg ist weit, und du kommst zu spät."),
            ("bubble", "Он сказал, что вернётся до заката.", "Er sagte, er käme vor Einbruch der Dunkelheit zurück."),
            ("bubble", "Ты идёшь со мной?", "Kommst du mit?"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "Ich habe zwölf Silbermünzen und drei Karten."),
        ), longer=1.0),
    ("ru", "zh-hans"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes 你 / 您, one per speaker; a Russian name is written by sound in Chinese characters (Иван -> 伊万).",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "等等，真的吗？那我明天再来！"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "Не лезь!!", "别惹我！！"),
            ("bubble", "Что-то не так... я чувствую.", "有点不对劲……我感觉到了。"),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "我们要赶在海盗之前到岛上！"),
            ("caption", "Город никогда не спал.", "这座城市从未入睡。"),
            ("caption", "Три года спустя...", "三年后……"),
            ("sfx", "БАМ!", "砰！"),
            ("sfx", "ЩЁЛК", "咔哒"),
            ("bubble", "Дорога длинная, а ты опоздал.", "路很远，你来晚了。"),
            ("bubble", "Он сказал, что вернётся до заката.", "他说他会在天黑前回来。"),
            ("bubble", "Ты идёшь со мной?", "你跟我一起去吗？"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "我有十二枚银币和三张地图。"),
        ), longer=0.6),
    ("ru", "zh-hant"): Pair(
        rules=(
            "The Russian was read by OCR: a Latin-looking letter inside a Russian word is that Russian letter (р / p, с / c, у / y); read the Russian word.",
            "Russian ты / вы becomes 你 / 您, one per speaker; a Russian name is written by sound in Chinese characters (伊凡).",
        ),
        examples=(
            ("bubble", "Погоди, правда? Тогда я завтра вернусь!", "等等，真的嗎？那我明天再來！"),
            ("bubble", "Доброе утро, мистер Смит. Ваш отчёт готов.", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "Не лезь!!", "別惹我！！"),
            ("bubble", "Что-то не так... я чувствую.", "有點不對勁……我感覺到了。"),
            ("bubble", "Мы доберёмся до острова раньше пиратов!", "我們要趕在海盜之前到島上！"),
            ("caption", "Город никогда не спал.", "這座城市從未入睡。"),
            ("caption", "Три года спустя...", "三年後……"),
            ("sfx", "БАМ!", "砰！"),
            ("sfx", "ЩЁЛК", "喀噠"),
            ("bubble", "Дорога длинная, а ты опоздал.", "路很遠，你來晚了。"),
            ("bubble", "Он сказал, что вернётся до заката.", "他說他會在天黑前回來。"),
            ("bubble", "Ты идёшь со мной?", "你跟我一起去嗎？"),
            ("bubble", "У меня двенадцать серебряных монет и три карты.", "我有十二枚銀幣和三張地圖。"),
        ), longer=0.6),
    ("zh-hans", "en"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes English you plus word choice (a name, an order, sir / ma'am, please); a Chinese subject left out is supplied from the picture.",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "别惹我！！", "DON'T MESS WITH ME!!"),
            ("bubble", "有点不对劲……我感觉到了。", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "我们要赶在海盗之前到岛上！", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "这座城市从未入睡。", "THE CITY NEVER SLEPT."),
            ("caption", "三年后……", "THREE YEARS LATER..."),
            ("sfx", "砰！", "WHAM!"),
            ("sfx", "咔哒", "CLICK"),
            ("bubble", "路很远，你来晚了。", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "他说他会在天黑前回来。", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "你跟我一起去吗？", "ARE YOU COMING WITH ME?"),
            ("bubble", "我有十二枚银币和三张地图。", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=2.2),
    ("zh-hans", "ja"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes the speaker's own way of talking in Japanese (plain or です・ます); a Chinese subject left out stays out in Japanese when Japanese would leave it out.",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "别惹我！！", "ふざけんな！！"),
            ("bubble", "有点不对劲……我感觉到了。", "なにかがおかしい…そう感じる。"),
            ("bubble", "我们要赶在海盗之前到岛上！", "海賊より先に島に着くぞ！"),
            ("caption", "这座城市从未入睡。", "街は眠らなかった。"),
            ("caption", "三年后……", "それから三年後…"),
            ("sfx", "砰！", "ドン！"),
            ("sfx", "咔哒", "カチッ"),
            ("bubble", "路很远，你来晚了。", "道は長いのに、遅刻だぞ。"),
            ("bubble", "他说他会在天黑前回来。", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "你跟我一起去吗？", "一緒に来る？"),
            ("bubble", "我有十二枚银币和三张地图。", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=1.6),
    ("zh-hans", "ko"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes the Korean speech level (반말 / 존댓말), one per speaker; a Chinese subject left out is supplied where Korean needs it.",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "别惹我！！", "웃기지 마!!"),
            ("bubble", "有点不对劲……我感觉到了。", "뭔가 이상해... 느껴져."),
            ("bubble", "我们要赶在海盗之前到岛上！", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "这座城市从未入睡。", "도시는 잠들지 않았다."),
            ("caption", "三年后……", "그로부터 3년 후..."),
            ("sfx", "砰！", "쾅!"),
            ("sfx", "咔哒", "딸깍"),
            ("bubble", "路很远，你来晚了。", "길은 멀고 너는 늦었어."),
            ("bubble", "他说他会在天黑前回来。", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "你跟我一起去吗？", "나랑 같이 갈래?"),
            ("bubble", "我有十二枚银币和三张地图。", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=1.6),
    ("zh-hans", "es"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes tú / usted, one per speaker; Chinese clauses joined without a word are joined by the Spanish connector the sense needs (y, pero, porque).",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "Espera, ¿en serio? ¡Entonces vuelvo mañana!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "别惹我！！", "¡No te metas conmigo!"),
            ("bubble", "有点不对劲……我感觉到了。", "Algo va mal... lo presiento."),
            ("bubble", "我们要赶在海盗之前到岛上！", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "这座城市从未入睡。", "La ciudad nunca dormía."),
            ("caption", "三年后……", "Tres años después..."),
            ("sfx", "砰！", "¡ZAS!"),
            ("sfx", "咔哒", "CLIC"),
            ("bubble", "路很远，你来晚了。", "El camino es largo y llegas tarde."),
            ("bubble", "他说他会在天黑前回来。", "Dijo que volvería antes del anochecer."),
            ("bubble", "你跟我一起去吗？", "¿Vienes conmigo?"),
            ("bubble", "我有十二枚银币和三张地图。", "Tengo doce monedas de plata y tres mapas."),
        ), longer=2.2),
    ("zh-hans", "pt"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes você / o senhor, one per speaker; Chinese clauses joined without a word are joined by the Portuguese connector the sense needs (e, mas, porque).",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "别惹我！！", "Não se meta comigo!"),
            ("bubble", "有点不对劲……我感觉到了。", "Tem algo errado... eu sinto."),
            ("bubble", "我们要赶在海盗之前到岛上！", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "这座城市从未入睡。", "A cidade nunca dormia."),
            ("caption", "三年后……", "Três anos depois..."),
            ("sfx", "砰！", "PÁ!"),
            ("sfx", "咔哒", "CLIQUE"),
            ("bubble", "路很远，你来晚了。", "A estrada é longa e você está atrasado."),
            ("bubble", "他说他会在天黑前回来。", "Ele disse que voltaria antes do anoitecer."),
            ("bubble", "你跟我一起去吗？", "Você vem comigo?"),
            ("bubble", "我有十二枚银币和三张地图。", "Tenho doze moedas de prata e três mapas."),
        ), longer=2.2),
    ("zh-hans", "de"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes du / Sie, one per speaker; Chinese has no tense endings, so the German tense comes from the scene (past narration stays past).",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "别惹我！！", "Lass das!"),
            ("bubble", "有点不对劲……我感觉到了。", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "我们要赶在海盗之前到岛上！", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "这座城市从未入睡。", "Die Stadt schlief nie."),
            ("caption", "三年后……", "Drei Jahre später..."),
            ("sfx", "砰！", "WUMMS!"),
            ("sfx", "咔哒", "KLICK"),
            ("bubble", "路很远，你来晚了。", "Der Weg ist weit, und du kommst zu spät."),
            ("bubble", "他说他会在天黑前回来。", "Er sagte, er käme vor Einbruch der Dunkelheit zurück."),
            ("bubble", "你跟我一起去吗？", "Kommst du mit?"),
            ("bubble", "我有十二枚银币和三张地图。", "Ich habe zwölf Silbermünzen und drei Karten."),
        ), longer=2.2),
    ("zh-hans", "ru"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "Chinese 你 / 您 becomes ты / вы, one per speaker; Chinese has no tense endings, so the Russian tense and aspect come from the scene.",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "别惹我！！", "Не лезь!!"),
            ("bubble", "有点不对劲……我感觉到了。", "Что-то не так... я чувствую."),
            ("bubble", "我们要赶在海盗之前到岛上！", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "这座城市从未入睡。", "Город никогда не спал."),
            ("caption", "三年后……", "Три года спустя..."),
            ("sfx", "砰！", "БАМ!"),
            ("sfx", "咔哒", "ЩЁЛК"),
            ("bubble", "路很远，你来晚了。", "Дорога длинная, а ты опоздал."),
            ("bubble", "他说他会在天黑前回来。", "Он сказал, что вернётся до заката."),
            ("bubble", "你跟我一起去吗？", "Ты идёшь со мной?"),
            ("bubble", "我有十二枚银币和三张地图。", "У меня двенадцать серебряных монет и три карты."),
        ), longer=1.6),
    ("zh-hans", "zh-hant"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Simplified, so a Traditional form in the reading is the same character.",
            "The source is Simplified: write Traditional characters only (this is a script change, not a rewording), and keep every character's meaning.",
        ),
        examples=(
            ("bubble", "等等，真的吗？那我明天再来！", "等等，真的嗎？那我明天再來！"),
            ("bubble", "早上好，史密斯先生。您的报告准备好了。", "早安，史密斯先生。您的報告準備好了。"),
            ("bubble", "别惹我！！", "別惹我！！"),
            ("bubble", "有点不对劲……我感觉到了。", "有點不對勁……我感覺到了。"),
            ("bubble", "我们要赶在海盗之前到岛上！", "我們要趕在海盜之前到島上！"),
            ("caption", "这座城市从未入睡。", "這座城市從未入睡。"),
            ("caption", "三年后……", "三年後……"),
            ("sfx", "砰！", "砰！"),
            ("sfx", "咔哒", "喀噠"),
            ("bubble", "路很远，你来晚了。", "路很遠，你來晚了。"),
            ("bubble", "他说他会在天黑前回来。", "他說他會在天黑前回來。"),
            ("bubble", "你跟我一起去吗？", "你跟我一起去嗎？"),
            ("bubble", "我有十二枚银币和三张地图。", "我有十二枚銀幣和三張地圖。"),
        ), longer=1.0),
    ("zh-hant", "en"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes English you plus word choice (a name, an order, sir / ma'am, please); a Chinese subject left out is supplied from the picture.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "WAIT, REALLY? THEN I'LL COME BACK TOMORROW!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "GOOD MORNING, MR. SMITH. YOUR REPORT IS READY."),
            ("bubble", "別惹我！！", "DON'T MESS WITH ME!!"),
            ("bubble", "有點不對勁……我感覺到了。", "SOMETHING IS WRONG... I CAN FEEL IT."),
            ("bubble", "我們要趕在海盜之前到島上！", "WE'LL BEAT THE PIRATES TO THE ISLAND!"),
            ("caption", "這座城市從未入睡。", "THE CITY NEVER SLEPT."),
            ("caption", "三年後……", "THREE YEARS LATER..."),
            ("sfx", "砰！", "WHAM!"),
            ("sfx", "喀噠", "CLICK"),
            ("bubble", "路很遠，你來晚了。", "THE ROAD IS LONG AND YOU ARE LATE."),
            ("bubble", "他說他會在天黑前回來。", "HE SAID HE WOULD COME BACK BEFORE NIGHTFALL."),
            ("bubble", "你跟我一起去嗎？", "ARE YOU COMING WITH ME?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "I HAVE TWELVE SILVER COINS AND THREE MAPS."),
        ), longer=2.2),
    ("zh-hant", "ja"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes the speaker's own way of talking in Japanese (plain or です・ます); a vertical column is one line, read downwards.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "えっ、ほんとに？じゃあ明日また来るね！"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "おはようございます、スミスさん。報告書ができました。"),
            ("bubble", "別惹我！！", "ふざけんな！！"),
            ("bubble", "有點不對勁……我感覺到了。", "なにかがおかしい…そう感じる。"),
            ("bubble", "我們要趕在海盜之前到島上！", "海賊より先に島に着くぞ！"),
            ("caption", "這座城市從未入睡。", "街は眠らなかった。"),
            ("caption", "三年後……", "それから三年後…"),
            ("sfx", "砰！", "ドン！"),
            ("sfx", "喀噠", "カチッ"),
            ("bubble", "路很遠，你來晚了。", "道は長いのに、遅刻だぞ。"),
            ("bubble", "他說他會在天黑前回來。", "彼は日暮れ前に戻ると言った。"),
            ("bubble", "你跟我一起去嗎？", "一緒に来る？"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "銀貨を十二枚と地図を三枚持っている。"),
        ), longer=1.6),
    ("zh-hant", "ko"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes the Korean speech level (반말 / 존댓말), one per speaker; a vertical column is one line, read downwards.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "어? 진짜? 그럼 내일 또 올게!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "좋은 아침입니다, 스미스 씨. 보고서가 준비됐습니다."),
            ("bubble", "別惹我！！", "웃기지 마!!"),
            ("bubble", "有點不對勁……我感覺到了。", "뭔가 이상해... 느껴져."),
            ("bubble", "我們要趕在海盜之前到島上！", "해적보다 먼저 섬에 도착할 거야!"),
            ("caption", "這座城市從未入睡。", "도시는 잠들지 않았다."),
            ("caption", "三年後……", "그로부터 3년 후..."),
            ("sfx", "砰！", "쾅!"),
            ("sfx", "喀噠", "딸깍"),
            ("bubble", "路很遠，你來晚了。", "길은 멀고 너는 늦었어."),
            ("bubble", "他說他會在天黑前回來。", "그는 해 지기 전에 돌아온다고 했어."),
            ("bubble", "你跟我一起去嗎？", "나랑 같이 갈래?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "은화 열두 개하고 지도 세 장이 있어."),
        ), longer=1.6),
    ("zh-hant", "es"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes tú / usted, one per speaker; Chinese clauses joined without a word are joined by the Spanish connector the sense needs.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "Espera, ¿en serio? ¡Entonces vuelvo mañana!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "Buenos días, Sr. Smith. Su informe está listo."),
            ("bubble", "別惹我！！", "¡No te metas conmigo!"),
            ("bubble", "有點不對勁……我感覺到了。", "Algo va mal... lo presiento."),
            ("bubble", "我們要趕在海盜之前到島上！", "¡Llegaremos a la isla antes que los piratas!"),
            ("caption", "這座城市從未入睡。", "La ciudad nunca dormía."),
            ("caption", "三年後……", "Tres años después..."),
            ("sfx", "砰！", "¡ZAS!"),
            ("sfx", "喀噠", "CLIC"),
            ("bubble", "路很遠，你來晚了。", "El camino es largo y llegas tarde."),
            ("bubble", "他說他會在天黑前回來。", "Dijo que volvería antes del anochecer."),
            ("bubble", "你跟我一起去嗎？", "¿Vienes conmigo?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "Tengo doce monedas de plata y tres mapas."),
        ), longer=2.2),
    ("zh-hant", "pt"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes você / o senhor, one per speaker; Chinese clauses joined without a word are joined by the Portuguese connector the sense needs.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "Espera, sério? Então eu volto amanhã!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "Bom dia, Sr. Smith. Seu relatório está pronto."),
            ("bubble", "別惹我！！", "Não se meta comigo!"),
            ("bubble", "有點不對勁……我感覺到了。", "Tem algo errado... eu sinto."),
            ("bubble", "我們要趕在海盜之前到島上！", "Vamos chegar à ilha antes dos piratas!"),
            ("caption", "這座城市從未入睡。", "A cidade nunca dormia."),
            ("caption", "三年後……", "Três anos depois..."),
            ("sfx", "砰！", "PÁ!"),
            ("sfx", "喀噠", "CLIQUE"),
            ("bubble", "路很遠，你來晚了。", "A estrada é longa e você está atrasado."),
            ("bubble", "他說他會在天黑前回來。", "Ele disse que voltaria antes do anoitecer."),
            ("bubble", "你跟我一起去嗎？", "Você vem comigo?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "Tenho doze moedas de prata e três mapas."),
        ), longer=2.2),
    ("zh-hant", "de"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes du / Sie, one per speaker; Chinese has no tense endings, so the German tense comes from the scene.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "Warte, echt? Dann komme ich morgen wieder!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "Guten Morgen, Herr Smith. Ihr Bericht ist fertig."),
            ("bubble", "別惹我！！", "Lass das!"),
            ("bubble", "有點不對勁……我感覺到了。", "Irgendwas stimmt nicht... ich spüre es."),
            ("bubble", "我們要趕在海盜之前到島上！", "Wir sind vor den Piraten auf der Insel!"),
            ("caption", "這座城市從未入睡。", "Die Stadt schlief nie."),
            ("caption", "三年後……", "Drei Jahre später..."),
            ("sfx", "砰！", "WUMMS!"),
            ("sfx", "喀噠", "KLICK"),
            ("bubble", "路很遠，你來晚了。", "Der Weg ist weit, und du kommst zu spät."),
            ("bubble", "他說他會在天黑前回來。", "Er sagte, er käme vor Einbruch der Dunkelheit zurück."),
            ("bubble", "你跟我一起去嗎？", "Kommst du mit?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "Ich habe zwölf Silbermünzen und drei Karten."),
        ), longer=2.2),
    ("zh-hant", "ru"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "Chinese 你 / 您 becomes ты / вы, one per speaker; Chinese has no tense endings, so the Russian tense and aspect come from the scene.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "Погоди, правда? Тогда я завтра вернусь!"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "Доброе утро, мистер Смит. Ваш отчёт готов."),
            ("bubble", "別惹我！！", "Не лезь!!"),
            ("bubble", "有點不對勁……我感覺到了。", "Что-то не так... я чувствую."),
            ("bubble", "我們要趕在海盜之前到島上！", "Мы доберёмся до острова раньше пиратов!"),
            ("caption", "這座城市從未入睡。", "Город никогда не спал."),
            ("caption", "三年後……", "Три года спустя..."),
            ("sfx", "砰！", "БАМ!"),
            ("sfx", "喀噠", "ЩЁЛК"),
            ("bubble", "路很遠，你來晚了。", "Дорога длинная, а ты опоздал."),
            ("bubble", "他說他會在天黑前回來。", "Он сказал, что вернётся до заката."),
            ("bubble", "你跟我一起去嗎？", "Ты идёшь со мной?"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "У меня двенадцать серебряных монет и три карты."),
        ), longer=1.6),
    ("zh-hant", "zh-hans"): Pair(
        rules=(
            "The Chinese was read by OCR: a look-alike character is the one the sentence needs (日 / 目, 己 / 已); the source is Traditional, so a Simplified form in the reading is the same character.",
            "The source is Traditional: write Simplified characters only (this is a script change, not a rewording), and keep every character's meaning.",
        ),
        examples=(
            ("bubble", "等等，真的嗎？那我明天再來！", "等等，真的吗？那我明天再来！"),
            ("bubble", "早安，史密斯先生。您的報告準備好了。", "早上好，史密斯先生。您的报告准备好了。"),
            ("bubble", "別惹我！！", "别惹我！！"),
            ("bubble", "有點不對勁……我感覺到了。", "有点不对劲……我感觉到了。"),
            ("bubble", "我們要趕在海盜之前到島上！", "我们要赶在海盗之前到岛上！"),
            ("caption", "這座城市從未入睡。", "这座城市从未入睡。"),
            ("caption", "三年後……", "三年后……"),
            ("sfx", "砰！", "砰！"),
            ("sfx", "喀噠", "咔哒"),
            ("bubble", "路很遠，你來晚了。", "路很远，你来晚了。"),
            ("bubble", "他說他會在天黑前回來。", "他说他会在天黑前回来。"),
            ("bubble", "你跟我一起去嗎？", "你跟我一起去吗？"),
            ("bubble", "我有十二枚銀幣和三張地圖。", "我有十二枚银币和三张地图。"),
        ), longer=1.0),
}


def pair(src, dst):
    return PAIRS.get((src, dst))


# ---------------------------------------------------------------- polish: the target language's own marks, the same on every page
# The model mixes "..." / "…" / "……" from page to page and carries the source's marks over (。 in a Korean line, ! in a
# Japanese one). What a line's marks should be does not need a model: it is fixed here, after the reply is read.
_FULL_ASCII = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
_FULL_ASCII[0x3000] = 0x20
_DOTS = re.compile(r"(?:[.．]{2,}|[…‥]+|・{2,})[.．…‥]*")
_ONLY_MARKS = re.compile(r"^[\s.．…‥・!?！？~〜～\-—―ー]*$")
_CJK = r"぀-ヿ㐀-鿿＀-￯　-〿"
# the six new Latin-script / Cyrillic targets: the polish passes that go beyond the base (a letter after ?!, the quotes) run
# for these only, so English and Korean keep exactly the output they had
_NEW_WORD_LANGS = ("es", "pt", "de", "ru", "fr", "id", "it", "pl", "uk", "vi")


# a Japanese / Korean suffix of address left on a name in English ("Saito-kun", "Min-su-ssi"): dropped unless the project keeps them
# a name in Latin (accented Spanish / Portuguese / German letters too) or Cyrillic, then the suffix: José-kun, Кэнта-кун
# an English name for the base's own drop rule (unchanged: an ASCII capital, ASCII letters, one hyphenated second part)
_HON_EN_BASE = re.compile(r"\b([A-Z][A-Za-z']*(?:-[a-z]+)?)-(?:kun|san|chan|sama|dono|tan|ssi|nim)\b(?!-)")
# a name for the newer targets' drop rules: capital (accented or Cyrillic) letters, an optional hyphenated second part
_HON_NAME = r"[A-ZÀ-ÞА-ЯЁ][A-Za-zÀ-ÿА-яЁё']*(?:-[A-Za-zÀ-ÿА-яЁё']+)?"
_HON_EN = re.compile(r"\b(%s)-(?:kun|san|chan|sama|dono|tan|ssi|nim)\b(?!-)" % _HON_NAME)
_HON_RU = re.compile(r"\b(%s)-(?:кун|сан|тян|чан|сама|доно|сэмпай|семпай|сенсей|сси|ним|оппа|сонбэ)\b(?!-)" % _HON_NAME)


def polish(text, dst, honorifics="drop"):
    """A translated line with the target language's punctuation, the same way on every page. Words are never changed.
    Word-spaced targets (ko, en, es, pt, de, ru): half-width marks and digits, "..." for every kind of ellipsis, no 。 、
    「」, ~ and — for the Japanese ー 〜 ― (Russian quotes become « »). Japanese: full-width ！ ？ 、 and … for every kind of
    ellipsis, 〜 for ~, no spaces between Japanese letters. Chinese (both scripts): full-width ！ ？ ， 。 ： ； and …… (two
    characters, always), no spaces between Chinese characters, the script's own quotes (zh-hans “ ” / zh-hant 「 」). Any
    target: a line that is ONE pair of quote brackets loses them (the balloon is the quote); the bracketed phrase inside
    a longer line comes over to the target's own quote marks. Spanish opening ¿ ¡ are the translator's (never added
    here): a line that already has them keeps them. The space-after-! / ? repair is for the new word-spaced targets
    (es, pt, de, ru) and only before a following word: English and Korean lines come out exactly as they always did."""
    t = (text or "").strip()
    if not t:
        return t
    t = re.sub(r"\*+([^*\n]+)\*+", r"\1", t)   # *Slurp*, **No!**: chat-style marks, never lettered
    T = langs.target(dst)
    if len(t) > 2 and t[0] in "「『" and t[-1] in "」』" and not re.search(r"[「『」』]", t[1:-1]):
        t = t[1:-1].strip()                     # the whole line in quote brackets: a balloon already is the quote (every target)
    if T.fullwidth_marks and dst in ("zh-hans", "zh-hant"):
        t = _cjk_polish(t, dst)
    elif T.fullwidth_marks:                     # ja
        # … once, or …… where the line had a long pause (two or more ellipses, six or more dots)
        t = _DOTS.sub(lambda m: "……" if sum(3 if c in "…‥" else 1 for c in m.group(0)) >= 6 else "…", t)
        t = t.replace("!", "！").replace("?", "？").replace("~", "〜")
        t = re.sub(r"(?<![A-Za-zＡ-Ｚａ-ｚ])(?:TV|ＴＶ)(?![A-Za-zＡ-Ｚａ-ｚ])", "テレビ", t)   # the Latin letters stay in Korean and English only
        t = re.sub(r"(?<=[%s]),\s*" % _CJK, "、", t)
        t = re.sub(r"(?<=[%s])\.(?=\s|$)" % _CJK, "。", t)
        t = re.sub(r"(?<=[%s！？。、…])[^\S\n]+(?=[%s])" % (_CJK, _CJK), "", t)   # (a line break here is a person's or a list's: translate.one_line)
        t = re.sub(r"--+|—{2,}", "――", t)
    else:                                       # ko / en / es / pt / de / ru: words between spaces
        t = t.translate(_FULL_ASCII)
        t = t.replace("。", ". ").replace("、", ", ").replace("〜", "~").replace("～", "~")
        if dst in _NEW_WORD_LANGS:   # the six old directions keep the base output exactly (see the report's §2)
            # Привет!Как -> Привет! Как, ¿Qué?¡No! -> ¿Qué? ¡No!: a space goes in before a following word and before an
            # OPENING quote — es ¡ ¿ (an inverted mark always opens), de „, pt “, ru the „ of its „ “ pair and the straight
            # " that _ru_quotes turns into «, but a straight " only when a letter or ¿ ¡ follows it (that is an opening
            # quote; after the words it closes them). A CLOSING quote keeps its place: „Was?“, «Что?», "Что?" and ¿Qué?
            if dst == "ru":      # „ opens and “ closes (its inner pair), so only „ counts; « is already an opening quote,
                # and the straight " opens only with a word after it
                opening = r"[¿¡„«]|\"(?=[^\W\d_]|[¿¡])"
            elif dst == "de":
                opening = r"[¿¡„]"
            elif dst == "fr":    # « opens with its own space already; „ opens the nested pair
                opening = r"[¿¡«„]"
            elif dst == "pl":    # „ opens, » opens the nested pair
                opening = r"[¿¡„»]"
            else:                # es / pt: “ opens its own pair, and their straight " needs a word after it
                opening = r"[¿¡„“]|\"(?=[^\W\d_]|[¿¡])"
            if dst == "fr":
                # French writes a space BEFORE ! ? already, so the mark may sit after a space; only a digit directly
                # before it (2!) is not a sentence end. The space goes before a following word or opening quote.
                t = re.sub(r"(?<![0-9])([!?])(?=[^\W\d_]|%s)" % opening, r"\1 ", t)
            else:
                t = re.sub(r"(?<=[^\s0-9])([!?])(?=[^\W\d_]|%s)" % opening, r"\1 ", t)
        t = re.sub(r"[「『]\s*", "\"", t)
        t = re.sub(r"\s*[」』]", "\"", t)
        if _ONLY_MARKS.match(t):   # a silent bubble: its dots stay as many as they were (up to six)
            n = sum(3 if c in "…‥" else 1 for c in t if c in ".…‥・")
            if n and not re.search(r"[!?~\-—―ー]", t):
                return "." * max(3, min(6, n))
        t = _DOTS.sub("...", t)
        t = re.sub(r"(?<=[가-힣A-Za-z])ー+", "~", t)          # a long-vowel mark carried over from Japanese
        t = re.sub(r"[―ー]{2,}|—{2,}|--+", "—", t).replace("―", "—")
        if dst == "fr":
            # French keeps a space before ! ? : ; (and none before , .): the generic strip below would take it away
            t = re.sub(r"\s+([,.])", r"\1", t)
        else:
            t = re.sub(r"\s+([,.!?])", r"\1", t)
        if dst == "en":   # the base's own class: a space before an ASCII word only ("Wait...Émile" is the base's shape)
            t = re.sub(r"\.\.\.(?=[가-힣A-Za-z0-9])", "... ", t)
        elif dst != "ko":  # a Latin or Cyrillic target: any word of its own script, accents and Cyrillic included
            t = re.sub(r"\.\.\.(?=[^\W_])", "... ", t)   # a pause before a word keeps a space
        if T.honorifics and honorifics == "drop":
            t = (_HON_EN_BASE if dst == "en" else _HON_EN).sub(r"\1", t)
            if dst == "ru":
                t = _HON_RU.sub(r"\1", t)
        if dst != "ko":   # a wave without spaces between two amounts or two names is a range: Mon~Fri, 10 AM~5 PM (5~7 stays)
            t = re.sub(r"(?<![^\W_])([^\W_]+\.?)~(?=([^\W_]))", lambda m: m.group(1) + ("–" if (not m.group(1).isdigit() if m.group(2).isdigit() else
                       m.group(1)[0].isupper() and m.group(2).isupper()) else "~"), t)
        if dst != "ko" and t.upper() != t:   # a drawn-out ~ that ended a sentence leaves its pause, or the two would run together (So warm~ Is it new?);
            # all in capitals nothing tells a new sentence
            t = re.sub(r"(?<=[^\W\d_])~+[^\S\n]*(?=[\"“„«'‘(¿¡ ]*([^\W\d_]))", lambda m: "... " if m.group(1).isupper() else m.group(0), t)
        if dst == "en":   # the base's own class: after an ASCII letter or mark ("café~" keeps its mark in the base)
            t = re.sub(r"(?<=[A-Za-z!?.])~+", "", t)
        elif dst != "ko":  # a Latin or Cyrillic target: accented and Cyrillic letters carry the mark too
            t = re.sub(r"(?<=[A-Za-zÀ-ÿА-яЁё!?.])~+", "", t)
        if dst == "ru" or dst == "uk":
            t = _ru_quotes(t, open_q="«", close_q="»")     # « … », the Russian and Ukrainian pair
        elif dst == "fr":
            t = _fr_quotes(t)                              # « mot », a space inside each bracket
        elif dst == "pl":
            t = _pl_quotes(t)                              # „ mot ”, low-9 opening, high-9 closing
    if dst == "vi":
        # Vietnamese is stored and lettered in NFC: a model may answer in NFD (a base letter plus separate tone marks),
        # and each combining mark is a codepoint the font's cmap does not hold, so the line would read as missing its
        # letters. Composing first also makes the marks the same bytes from page to page.
        t = unicodedata.normalize("NFC", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def _ru_quotes(t, open_q="«", close_q="»"):
    """Straight double quotes -> the language's own pair, one pair at a time (an opening quote, then its closing one).
    A quotation inside a quotation the model writes with its own inner marks („ “), which are left as they are: a flat
    run of straight quotes cannot tell a nested opening from a closing one, so guessing would break the common case."""
    out, opened = [], 0
    for c in t:
        if c == '"':
            out.append(open_q if opened % 2 == 0 else close_q)
            opened += 1
        else:
            out.append(c)
    return "".join(out)


def _fr_quotes(t):
    """Straight double quotes -> « mot » with the French spaces inside the brackets (the model writes «mot» or "mot")."""
    t = re.sub(r"«\s*", "« ", t)
    t = re.sub(r"\s*»", " »", t)
    out, depth = [], 0
    for c in t:
        if c == '"':
            out.append("« " if depth % 2 == 0 else " »")
            depth += 1
        else:
            out.append(c)
    return "".join(out)


def _pl_quotes(t):
    """Straight double quotes -> „ mot ” (the Polish pair: low-9 opening, high-9 closing)."""
    out, depth = [], 0
    for c in t:
        if c == '"':
            out.append("„" if depth % 2 == 0 else "”")
            depth += 1
        else:
            out.append(c)
    return "".join(out)


def _cjk_polish(t, dst):
    """Chinese marks: full-width ！ ？ ， 。 ： ； and …… (two characters, the Chinese ellipsis: a short pause is not a short
    dot but a shorter pause in the same two cells), no spaces between Chinese characters, the script's own quotes (zh-hans
    “ ” ‘ ’, zh-hant 「 」 『 』). Numbers keep their half-width comma (1,000) and decimal point."""
    t = _DOTS.sub("……", t)   # Chinese writes every ellipsis as two characters (GB/T 15834; Taiwan's handbook alike)
    t = t.replace("!", "！").replace("?", "？")
    t = re.sub(r"(?<![0-9]),(?![0-9])", "，", t)
    t = re.sub(r"(?<=[%s]):" % _CJK, "：", t)
    t = re.sub(r"(?<=[%s]);" % _CJK, "；", t)
    t = re.sub(r"(?<=[%s])\.(?=\s|$)" % _CJK, "。", t)
    # a space between two Chinese characters, or before / after a full-width mark, is not Chinese typesetting
    t = re.sub(r"(?<=[%s，。！？、：；…])[^\S\n]+(?=[%s“”「」『』‘’])" % (_CJK, _CJK), "", t)   # (a line break stays, as in Japanese)
    t = re.sub(r"[^\S\n]+([，。！？、：；…])", r"\1", t)
    t = re.sub(r"([（《「『“‘])\s+", r"\1", t)
    t = re.sub(r"--+|—{2,}", "——", t)
    if dst == "zh-hant":
        # Taiwan comics: 「 」 for a quote, 『 』 inside one (the pair's own rule); the mainland curly quotes come over
        t = re.sub(r"“([^“”]*)”", r"「\1」", t)
        t = re.sub(r"‘([^‘’]*)’", r"『\1』", t)
        t = _quote_pairs(t, "「", "」")
    else:
        # mainland: “ ” (and ‘ ’ inside one); a corner bracket pair comes over from a Japanese / Chinese source
        t = re.sub(r"「([^「」]*)」", r"“\1”", t)
        t = re.sub(r"『([^『』]*)』", r"‘\1’", t)
        t = _quote_pairs(t, "“", "”")
    return t


def _quote_pairs(t, opening, closing):
    """Every straight double quote in turn -> the target's opening / closing quote marks (unbalanced: the rest stays)."""
    out, n = [], 0
    for c in t:
        if c == '"':
            out.append(opening if n % 2 == 0 else closing)
            n += 1
        else:
            out.append(c)
    return "".join(out)



# a suffix or title of address a source line may carry (a "keep" project must not be shown an example that drops one)
_HONORIFIC_IN_SRC = re.compile(r"さん|くん|ちゃん|さま|先輩|先生|씨|님|선배|형|오빠|누나|언니|\bMr\.|\bMrs\.|\bMs\.")


# The address rule as a KEEP project must read it (L3): the same line with its suffix clause turned round. Everything
# else in it — 先生, a job title, a sibling word — is unchanged. A pair not listed here has no such clause.
_KEEP_RULES = {
    ("ja", "es"): (
        ("Address: さん / くん / ちゃん -> the name alone, ",
         "Address: さん / くん / ちゃん -> -san / -kun / -chan after the name, "),
        ("先輩 -> the name alone or señor", "先輩 -> -senpai after the name or señor"),
    ),
    ("ja", "pt"): (
        ("Address: さん / くん / ちゃん -> the name alone, ",
         "Address: さん / くん / ちゃん -> -san / -kun / -chan after the name, "),
        ("先輩 -> the name alone or senhor", "先輩 -> -senpai after the name or senhor"),
    ),
    ("ja", "de"): (
        ("Address: さん / くん / ちゃん -> the name alone, ",
         "Address: さん / くん / ちゃん -> -san / -kun / -chan after the name, "),
        ("先輩 -> the name alone", "先輩 -> -senpai after the name"),
    ),
    ("ja", "ru"): (
        ("Address: さん / くん / ちゃん -> the name alone, ",
         "Address: さん / くん / ちゃん -> -сан / -кун / -тян after the name, "),
        ("先輩 -> the name alone", "先輩 -> -сэмпай after the name"),
    ),
    # N8: one spelling with the honorifics line of the same prompt ("sunbae" for es / pt / de, "сонбэ" in Cyrillic for ru)
    ("ko", "es"): (("선배 -> the name alone", "선배 -> -sunbae after the name"),
                   ("to anyone else the name alone", "to anyone else -> oppa / hyung / noona / unnie")),
    ("ko", "pt"): (("선배 -> the name alone", "선배 -> -sunbae after the name"),
                   ("to anyone else the name alone", "to anyone else -> oppa / hyung / noona / unnie")),
    ("ko", "de"): (("선배 -> the name alone", "선배 -> -sunbae after the name"),
                   ("to anyone else the name alone", "to anyone else -> oppa / hyung / noona / unnie")),
    ("ko", "ru"): (("선배 -> the name alone", "선배 -> -сонбэ after the name"),
                   ("to anyone else the name alone", "to anyone else -> оппа / хён / нуна / онни")),
}


def _keep_rule(src, dst, rule):
    """A rule line as a "keep" project reads it: its suffix clauses turned round (L3, L4, N8), the rest untouched."""
    for drop, keep in _KEEP_RULES.get((src, dst), ()):
        if drop in rule:
            rule = rule.replace(drop, keep)
    return rule


def prompt_part(src, dst, honorifics="drop", start="after"):
    """The lines a direction adds to the system prompt: the common rules, the pair's rules, its length limit and its
    examples (in the request's JSON form, so the model sees the answer shape once more). A direction with no hand-tuned
    preset (138 of the 210: every direction into or out of fr / id / it / pl / uk / vi) gets the common rules alone: they are language-agnostic and true for every
    direction, and they are better than nothing. Its own target rules and its source's hint are always sent by
    translate.system_prompt, which is the bulk of the instruction; only the pair-specific rules, the measured length limit
    and the examples are missing (plan §"The plan does not touch PAIRS"). start: where an example's reply copies the piece's
    first letters (translate.START)."""
    import json
    if src not in langs.SRC_LANGS or dst not in langs.LANGS or src == dst:
        return ""                    # not a direction the app offers: add nothing
    p = pair(src, dst)
    if p is None:
        return "".join("- " + r + "\n" for r in COMMON)   # an offered direction with no hand-tuned preset
    rules = p.rules
    if honorifics == "keep" and langs.target(dst).honorifics:
        rules = tuple(_keep_rule(src, dst, r) for r in rules)   # the suffixes stay, the rest of the rule too (L3)
    out = ["- " + r for r in COMMON + rules]
    if p.longer > 1.05:
        out.append(f"- Length: a line may run to about {p.longer:g} times the characters of the original, not more: the "
                   "words must fit the same bubble.")
    else:
        out.append("- Length: no more characters than the original: the words must fit the same bubble.")
    keep = honorifics == "keep" and langs.target(dst).honorifics
    ex = [e for e in p.examples if not (keep and _HONORIFIC_IN_SRC.search(e[1]))]
    out.append("Examples of the style wanted (from other comics; never reuse their names or words):")
    for i, (kind, a, b) in enumerate(ex, 1):
        copy = {} if start == "none" else {"start": start_of(a, src)}
        line = {"id": i, **copy, "text": b} if start == "before" else {"id": i, "text": b, **copy}
        out.append(json.dumps({"id": i, "kind": kind, "text": a}, ensure_ascii=False) + " -> "
                   + json.dumps(line, ensure_ascii=False))
    return "\n".join(out) + "\n"


def start_of(text, src):
    """The first letters of a piece as the reply's "start" shows them: four characters of a source written without
    spaces (Japanese), the first word of a spaced source (Korean, English; two when the first has one or two letters)."""
    t = (text or "").strip()
    if not langs.target(src).spaces and src in langs.TARGETS:
        return t[:4]
    words = t.split()
    if len(words) > 1 and len(words[0]) <= 2:
        return " ".join(words[:2])
    return words[0] if words else ""

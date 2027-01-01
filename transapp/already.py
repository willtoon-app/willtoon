# SPDX-License-Identifier: AGPL-3.0-only
"""Words drawn on the page that are in the target language already: an English slogan on a shirt in a Japanese comic that is translated
into English. They need no translation, so such a piece starts as drawn (art_text.same), like a page number or an address: translated
all the same, it came back in other words and in another font. (pure: no model, no file)

Rather not than wrong: a piece this module is not sure of is translated as ever. Sure is
  - Korean: nothing but Hangul; Japanese: nothing but kana, or kanji held together by hiragana; Russian and Ukrainian: Cyrillic
    with letters only that language has; each only in a project whose own pages are written in other letters;
  - a whole sentence in Latin letters on a page written in other letters (page_lang.latin: six words or more; one with the marks of
    Vietnamese is only Vietnamese);
  - English words, all of them known here (ENGLISH, TOO). On a page that is itself in Latin letters only off the balloons, and by the
    words no other language has with another meaning (ENGLISH).
Never sure: a name or a word not known here, a line in two scripts, Chinese characters alone (Chinese and Japanese share them), a piece a
person added."""
import re

from . import langs, page_lang

LATIN = frozenset(k for k, p in langs.TARGETS.items() if p.script == "latin")
CYRILLIC = ("ru", "uk")
LEAST = 4          # so many letters must be sure ("THE", "OK", "NO" alone say nothing)
PARTS = 6          # words the reader ran together ("STOPTHEBUS"): at most so many
LONGEST = 40       # … in a run of at most so many letters
WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")
WIDE = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)} | {ord(c): "'" for c in "’‘ʼ´`"}

# English words of signs, clothes, covers and screens. ENGLISH: no other language here writes the word and means something else by it
ENGLISH = frozenset("""
    above action address adventure afternoon again against age ahead airplane airport alarm alive allowed almost alone already always
    amazing ambulance american angels anger angry animal animals answer any anybody anyone anything anywhere apple apples area aren't
    army artwork ask asked attack aunt author authorized autumn avenue away awesome babies baby bacon bag bags bakery banana bananas
    bank baseball basketball bathroom battery battle battles beach bear bears beautiful beauty because bed bedroom beef been before begin
    beginning behind being believe below beside better between beware bicycle big bike bird birds birthday biscuits black blood bloody blue
    boat bomb bonus book books bookstore born boss both bottle box boxes boyfriend boys bread breakfast bridge bright british broken
    brother brothers brown building bullet bullets bunny burger burn burning bus business butcher butter butterfly bye cabbage cafe cake
    cakes call calling calls can't cancel candy cannot card cards careful carrot carrots castle cats center champion championship changed
    chapter cheap cheese cherry chicken child children chinese chocolate choice choices christmas cinema city classroom clean clear clever
    clinic closed closing clothes clothing cloud clouds club coach coat coffee cold collection comedy comic comics coming company computer
    concert conditioner congratulations connected connection contents continued cookie cookies cooking cool copyright corner could couldn't
    country crazy cream criminal cry crying cup customer customers dad daddy dance dancer dancing danger dangerous dark daughter
    days dead death december decision decisions delete deleted delivery demon demons dentist dessert detective devil did didn't died
    difficult dinner dinosaur dirty disconnected doctor doesn't dog dogs doll dollar dollars dolls don't done door doors download downstairs
    dragon dragons drama drawn dream dreaming dreams drink drinking drinks drive driver driving drum drums dry dungeon dungeons dying each
    earth east easter easy eat eating edition egg eggs eight elephant elevator email emergency employees ending enemies enemy energy english
    enough episode error evening ever every everybody everyone everything everywhere exam exams exit express extinguisher extra fake falling
    families family fantasy farm fashion father fear february feel feeling feelings few fiction fight fighter fighters fighting film find
    fire fish fitness five flight floor florist flower flowers fly flying folder follow following food foods fool football forbidden forest
    forever forget forgive forgot forgotten fork found fox free freedom french fresh friday friend friends friendship from fruit fruits
    funny galaxy games gaming garage garden garlic gentlemen german get ghost ghosts girl girlfriend girls give given glass glasses glory
    gloves going gold golden gone good goodbye got grandma grandpa grape grapes grass green grocery grow growing guard guards guide guitar
    gun guns gym had halloween hamburger handsome happy hatred hats he's hear heart hearts heaven heavy hello help helping hero heroes
    heroine herself hey high highway himself his history holiday homes homework honey honor hope horror horse horses hospital hotel hour
    hours house how hug hundred hungry husband i'd i'll i'm i've idiot illustration illustrations important inside internet into island
    isn't it's italian its itself jacket january japanese jazz jobs judge juice july jump june justice keep key keys kid kids king kingdom
    kiss kisses kitchen kitty knew knife knight knights know known knows korean ladies lake later laugh laughing laundry lawyer learn
    leave leaving left legends lemon let's letter level library life light lightning like liked likes limit limited little live lives
    loading lock login logout lonely look looking lotion love loved lovely lovers loves low luck lucky lunch magazine magic magical
    magnificent make makes making manager many march market match math maybe meeting melon member members menu merry message messages milk
    million minute minutes missing mistake mistakes mom moment mommy monday money monkey monster monsters month months moon morning mother
    motorcycle mountain mountains mouse movie movies much murder mushroom mushrooms music myself mystery names navy near necklace need needs
    network never new news newspaper next night nobody noodles north nothing novels november now nowhere number ocean
    october offer officer official offline often okay old one onion onions online only onto open opened opening orange oranges orders
    original other our ourselves outside over own paid pants paper park parking passport password past pay peace peach pencil people pepper
    perfect perfume perhaps person pharmacy phone photo photos picture pictures pineapple pink pizza planet plans platform play
    player players please police poor popcorn pork potato potatoes power powerful president press pretty preview previous previously pride
    prince princess printed prison prisoner problem problems production project prologue property proud public published publisher
    publishing pumpkin puppy purple push queen question questions rabbit rabbits radio rainbow raised read reading remember rescue
    reserved restaurant restricted restroom return returned revenge reward rice rich right rights rising room rooms rules running
    said salad salt sandwich saturday sausage save saved saw say says school score sea search season second secret secretary
    secrets seek sell send september series service settings seven sexy shame shampoo she she's shield shine shining ship shirt shirts shoes
    shop shopping should shouldn't shrimp shut sick silver singing sister sisters sit skirt sky sleep sleepy slow small smart smartphone
    smile smoke snack snacks snow soap soccer socks soldier soldiers somebody someone something sometimes somewhere songs soon sorrow sorry
    soup south space spanish speak speaking speed spirit spoon staff stairs starring start stay steak stop stories storm story
    straight strawberries strawberry street strength strong student students study studying style subway summer sunday super
    supermarket supper surprise sweet swimming sword swords system table take taken talking tall taxi teacher team tears telephone
    television tennis thank thanks that's theater their themselves there there's they they're think thinking third thirsty this those
    thought thousand three thunder thursday ticket tickets tiger tired today together toilet toilets told tomato tomatoes tomorrow tonight
    took toothpaste touch tournament tower town toy toys train training trains translated travel tree trees truck true truth try trying
    tuesday twice two ugly uncle under understand universe university upload upstairs username valentine vampire vegetables very
    victory village vodka volleyball wait wake walk walking want wanted wants warm warning warrior warriors wash wasn't watch watching water
    watermelon way we'll we're we've weak weapon weapons website wedding wednesday week weeks welcome went were west wet what what's
    whatever when whenever where wherever which whiskey who's whoever why wife win wind window wine winner winners winter wish wishes witch
    witches with wizard wolf wolves woman women won't wonderful work worker workers working works world worse worst would wouldn't wow write
    writer writing written wrong yeah year yellow yep yes yesterday yet you you'll you're you've young your yours yourself zero zombie
""".split())
# … and those another language has too, with another meaning ("PAIN" is bread in French, "GIFT" is poison in German, "PIANO" a floor in
# Italian, "ANGEL" a fishing rod in German)
TOO = frozenset("""
    a about after air all am an and april are art as at august back bad ball band barber be beer best boy brave but by came camera can car
    cars cash cat caution centre chair change changes close college come continue cook cover cute day defense die director discount do does
    down dress end enter entrance epilogue escape fall false far fast file files first for force fortune four future game gave genius gift
    gifts go gray great grey hall hard has hat hate have he heard hell her here hi hide home hot i if in information is it job just kill
    killer large last legend letters liar lie lies lion listen long lose loser lost lover made man map me mega men mobile more most my name
    nine no nope not of off oh ok on once or order out page pain part party pen personnel plate post present presents principal private pull
    rain real red ride ring rings rise river road rock roll roof rose roses round rule run sad sale same science see seen sent short sing
    singer six sleeping smoking so sold some son song soul special spring stand star stars state still store stupid such sugar sun switch
    tale tales talk tea tell ten test tests that the them then these time times to too tour trip trouble turn ultra up us volume wall war
    was we white who will windows
    angel artist break courage kitten living notice novel nurse office piano plan
    promise report romance salon sauce station studio than vacation
""".split())
# Words of both lists that prove nothing by themselves: Japanese, Chinese or Korean in Latin letters looks like them, or they are names
UNSURE = frozenset("""
    a age an angel april are as august autumn be big can come cute do done game gun hate he here hide home honor hope i in june king lie
    long made make man me men mom moon more name no on one own park prince queen rich rose run same she shine shut sit so son song soon
    summer sun take tell ten time to wake we win yes you young
""".split())
# English words that Korean and Japanese use with a meaning of their own ("FIGHTING!" cheers somebody on, "SERVICE" is on the house): translated as ever
OWN_SENSE = frozenset(("fighting", "service", "meeting", "pants", "potato", "smart", "clever", "morning call", "paper driver", "open car", "night game", "back number", "baby car", "love call", "hot cake",
                       "happy end", "live house", "game center", "drive in"))
KNOWN = {w.replace("'", ""): w for w in ENGLISH | TOO} | {w: w for w in ENGLISH | TOO}   # ("DONT" on a shirt is "don't"; "were" stays "were")


def words(text, runs=True):
    """The words of a text in English spelling, or None as soon as one of them is not known. runs: take words apart that the reader ran
    together."""
    out = []
    for w in WORD.findall(text):
        got = [w] if w in KNOWN else apart(w) if runs else None
        if not got:
            return None
        out += [KNOWN[x] for x in got]
    return out


def apart(run):
    """Words run together -> the fewest known words of two letters or more that make the whole run, or None."""
    if len(run) > LONGEST:
        return None
    best = [[]] + [None] * len(run)
    for end in range(2, len(run) + 1):
        for a in range(end - 1):
            if best[a] is not None and len(best[a]) < PARTS and run[a:end] in KNOWN and (best[end] is None or len(best[a]) + 1 < len(best[end])):
                best[end] = best[a] + [run[a:end]]
    return best[-1]


def english(text, same_letters):
    """Only English words, and at least half of their letters in words that prove it. same_letters: the page's own language is written in
    Latin letters too."""
    ws = words(text, runs=not same_letters)
    if not ws:
        return False
    if not same_letters and " ".join(dict.fromkeys(ws)) in OWN_SENSE:
        return False
    sure = sum(len(w) for w in ws if (w in ENGLISH if same_letters else w not in UNSURE) and len(w) > 2)
    return sure >= LEAST and 2 * sure >= sum(len(w) for w in ws)


def there(u, opts):
    """True: this piece is in the language its project is translated into, for sure."""
    opts = opts if isinstance(opts, dict) else {}
    src, dst = opts.get("src"), opts.get("dst")
    if not isinstance(u, dict) or u.get("hand") or not isinstance(u.get("src"), str) or src == dst \
            or not isinstance(src, str) or not isinstance(dst, str) or src not in langs.SOURCES or dst not in langs.TARGETS:
        return False
    text = u["src"].translate(WIDE).casefold()
    n = page_lang.letters(text)
    if sum(n.values()) != sum(c.isalpha() and c not in "ー々" for c in text):   # (a letter of a script nobody here knows)
        return False
    seen = page_lang.letters((u["src_finder"] if isinstance(u.get("src_finder"), str) else "").translate(WIDE).casefold())
    if sum(seen.values()) > max(1, 2 * sum(seen.get(k, 0) for k in n)):   # (the first reader saw other letters there: the copy may be a translation)
        return False
    if dst == "ko":
        return set(n) == {"hang"} and sum(0xac00 <= ord(c) <= 0xd7a3 for c in text) >= 2   # (ㅋㅋ alone is a sound)
    if dst == "ja":
        hira = sum(0x3041 <= ord(c) <= 0x3096 for c in text)
        return set(n) == {"kana"} and n["kana"] >= 3 or set(n) == {"kana", "han"} and hira >= 2 and n["kana"] >= n["han"]
    if dst in CYRILLIC:
        return src not in CYRILLIC and set(n) == {"cyr"} and n["cyr"] >= LEAST and page_lang.language("cyr", [text]) == dst
    if dst not in LATIN or set(n) != {"lat"}:
        return False
    if src not in LATIN and page_lang.latin([text]) == dst and (dst == "vi" or not set(text) & set(page_lang.MARKS["vi"])):
        return True
    return dst == "en" and (src not in LATIN or u.get("bubble") is None) and english(text, src in LATIN)

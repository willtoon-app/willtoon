# SPDX-License-Identifier: AGPL-3.0-only
"""The comic check (transapp/looks.py) and options.skip_plain in the run.

Made-up pages drawn here with PIL: comic-like pages (panels, drawn areas, tones, balloons with letters), text pages (lines
of type in the three scripts), blank pages, a cover, a dark page, a manga page with much text in its balloons, a webtoon
strip piece. The sample's choice and the verdict; the measures behind them; skip_plain off = nothing skipped; on = the
right pages skipped and the run goes on; a page that cannot be read is never skipped; a project of text pages is recorded
as a document and still runs.

Usage: <python> tests/test_looks.py
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, finish_scratch, make_cfg, page_png, tmp_root, wait_for, zip_of  # noqa: E402
from transapp import looks, store  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("looks_")
FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")


def font(size, name="NanumGothic-Regular.ttf"):
    from PIL import ImageFont
    for f in (name, "ComicNeue-Regular.ttf"):   # the CJK face for the Korean lines, a Latin face for English
        p = os.path.join(FONTS, f)
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def write(name, im):
    p = os.path.join(root, name)
    im.save(p, "PNG")
    return p


# ---------------------------------------------------------------- the made-up pages
def blank_page(w=1000, h=1400):
    from PIL import Image
    return Image.new("RGB", (w, h), "white")


def text_page(lines=30, script="ko", size=22, w=1000, h=1400, margin=70, gap=None):
    """A page of type: `lines` lines of made-up prose in the script's own letters, on white."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    # Korean and Japanese need a face with their own letters: NanumGothic has no kana (a page drawn with it would be
    # empty and read blank), DelaGothicOne has both
    face = {"ko": "NanumGothic-Regular.ttf", "ja": "DelaGothicOne-Regular.ttf", "en": "ComicNeue-Regular.ttf"}[script]
    f = font(size, face)
    said = {"ko": "이것은 만들어진 글 문서의 한 줄입니다. 글자가 규칙적으로 놓여 있습니다.",
            "ja": "これは作り話の文章です。文字が規則的に並んでいます。",
            "en": "This is one made-up line of a plain text document, set in regular rows of letters."}[script]
    step = gap or int(size * 1.9)
    y = margin
    while y < h - margin and (h - margin - y) > size:
        d.text((margin, y), said, font=f, fill=(18, 18, 18))
        y += step
    return im


def vertical_text_page(w=1000, h=1400, size=22, margin=70):
    """A page of vertical Japanese type: columns from the right, each a line of kana and kanji."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    f = font(size, "DelaGothicOne-Regular.ttf")
    said = "これは作り話の文章です"
    x = w - margin - size
    while x > margin:
        y = margin
        for ch in said:
            if y > h - margin - size:
                break
            d.text((x, y), ch, font=f, fill=(18, 18, 18))
            y += int(size * 1.55)
        x -= int(size * 1.7)
    return im


def comic_page(w=1000, h=1400):
    """A comic-like page: four panels with panels' borders, a drawn figure, a tone, and a balloon with letters."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, w // 2 - 10, h // 2 - 10], outline="black", width=6)
    d.rectangle([w // 2 + 10, 20, w - 20, h // 2 - 10], outline="black", width=6)
    d.rectangle([20, h // 2 + 10, w // 2 - 10, h - 20], outline="black", width=6)
    d.rectangle([w // 2 + 10, h // 2 + 10, w - 20, h - 20], outline="black", width=6)
    # a drawn figure (a head, a body) and a grey tone
    d.ellipse([90, 70, 240, 220], fill=(35, 35, 35))
    d.rectangle([120, 220, 210, 430], fill=(20, 20, 20))
    for i in range(14):
        d.line([(40, h // 2 + 60 + i * 26), (w // 2 - 40, h // 2 + 60 + i * 26)], fill=(140, 140, 140), width=7)
    # a balloon with letters
    d.ellipse([w // 2 + 40, 60, w - 60, 330], fill="white", outline="black", width=6)
    d.text((w // 2 + 70, 130), "만화의 대사입니다", font=font(30), fill=(0, 0, 0))
    return im


def manga_page(w=1000, h=1400):
    """A manga page with much text in its balloons: panels, a balloon in each, six lines in every balloon."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    f = font(24)
    lines = ["정말 그렇게", "생각하세요?", "저는 아니라고", "봐요. 그런데", "우리는 어떻게", "해야 할까요?"]
    boxes = [(20, 20, w // 2 - 10, h // 2 - 10), (w // 2 + 10, 20, w - 20, h // 2 - 10),
             (20, h // 2 + 10, w // 2 - 10, h - 20), (w // 2 + 10, h // 2 + 10, w - 20, h - 20)]
    for b in boxes:
        d.rectangle(b, outline="black", width=5)
        d.ellipse([b[0] + 20, b[1] + 20, b[2] - 20, b[3] - 20], fill="white", outline="black", width=4)
        for k in range(6):
            d.text((b[0] + 55, b[1] + 45 + k * 40), lines[k], font=f, fill=(0, 0, 0))
    return im


def text_with_picture_page(w=1000, h=1400):
    """A page of type with a drawn picture over a third of it: a document's page with an illustration, or a comic's page
    with a caption. It must read comic: the page has a drawn area, whatever its rows of type."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    f = font(22, "NanumGothic-Regular.ttf")
    y = 70
    while y < int(h * 0.58):
        d.text((70, y), "이것은 만들어진 글 문서의 한 줄입니다. 글자가 규칙적으로 놓여 있습니다.", font=f, fill=(18, 18, 18))
        y += 42
    d.rectangle([70, int(h * 0.63), w - 70, h - 70], fill=(60, 60, 70))
    d.ellipse([w // 3, int(h * 0.68), 2 * w // 3, h - 120], fill=(200, 120, 90))
    return im


def text_with_bar_page(w=1000, h=1400):
    """A page of type with one wide, short solid bar on it (a plate, a colour band): its rows are still set in even bands at
    an even pitch, its ink is a page's, and it is mostly ground — it passes every text rule BUT the drawn-area one, which
    the bar fails. A page with a solid block like that is no page of type: it must read comic."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    f = font(22, "NanumGothic-Regular.ttf")
    y = 60
    while y < h - 70:
        d.text((60, y), "이것은 만들어진 글 문서의 한 줄입니다. 글자가 규칙적으로 놓여 있습니다.", font=f, fill=(18, 18, 18))
        y += 42
    d.rectangle([80, h - 130, w - 80, h - 40], fill=(70, 70, 90))   # ~6 % of the page, one wide bar
    return im


def flat_slice_page(w=800, h=3000):
    """A webtoon slice as the sites export them: a 3000 px flat white cut with one small balloon on it, nothing else. It is
    99.4 % white, but it is a page of comic, not a blank page: `skip_plain` must not leave it out."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    bw, bh = int(w * 0.30), int(h * 0.06)
    x0, y0 = int(w * 0.20), int(h * 0.42)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=int(w * 0.03), fill="white", outline=(25, 25, 25),
                        width=max(2, w // 200))
    d.text((x0 + bw // 2, y0 + bh // 2), "짧은 대사 하나", font=font(24), fill=(20, 20, 20), anchor="mm")
    return im


def text_with_illustration_page(w=1000, h=1400):
    """A page of type with an illustration strip over about 5 % of it (a light-novel page's band picture): rows of type at
    an even pitch still, and one wide drawn strip. It must read comic: a page with a picture on it is no page of type.
    The strip is wide and shallow on purpose, so the type's bands and pitch still pass and only the drawn-area rule can
    catch it — a narrow tall picture would break the bands first and the test would prove the wrong rule."""
    from PIL import Image, ImageDraw
    im = text_page()
    d = ImageDraw.Draw(im)
    bh, y0 = int(h * 0.055), int(h * 0.08)
    d.rectangle([0, y0, w, y0 + bh], fill=(226, 235, 248))
    d.ellipse([int(w * 0.08), y0 + bh // 7, int(w * 0.08) + bh // 2, y0 + bh // 7 + bh // 2], fill=(252, 252, 252))
    d.ellipse([int(w * 0.66), y0 + bh // 5, int(w * 0.66) + bh * 2 // 5, y0 + bh // 5 + bh * 2 // 5],
              fill=(252, 252, 252))
    d.polygon([(0, y0 + bh), (int(w * 0.30), y0 + bh * 2 // 5), (int(w * 0.55), y0 + bh)], fill=(205, 215, 232))
    d.polygon([(int(w * 0.42), y0 + bh), (int(w * 0.70), y0 + bh // 2), (w, y0 + bh)], fill=(197, 208, 226))
    d.line([0, y0 + bh - 1, w, y0 + bh - 1], fill=(120, 126, 148), width=2)
    for cx in (int(w * 0.16), int(w * 0.36), int(w * 0.58), int(w * 0.8)):
        d.line([cx, y0 + bh // 4, cx, y0 + bh * 3 // 4], fill=(150, 158, 180), width=1)
    return im


def page_number_page(w=1000, h=1400):
    """A page with nothing on it but a page number (a project's padding): one colour by share, but it holds a mark."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.text((w // 2, int(h * 0.94)), "42", font=font(34), fill=(60, 60, 66), anchor="mm")
    return im


def off_ground_slice(ground, mark, w=800, h=3000, text="word", size=30):
    """A webtoon slice with ONE short word on it: the shape where the one-colour floor passes (1 - top is under BLANK_ONE, as
    for a lone page number) and only the ink floor can keep the page. `ground` and `mark` are RGB: the mark is light on a
    dark slice, pale on white, or dark on white."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), ground)
    ImageDraw.Draw(im).text((80, h // 2), text, font=font(size), fill=mark)
    return im


def cover_page(w=1000, h=1400):
    """A cover: a big drawn picture over most of it and a title."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, int(h * 0.78)], fill=(50, 70, 120))
    d.ellipse([w // 4, 80, w * 3 // 4, int(h * 0.45)], fill=(220, 200, 170))
    d.text((70, int(h * 0.82)), "표지", font=font(64), fill=(0, 0, 0))
    return im


def dark_page(w=1000, h=1400):
    """A dark page: a night scene, mostly dark, with lit windows and one bright word."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (14, 14, 20))
    d = ImageDraw.Draw(im)
    d.rectangle([80, 600, 470, 1350], fill=(40, 42, 60), outline=(90, 90, 110), width=4)
    for i in range(5):
        for j in range(6):
            if (i + j) % 3:
                d.rectangle([100 + j * 60, 630 + i * 140, 140 + j * 60, 700 + i * 140], fill=(200, 200, 140))
    d.ellipse([650, 80, 900, 330], fill=(220, 220, 200))
    d.text((100, 200), "밤", font=font(120), fill=(240, 240, 240))
    return im


def webtoon_piece(w=700, h=2200):
    """A webtoon strip piece: long, mostly white, one panel at the top and a few lines of short speech."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([30, 50, w - 30, 620], outline="black", width=5)
    d.ellipse([260, 180, 450, 430], fill=(95, 95, 95))
    for k in range(3):
        d.text((70, 760 + k * 46), "짧은 대사 하나", font=font(26), fill=(0, 0, 0))
    return im


# ---------------------------------------------------------------- the measures and the kinds
kinds = {}


def judged(name, im, want, why):
    p = write(name + ".png", im)
    kind, m = looks.page_kind(p)
    kinds[name] = kind
    check(kind == want, f"{why} ({name}: {kind}, bands={m.get('bands')} even={m.get('pitch')} "
                        f"drawn={m.get('drawn')} region={m.get('region')})")
    return kind, m


_, m_text = judged("text_ko", text_page(), "text", "a page of Korean type reads text")
judged("text_en", text_page(script="en"), "text", "a page of English type reads text")
judged("text_ja", vertical_text_page(), "text", "a page of vertical Japanese type reads text")
judged("blank", blank_page(), "blank", "a white page reads blank")
judged("comic", comic_page(), "comic", "panels, a drawn figure, a tone and a balloon read comic")
judged("manga", manga_page(), "comic", "a manga page thick with text in its balloons still reads comic")
judged("webtoon", webtoon_piece(), "comic", "a mostly white webtoon piece with one panel does not read text")
judged("cover", cover_page(), "comic", "a cover with a big picture reads comic (it is art, not a plain page)")
judged("dark", dark_page(), "comic", "a dark drawn page reads comic, not blank")
judged("text_illus", text_with_picture_page(), "comic",
       "a page of type with a drawn picture over a third of it reads comic (its drawn area, not its rows of type)")
_b, _mb = judged("text_bar", text_with_bar_page(), "comic",
                 "a page of type with one wide solid bar on it reads comic, not a page of type")
check(_mb["bands"] >= looks.TEXT_BANDS and _mb["pitch"] >= looks.TEXT_EVEN
      and _mb["share_paper"] >= 1 - looks.TEXT_INK and _mb["drawn"] >= looks.TEXT_DRAWN,
      f"… it passes every text rule but the drawn-area one, which only it can catch "
      f"(bands={_mb['bands']} even={_mb['pitch']} paper={_mb['share_paper']:.2f} drawn={_mb['drawn']})")
check(m_text["bands"] >= looks.TEXT_BANDS and m_text["pitch"] >= looks.TEXT_EVEN,
      f"a page of type is set in bands at an even pitch ({m_text['bands']} bands, {m_text['pitch']} even)")
_, m_comic = judged("comic2", comic_page(), "comic", "the comic page again")
check(m_comic["bands"] < looks.TEXT_BANDS, f"a comic's bands are a handful, not a page of type's ({m_comic['bands']})")

# the worst error the check can make is a comic page read blank or text: with skip_plain on, that page would be left
# untranslated. Two real shapes of it, each with the one measure that gives it away:
# -- a webtoon slice, 99.4 % flat white, one small balloon: not blank (a paragraph of type is not this white either)
_, m_slice = judged("flat_slice", flat_slice_page(), "comic",
                    "a 3000 px flat white webtoon slice with one small balloon reads comic, not blank")
check(m_slice["top"] >= looks.BLANK_SHARE and m_slice["spread"] <= looks.BLANK_SPREAD
      and 1 - m_slice["top"] >= looks.BLANK_ONE,
      f"… it passes the old blank rules and fails only the one-colour floor, which only it can catch "
      f"(top={m_slice['top']:.4f} spread={m_slice['spread']} 1-top={1 - m_slice['top']:.4f})")
# -- a page of type with an illustration strip over 5 %: no page of type has a drawn strip
_, m_illus = judged("text_strip", text_with_illustration_page(), "comic",
                    "a page of type with an illustration strip over about 5 % of it reads comic, not text")
check(m_illus["bands"] >= looks.TEXT_BANDS and m_illus["pitch"] >= looks.TEXT_EVEN
      and m_illus["share_paper"] >= 1 - looks.TEXT_INK and m_illus["share_ink"] >= looks.TEXT_INK_MIN
      and m_illus["drawn"] >= looks.TEXT_DRAWN,
      f"… it passes every text rule but the drawn-area one, which only it can catch "
      f"(bands={m_illus['bands']} even={m_illus['pitch']} paper={m_illus['share_paper']:.2f} "
      f"drawn={m_illus['drawn']})")
# a page with nothing on it but a page number is kept, not left out: a page with a mark on it is never skipped as blank
# (a number translated costs little, a lost word costs a line)
_fn, m_number = judged("page_number", page_number_page(), "comic",
                       "a page with nothing on it but a page number is kept, not left out")
check(1 - m_number["top"] < looks.BLANK_ONE,
      f"… and its number is under the one-colour floor (1-top={1 - m_number['top']:.5f})")

# … and the ink floor counts a mark on EITHER side of the ground, not only a darker one: one short word on a tall slice,
# light on a dark page or pale on white, is as much a page to translate as dark type is. On all four the one-colour floor
# passes (as it does for the lone page number above), so the ink floor is the only thing that keeps them: with a
# darker-only count each had 0 ink pixels and `skip_plain` would leave the word out.
for _name, _ground, _mark, _what in (
        ("light_on_black", (0, 0, 0), (255, 255, 255), "a white caption on a black slice"),
        ("light_on_navy", (0, 0, 64), (255, 255, 255), "a white caption on a navy slice"),
        ("pale_on_white", (255, 255, 255), (200, 200, 200), "grey 200 lettering on white"),
        ("yellow_on_white", (255, 255, 255), (255, 255, 0), "yellow lettering on white")):
    _, _m = judged(_name, off_ground_slice(_ground, _mark), "comic", f"{_what} reads comic, not blank")
    check(_m["ink_px"] >= looks.BLANK_INK,
          f"… and its word is over the ink floor (ink_px={_m['ink_px']}, floor={looks.BLANK_INK})")

# … and the floor holds for a SMALL dark word too, which is the case the downscale used to lose: a 12 px "No" on an
# 800 x 3000 slice is 73 ink pixels at the page's own size and only 14 at WORK (under the floor, so the page read blank and
# its word was left out). The ink is counted where the page keeps it -- at its own size -- so one word of any size counts.
for _txt, _size in (("Say what?", 16), ("No", 12), ("Hi!", 12), ("OK", 10)):
    _, _m = judged("small_word_%d_%s" % (_size, _txt.replace(" ", "_").replace("?", "")),
                   off_ground_slice((255, 255, 255), (20, 20, 20), text=_txt, size=_size), "comic",
                   f"a {_size} px dark {_txt!r} on a tall slice reads comic, not blank")
    check(_m["ink_px"] >= looks.BLANK_INK,
          f"… and its ink is counted at the page's own size, not at the downscaled size "
          f"(ink_px={_m['ink_px']}, floor={looks.BLANK_INK})")

# a page of type on a grey ground is still a page of type; a plain grey page is blank
from PIL import Image as _Image, ImageDraw as _ImageDraw  # noqa: E402
_g = text_page()
_ground = _Image.new("RGB", _g.size, (232, 232, 232))
_ground.paste(_g, mask=_g.convert("L").point(lambda v: 255 - v))
judged("text_grey", _ground, "text", "a page of type on a light grey ground still reads text")


# ---------------------------------------------------------------- the sample
check(looks.sample(0) == [] and looks.sample(1) == [0], "no pages: no sample; one page: that page")
check(looks.sample(3) == [0, 1, 2], "three pages: all three")
s = looks.sample(100)
check(len(s) == looks.SAMPLE and s[0] == 0 and s[-1] == 99 and s == sorted(set(s)),
      f"a long project: at most {looks.SAMPLE} pages, the first and the last, no repeats ({s})")
check(looks.sample(100) == s, "the sample is the same on every run (no randomness)")
mid = looks.sample(40)
check(len(mid) == looks.SAMPLE and mid[0] == 0 and mid[-1] == 39 and max(b - a for a, b in zip(mid, mid[1:])) <= 8,
      f"the sample is spread over the project, not bunched ({mid})")
check(looks.sample(1) == [0] and looks.sample(8) == list(range(8)), "up to the sample size: every page")


# ---------------------------------------------------------------- a project's verdict
def project(*kinds_):
    """A folder of pages of the named kinds -> looks.check() over the whole set (sample_pages=every page)."""
    d = os.path.join(root, "ch_" + "_".join(kinds_))
    os.makedirs(d, exist_ok=True)
    made = {"comic": comic_page, "text": text_page, "blank": blank_page, "manga": manga_page,
            "cover": cover_page, "webtoon": webtoon_piece}
    paths = []
    for i, k in enumerate(kinds_, 1):
        p = os.path.join(d, f"{i:03d}.png")
        if not os.path.exists(p):
            made[k]().save(p, "PNG")
        paths.append(p)
    return looks.check(paths, sample_pages=list(range(len(paths))))


r = project("comic", "comic", "manga", "webtoon")
check(r["verdict"] == "comic", f"a comic project's verdict is comic ({r['verdict']})")
r = project("text", "text", "text", "text")
check(r["verdict"] == "document", f"a project of text pages is a document ({r['verdict']})")
check(r["sampled"] == [1, 2, 3, 4] and r["n"] == 4, "the verdict names the pages it was taken from")
r = project("text", "comic", "comic")
check(r["verdict"] == "comic", f"one text page among comics is no document ({r['verdict']})")
r = project("blank", "blank", "blank")
check(r["verdict"] == "comic", f"blank pages are not text pages: not a document ({r['verdict']})")
r = project("text", "cover")
check(r["verdict"] == "comic", f"a text page and a cover: not most, so no document ({r['verdict']})")

# an unreadable page is unknown, never text (it must not make a comic look like a document)
bad = os.path.join(root, "broken.png")
open(bad, "wb").write(b"not a picture at all")
k, m = looks.page_kind(bad)
check(k == looks.UNKNOWN and "error" in m, f"a page that cannot be read is unknown ({k})")
paths = [os.path.join(root, "text_ko.png"), bad]
r = looks.check(paths, sample_pages=[0, 1])
check(r["pages"]["2"] == "unknown", "an unreadable page is unknown")
# the one page that could be judged is a text page: the verdict follows it (document), and the UNKNOWN page is not counted
# as a comic page against it — with the unknown counted as "not text" the share would be 1/2, still above the half, so the
# real proof is the other way: a comic and an unreadable page must not read document
paths = [os.path.join(root, "comic.png"), bad]
r = looks.check(paths, sample_pages=[0, 1])
check(r["verdict"] == "comic",
      f"an unreadable page beside a comic does not make the project a document ({r['verdict']})")


# ---------------------------------------------------------------- skip_plain: which pages
# A BLANK page is left out whatever the project is. A TEXT page is left out only in a project that is mostly pages of type
# (a document): beside comic pages it is a webtoon's narration slice, and leaving it out would keep the story in the source
# language. `unknown` is never left out (nobody judged it).
plain = {"1": "comic", "2": "text", "3": "blank", "4": "unknown", "5": "comic"}
check(looks.plain_pages(plain) == [3],
      f"beside comic pages only the blank one is left out ({looks.plain_pages(plain)})")
check(looks.plain_pages({"1": "text", "2": "text", "3": "blank", "4": "text"}) == [1, 2, 3, 4],
      "in a project of text pages the text and blank ones are left out")
check(looks.plain_pages({"1": "text", "2": "text", "3": "text"}, strip=True) == [],
      "a strip keeps its narration slices even when every page reads text")
check(looks.plain_pages({"1": "blank", "2": "comic"}) == [1],
      "a blank page is left out beside a comic too (it has nothing to translate)")
check(looks.plain_pages({}) == [] and looks.plain_pages({"1": "unknown"}) == [],
      "a page nobody could judge is never left out")


# ---------------------------------------------------------------- the run
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url, gpu={"busy_url": fake.url + "/queue"})
events = []
notify = lambda e, d: events.append((e, d))   # noqa: E731
gate = Gate(cfg)
llm = Llm(cfg, gate, notify)
jobs = Jobs(cfg, llm, gate, notify)
jobs.poll = 0.1


def _png_of(make):
    """A page builder's picture as PNG bytes."""
    b = io.BytesIO()
    make().save(b, "PNG")
    return b.getvalue()


def pages_of(kinds_, fmt="PNG"):
    """Uploads of the named page kinds, in order."""
    made = {"comic": comic_page, "text": text_page, "blank": blank_page, "manga": manga_page, "cover": cover_page}
    out = []
    for i, k in enumerate(kinds_, 1):
        b = io.BytesIO()
        made[k]().save(b, fmt)
        out.append((f"{i:03d}.png", b.getvalue()))
    return out


def run(jid, states=("done", "failed"), t=90):
    return wait_for(lambda: jobs.read(jid)["state"] in states, t)


# -- skip_plain off (the default): every page is read, nothing is skipped, the project's looks is recorded
off = jobs.create("off", [], pages_of(["comic", "text", "blank"]), {"src": "ko", "dst": "en"})
check(jobs.read(off)["options"]["skip_plain"] is False, "skip_plain is off unless set")
check(run(off), "a project with skip_plain off finishes")
jo = jobs.read(off)
check(jo["state"] == "done", f"skip_plain off: the run goes on ({jo['state']})")
check(jo.get("looks", {}).get("verdict") in ("comic", "document") and jo["looks"]["skip"] is False,
      f"skip_plain off: the sample's verdict is written ({jo.get('looks', {}).get('verdict')})")
check(jo["looks"]["skipped"] == [], "skip_plain off: nothing is skipped")
check(len(jobs.pages(off)) == 3 and all(os.path.isfile(jobs.path(off, "out", p + ".png")) for p in jobs.pages(off)),
      "skip_plain off: every page is read and lettered")
# the page learns the verdict from the project event while the run goes on: the live event carries the verdict, skip and
# the pages left out (the measures stay in job.json)
ev = [d for e, d in events if e == "project" and d.get("id") == off and isinstance(d.get("looks"), dict)]
check(ev and ev[0]["looks"].get("verdict") in ("comic", "document") and "measures" not in ev[0]["looks"]
      and ev[0]["looks"].get("skip") is False,
      f"the project event carries the verdict, not the measures ({ev[0]['looks'] if ev else None})")

# -- skip_plain on, a project of COMIC pages with one text page and one blank among them: the BLANK page is left out, and
# the TEXT page stays IN. That is the narration-slice rule: a page of even lines beside comic pages is a webtoon's
# narration slice, part of the story, so leaving it out would keep it in the source language. A page of type in a project
# that is otherwise comic cannot be told from a strip's slice by its own measures (both are white ground, even bands, no
# drawn area), so the project's company decides.
on_kinds = ["comic", "text", "blank", "comic"]
on = jobs.create("on", [], pages_of(on_kinds), {"src": "ko", "dst": "en", "skip_plain": True})
check(run(on), "a project with skip_plain on finishes")
jon = jobs.read(on)
check(jon["state"] == "done", f"skip_plain on: the run goes on ({jon['state']})")
lk = jon.get("looks") or {}
check(lk.get("skip") is True, "skip_plain on: job.json says it was judged for skipping")
check(lk.get("skipped") == ["003"],
      f"skip_plain on: only the blank page is skipped; the text page beside comic pages stays ({lk.get('skipped')})")
check(lk.get("left_out") == [{"page": "003", "kind": "blank"}],
      f"skip_plain on: the page left out is recorded with its kind ({lk.get('left_out')})")
check(set(lk.get("pages") or {}) >= {"1", "2", "3", "4"}, "skip_plain on: every page is judged, not a sample")
check(lk.get("kept") == 1, f"skip_plain on: the one blank page is kept in the output ({lk.get('kept')})")
check(not os.path.isfile(jobs.path(on, "layout", "003.json")),
      "skip_plain on: the blank page is not read")
check(all(os.path.isfile(jobs.path(on, "layout", p + ".json")) for p in ("001", "002", "004")),
      "skip_plain on: the comic pages AND the text page are read")
check(os.path.isfile(jobs.path(on, "out", "003.png")),
      "skip_plain on: the left-out page is in the output")
import zipfile  # noqa: E402
data, name = jobs.zip_bytes(on)
with zipfile.ZipFile(io.BytesIO(data)) as z:
    pics = [n for n in z.namelist() if n != "ComicInfo.xml"]   # ComicInfo.xml is the comic reader's metadata, not a page
    check(pics == ["001.png", "002.png", "003.png", "004.png"] and "ComicInfo.xml" in z.namelist(),
          f"skip_plain on: the .cbz holds every page, a cover stays a cover ({z.namelist()})")
    check(z.read("003.png") == pages_of(on_kinds)[2][1],
          "skip_plain on: a skipped page goes in exactly as it came (its bytes are its own)")

# -- a page the check cannot read is never skipped. An upload that is no picture is refused at create (create opens every
# page), so a check that meets one is the page changed on disk after the upload: the unit test above (page_kind ->
# "unknown", plain_pages -> not skipped) is that rule's own proof; here the project must still finish with it.

# -- a project that reads like a document is recorded as one and still runs (no refusal, no warning stops it)
doc = jobs.create("doc", [], pages_of(["text", "text", "text", "text"]), {"src": "ko", "dst": "en"})
check(run(doc), "a project of text pages finishes")
jd = jobs.read(doc)
check(jd["state"] == "done", f"a document-like project is not refused ({jd['state']})")
check(jd.get("looks", {}).get("verdict") == "document",
      f"a project of text pages is recorded as a document ({jd.get('looks', {}).get('verdict')})")
check(len(jobs.pages(doc)) == 4 and os.path.isfile(jobs.path(doc, "out", "001.png")),
      "a document-like project is read and lettered like any other (the person decides)")

# -- skip_plain on with every page plain: nothing is read, nothing fails, all of them are in the output
allp = jobs.create("allplain", [], pages_of(["blank", "text", "blank"]), {"src": "ko", "dst": "en", "skip_plain": True})
check(run(allp), "a project whose pages are all plain finishes")
jap = jobs.read(allp)
check(jap["state"] == "done", f"all pages plain, skip_plain on: the run goes on ({jap['state']})")
check(jap.get("looks", {}).get("skipped") == ["001", "002", "003"],
      f"all three pages are skipped ({jap.get('looks', {}).get('skipped')})")
check(all(os.path.isfile(jobs.path(allp, "out", p + ".png")) for p in jobs.pages(allp)),
      "all pages plain: every page is still in the output")
check(not any(os.path.isfile(jobs.path(allp, "layout", p + ".json")) for p in jobs.pages(allp)),
      "all pages plain: nothing was read")

# -- the option is a real boolean only (a client sending "false" must not turn it on)
bad = None
try:
    jobs.resolve_options({"src": "ko", "dst": "en", "skip_plain": "false"})
except ValueError as e:
    bad = str(e)
check(bad and "skip_plain" in bad, f"skip_plain: a string is refused, not read as true ({bad})")
check(jobs.resolve_options({"src": "ko", "dst": "en", "skip_plain": None})["skip_plain"] is False,
      "skip_plain: null (an agent filling every option) is the default")

# -- the check itself failing (a page whose measure raises) does not stop the run
_real = looks.page_kind
looks.page_kind = lambda p: (_ for _ in ()).throw(OSError("the reader is gone"))
try:
    crash = jobs.create("crash", [], pages_of(["comic", "comic"]), {"src": "ko", "dst": "en"})
    check(run(crash), "a project whose comic check fails finishes")
    jc = jobs.read(crash)
    check(jc["state"] == "done" and jc.get("looks", {}).get("verdict") == "unknown",
          f"a failed check is recorded unknown; the run goes on ({jc['state']}, {jc.get('looks', {}).get('verdict')})")
    check(os.path.isfile(jobs.path(crash, "out", "001.png")), "a failed check: the pages are read all the same")
finally:
    looks.page_kind = _real

# -- a second run does not judge the project again (the recorded verdict stands)
before = jobs.read(off)["looks"]
calls = []
_real_kind = looks.page_kind
looks.page_kind = lambda p: (calls.append(p), _real_kind(p))[1]
try:
    jobs.run_now(off)
    run(off)
finally:
    looks.page_kind = _real_kind
check(jobs.read(off)["looks"]["sampled"] == before["sampled"] and calls == [],
      f"a second run keeps the recorded verdict and opens no page again ({len(calls)} pages opened)")

# -- turning skip_plain on later makes the recorded verdict stale: the project is judged again and its plain pages are
# left out (the option's change must be seen, not answered from the old record)
# a project of text pages, so turning the option on really leaves a page out (a text page beside a comic page would now
# stay in: it is narration there, which the mixed-project checks above cover)
turn = jobs.create("turn", [], pages_of(["comic", "text", "text", "text"]), {"src": "ko", "dst": "en"})
check(run(turn), "the project with skip_plain off finishes")
check(jobs.read(turn)["looks"]["skip"] is False and jobs.read(turn)["looks"]["skipped"] == [],
      "skip_plain off: its record says so")
job = jobs.read(turn)
job["options"]["skip_plain"] = True
jobs._write(turn, job)
jobs.run_now(turn)
check(run(turn), "the same project with skip_plain on finishes")
jt = jobs.read(turn)
check(jt["looks"]["skip"] is True and jt["looks"]["skipped"] == ["002", "003", "004"],
      f"skip_plain turned on later: the project is judged again and the text pages skipped ({jt['looks'].get('skipped')})")
# (the page was read in the first run, and that reading stays: skip_plain leaves a page out of THIS run's stages, it does
# not un-read the project; what proves the second run left it out is that it was not read AGAIN)
check(jt["looks"]["skipped"] == ["002", "003", "004"],
      "skip_plain turned on later: the text pages are left out of the second run")

# -- the default in the settings is off (a professional's file must not lose a page by itself)
check(store.defaults()["form"].get("skip_plain") is False, "the settings default for skip_plain is false")
# an old settings.json (written before the option existed) has no skip_plain: reading it fills the default in, and a
# project made from it is off
import tempfile  # noqa: E402
from transapp.store import Settings  # noqa: E402
_old = os.path.join(root, "old_settings.json")
json.dump({"form": {"src": "ja", "dst": "en", "sfx": True, "picture": False}}, open(_old, "w"))
check(Settings(_old).get()["form"]["skip_plain"] is False,
      "an old settings file (no skip_plain) reads as skip_plain off")
check(jobs.resolve_options({"src": "ja", "dst": "en"})["skip_plain"] is False,
      "a project made from settings without the option has skip_plain off")
check(store.validate({"form": {"skip_plain": True}})["form"]["skip_plain"] is True,
      "the settings take skip_plain as a real boolean")
_ss = None
try:
    store.validate({"form": {"skip_plain": "yes"}})
except ValueError as e:
    _ss = str(e)
check(_ss and "skip_plain" in _ss, f"the settings refuse a skip_plain that is no boolean ({_ss})")

# ---------------------------------------------------------------- a webtoon's narration slice, and the redo of a left-out page
# A strip's narration slice is part of the story: white ground, even lines, no art, and its kind is `text` by every measure
# the check has. Left out, its lines are never translated and the project keeps them in the source language. The whole
# point of this block: beside comic pages, a page of even lines is NOT left out.
def narration_slice(n=14, w=800, h=2400, pitch=64, y0=500):
    """A made-up webtoon slice: n centred lines of prose on white, no balloon, no art."""
    from PIL import Image, ImageDraw
    im = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(im)
    f = font(30, "ComicNeue-Regular.ttf")
    lines = ["The rain had not stopped for three days.", "Nobody in the town knew why.",
             "She waited by the window,", "counting the cars that passed.", "Then the phone rang."]
    for i in range(n):
        t = lines[i % len(lines)]
        tw = d.textlength(t, font=f)
        d.text(((w - tw) / 2, y0 + i * pitch), t, fill=0, font=f)
    return im


# the kind itself: the slice does read `text` (so the rule cannot be "text pages are never text" -- it is the project's
# company that saves it), and a real page of type reads `text` too
import tempfile as _tf  # noqa: E402
_slice_path = os.path.join(root, "narration_slice.png")
narration_slice().save(_slice_path)
_kind, _m = looks.page_kind(_slice_path)
check(_kind == looks.TEXT,
      f"a narration slice measures as a page of type, which is what makes the project rule necessary ({_kind})")
_doc_path = os.path.join(root, "real_doc.png")
text_page().save(_doc_path)
check(looks.page_kind(_doc_path)[0] == looks.TEXT, "a real page of type reads text as well")

# a project of comic pages with narration slices among them: every page is translated, including the slices
_nar = [("001.png", _png_of(comic_page)), ("002.png", _png_of(narration_slice))]
strip_ch = jobs.create("narration", [], _nar + [("003.png", _png_of(comic_page))],
                       {"src": "ko", "dst": "en", "skip_plain": True})
check(run(strip_ch), "a project of comic pages with a narration slice finishes")
_js = jobs.read(strip_ch)
check(_js["looks"]["skipped"] == [],
      f"a narration slice beside comic pages is not left out ({_js['looks'].get('skipped')})")
check(os.path.isfile(jobs.path(strip_ch, "layout", "002.json")),
      "…it is read, so its lines can be translated")

# a project whose pages are all narration slices and one piece of art: the strip is cut, so the slices stay in too
_all_nar = jobs.create("narrstrip", [], _nar, {"src": "ko", "dst": "en", "skip_plain": True, "strip": True})
check(run(_all_nar), "a project of narration slices with the strip flag on finishes")
# the cut adds a BLANK tail page (the strip's last piece is empty paper): that one is rightly left out, and the slices
# that carry the story are not. The assertion names both, so a rule that let a slice go would fail here.
_nar_looks = jobs.read(_all_nar)["looks"]
check([p for p in _nar_looks["skipped"] if _nar_looks["pages"].get(str(int(p))) != "blank"] == [],
      f"a strip's narration slices are never left out; only its blank tail is ({_nar_looks.get('skipped')})")
check(all(_nar_looks["pages"].get(str(n)) != "text" for n in (1, 2)),
      f"…and the slices read comic, not text, because they sit beside comic art ({_nar_looks.get('pages')})")

# a real document: its text pages ARE left out (the option still does what it says)
_doc = jobs.create("realdoc", [], pages_of(["text", "text", "text"]), {"src": "ko", "dst": "en", "skip_plain": True})
check(run(_doc), "a project of text pages with skip_plain on finishes")
check(jobs.read(_doc)["looks"]["skipped"] == ["001", "002", "003"],
      f"a document's text pages are left out ({jobs.read(_doc)['looks'].get('skipped')})")

# -- the redo of a left-out page translates it. Before the fix it was left out again, so a page skipped by mistake could
# never be recovered except by a new project.
_redo = jobs.create("redoplain", [], pages_of(["text", "text", "text"]), {"src": "ko", "dst": "en", "skip_plain": True})
check(run(_redo), "the skipped project finishes")
check(jobs.read(_redo)["looks"]["skipped"] == ["001", "002", "003"], "all three pages were left out")
check(not os.path.isfile(jobs.path(_redo, "layout", "002.json")), "a left-out page has no reading")
jobs.redo(_redo, "002", "translate")
check(run(_redo), "the redo of a left-out page finishes")
check(os.path.isfile(jobs.path(_redo, "layout", "002.json")),
      "the redo of a left-out page translates it (it has a reading now)")
_rlook = jobs.read(_redo)["looks"]
check("002" not in _rlook["skipped"],
      f"…and that page is no longer left out ({_rlook.get('skipped')})")
check("001" in _rlook["skipped"] and "003" in _rlook["skipped"],
      f"…while the pages nobody asked about still are ({_rlook.get('skipped')})")

check.done()

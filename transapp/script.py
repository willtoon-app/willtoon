# SPDX-License-Identifier: AGPL-3.0-only
"""A project's script out and back in (📄 the professional export's step 1).

Out: one row per lettered piece — page, the number the page shows, the original, the translation, font, size, direction,
the piece's kind and the line's check value — as a .csv or .tsv (UTF-8 with a BOM, so a spreadsheet reads Korean and
Japanese right), a .xlsx and a .docx (both written here with `zipfile` and plain XML: no openpyxl and no python-docx,
which the app does not install), and a plain .txt script. In: the same five, where only the translation column is ever
written back, and only to a line that is still as it was exported (`line_check`).

Two rules hold over every format:

* every text cell / run is escaped for XML, and
* a cell whose text starts with `=`, `+`, `-`, `@`, a tab or a carriage return would be a formula in a spreadsheet, so it
  gets a leading `'` on the way out (a cell that starts with `'` gets a second one) and that `'` is taken off again on
  the way in: what a person sees is what the project said.

Reading a .xlsx / .docx is a zip, so every one of its entries counts against an unpacked total (`_script_zip`: the
unpacked size is judged from the directory before anything is read), each part it needs is inflated here and never past
the size it declares (`_read_part`), every XML part goes through one reader (`_xml`: UTF-8 only, no DTD and no entity in
any form, its depth, elements and attributes bounded, and what it builds bounded too, with the formatting round the
text never built), a cell's column is bounded and only the header's own columns are
kept (`_xlsx_rows`; a .csv / .tsv the same, read row by row: `_csv_rows`), and the file and every cell have a size cap. A damaged or encrypted archive is a plain refusal
(ValueError), like any other script that cannot be read.
"""
import csv
import hashlib
import io
import json
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from xml.parsers import expat

from . import download
from . import langs
from . import line_looks
from . import translate

SCRIPT_FORMATS = ("csv", "tsv", "xlsx", "docx", "txt")   # tsv = the csv reader/writer with a tab
# "kind": what the page calls the piece (a balloon, a caption or sign, a sound effect): for the person, never read back.
# "check": the line's check value (line_check): the import writes a row only to a line that is still as it was exported
COLUMNS = ("page", "balloon", "original", "translation", "font", "size", "direction", "kind", "check")
# the header's names, lower-cased: the csv separator is chosen by which one splits the header into these
_COLUMN_KEYS = frozenset(COLUMNS)
# a cell starting with one of these would be a formula in a spreadsheet: the apostrophe is the usual answer
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")   # the CSV-injection list: = + - @ tab CR
# a project with more rows than this is refused rather than written. It was 5000, which a legitimate project of 300
# pages at 17 pieces a page (5100 rows) hits: the app allows a project of 500 pages, so the script's cap must hold the
# pieces a full project can have, not one page's worth many times over. 20000 holds 500 pages of 40 pieces, well above
# the most any reading of a page produces.
MAX_ROWS = 20000
CELL_CHARS = 20000     # one cell / run: a longer text is refused (it is not a line of a comic)


def _defuse(text):
    """A cell a spreadsheet would run as a formula, made plain by one leading apostrophe — and a cell that already
    starts with an apostrophe gets a second one, so the real one is not mistaken for the guard on the way back.

    Doubling is what makes the guard reversible: without it a line that genuinely starts `'-` was written as it was and
    then read back without its apostrophe, so every format lost a real character."""
    s = "" if text is None else str(text)
    if s.startswith("'"):
        return "'" + s
    return "'" + s if s.startswith(FORMULA_START) else s


def _undefuse(text):
    """The apostrophe _defuse added, taken off again: a doubled one is a real apostrophe, a single one before a formula
    start is ours."""
    s = "" if text is None else str(text)
    if s.startswith("''"):
        return s[1:]
    if len(s) >= 2 and s[0] == "'" and s[1] in tuple(f[0] for f in FORMULA_START):
        return s[1:]
    return s


def _direction(unit, opts, rep=None):
    """A line's ↕ direction as a word: the one its letters stand in (`rep` = the line's report), else the line's own, else
    the project's."""
    d = (rep or {}).get("dir") or unit.get("dir")
    if d in ("v", "vertical"):
        return "vertical"
    if d in ("h", "horizontal"):
        return "horizontal"
    return "vertical" if (opts or {}).get("vertical") else "horizontal"


def line_check(page, uid, src, tr):
    """A line's check value: "k" and 12 hex digits of a hash of its page, its id, its original and its translation, as
    the project holds them (src = the layout's own text, tr = the detail's translation: Jobs.detail's "src" / "tr").

    The export writes it in every row and the import (Jobs.script_rows) computes it again from the line as it is then: a
    row whose check is not the line's now is not written, so a line changed in the app since the export (or translated or
    read again, or a row moved onto another line) is never overwritten by the script's older text. The leading letter
    keeps a spreadsheet from reading the value as a number. It guards against accidents, not an attacker: whoever can
    send a script can already change the line through the edits route."""
    key = json.dumps([str(page), str(uid), src or "", tr or ""], ensure_ascii=False)
    return "k" + hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def rows(detail, opts=None):
    """A project's detail (Jobs.detail) -> the script rows, page by page, in the page's own order.

    One row per LETTERED PIECE the page shows, numbered exactly as the page numbers it: the unit's own `id`, which the
    reader assigns in reading order and the page prints on every line. That is every piece -- a balloon, a caption, a
    sign, a sound effect -- because a caption or a sign is a line like any other, and a script that left it out could
    neither be checked nor corrected. A piece kept as drawn still has its row (its translation is what the lettering
    shows).

    (This used to count balloons only and number them 1.. a page, which was NOT the number the page shows: a caption
    above the first balloon was script row 1 but page line 1, so a row could name another line.)

    "check" is the line's line_check, made from the detail's own src / tr (not the tag-stripped cells), exactly as
    Jobs.script_rows makes it again from the layout's src and the stored translation. A page the detail marks `hidden`
    has no rows: a hidden page is in no export.

    "font", "size" and "direction" are those the page's letters stand in, by the line's report: the font
    (line_looks.letters_font; empty = the project's); the letter size set on the line, x the automatic one or, for a line
    lettered by numbers, x the size it was made at (letter_write._restyle changes its numbers with it); empty = none set, or
    the line is drawn as a picture, which does not use it; the direction. On a page still to be lettered again after a
    change, the report is about the letters before it: there they are the line's stored ones."""
    out = []
    offered = langs.target((opts or detail.get("options") or {}).get("dst")).fonts
    for page in detail.get("pages") or []:
        if page.get("hidden"):
            continue
        waits = page.get("relettering")
        for u in page.get("units") or []:
            rep = u.get("fit") if not waits and isinstance(u.get("fit"), dict) else {}
            out.append({
                "page": page.get("name"),
                "balloon": u.get("id"),    # the number the page shows, not a count of balloons
                "id": u.get("id"),
                # what the PAGE calls the piece, by the page's own rule (web/lines.js, the line editor's label): a sound,
                # a piece in a balloon, or else a caption / a sign. The layout's `kind` is only text or sfx and cannot
                # tell a balloon from a caption on its own, so the balloon is the detail's `bubble`.
                "kind": ("sfx" if u.get("kind") == "sfx" else "balloon" if u.get("bubble") else "text"),
                "original": translate.strip_tag(u.get("src") or ""),
                "translation": translate.strip_tag(u.get("tr") or ""),
                "font": line_looks.letters_font(u.get("font"), rep, offered),
                "size": "" if u.get("scale") is None or rep.get("look") == "svg" else u.get("scale"),
                "direction": _direction(u, opts, rep),
                "check": line_check(page.get("name"), u.get("id"), u.get("src") or "", u.get("tr") or ""),
                "keep": bool(u.get("keep")),
                "low": bool(u.get("low")),
            })
    if len(out) > MAX_ROWS:
        raise ValueError(f"this project has {len(out)} lines; a script holds at most {MAX_ROWS} "
                         f"(a full project of 500 pages fits)")
    return out


def line_rows(filename, detail, opts=None):
    """The same rows (all `COLUMNS`, nine of them). The reader takes a table that has at least page, balloon and
    translation (any other column it does not know is passed over); the import also needs the check column."""
    return rows(detail, opts)


# the code points no encoding and no XML hold: half a surrogate pair, U+FFFE and U+FFFF (never a character)
_NOT_A_CHAR = re.compile("[\ud800-\udfff\ufffe\uffff]")


def _cell_text(value):
    """A cell's text as every format can carry it: a character no encoding holds (half a surrogate pair,
    U+FFFE, U+FFFF) is dropped, so one odd character cannot make the whole export fail or write a file our own reader
    refuses, and a CR LF is one break (a spreadsheet, Word and an editor all normalise it, so keeping both characters
    would make an untouched line read as changed)."""
    s = _NOT_A_CHAR.sub("", "" if value is None else str(value)).replace("\r\n", "\n")
    if len(s) > CELL_CHARS:
        raise ValueError(f"a script cell holds at most {CELL_CHARS} characters")
    return s


# ---------------------------------------------------------------- .csv (UTF-8 with a BOM)
def to_csv(script, delimiter=","):
    """The script as .csv (or .tsv with `delimiter="\t"`), UTF-8 with a BOM so spreadsheet programs read Korean and
    Japanese right. A leading apostrophe protects a cell a spreadsheet would take for a formula."""
    import csv
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n", delimiter=delimiter)
    w.writerow(COLUMNS)
    for r in script:
        w.writerow([_defuse(_cell_text(r["page"])), _defuse(str(r["balloon"])), _defuse(_cell_text(r["original"])),
                    _defuse(_cell_text(r["translation"])), _defuse(_cell_text(r["font"])),
                    _defuse(_cell_text(r["size"])), _defuse(_cell_text(r["direction"])),
                    _defuse(_cell_text(r.get("kind", ""))), _defuse(_cell_text(r.get("check", "")))])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------- .xlsx (spreadsheetML, written by hand)
def _xlsx_text(text):
    """A cell's text for .xlsx: ONE `<t>`, with an Alt+Enter break written as `&#10;` inside it.

    This is the form Excel and LibreOffice both keep. The old form -- `<t>a</t><br/><t>b</t>` -- looked like the run
    break a spreadsheet writes, but SpreadsheetML's rich text holds one `t` and no `br`, and LibreOffice 25.8 joins the
    runs: an untouched .xlsx saved from it came back with the break gone. A literal `&#10;` inside the text survives the
    round trip (5 of 5 saves), so a break is written that way and nothing else. `xml:space="preserve"`
    keeps the leading and trailing spaces a line may hold."""
    return f'<t xml:space="preserve">{_xml_escape(str(text))}</t>'


def _xml_escape(text):
    """Every character XML cannot hold, escaped; a character XML 1.0 forbids outright is dropped, never written raw.

    That includes half a surrogate pair, U+FFFE and U+FFFF: writing one makes a file our own reader refuses whole, which
    is worse than the character being gone from a cell a person can see and retype.

    A newline and a carriage return become character references (`&#10;` / `&#13;`), never raw: a raw one is legal in
    XML text but a reader may normalise it, and a break inside a cell is exactly what must survive."""
    s = "" if text is None else str(text)
    out = []
    for ch in s:
        o = ord(ch)
        if ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == '"':
            out.append("&quot;")
        elif ch == "\n":
            out.append("&#10;")   # an Alt+Enter break inside <t>: a character reference, never a raw newline a reader may fold
        elif ch == "\r":
            out.append("&#13;")   # XML would normalise a raw CR to LF on reading: a character reference keeps it
        elif o < 0x20 and ch != "\t":
            # XML 1.0 forbids it in every spelling (a character reference to it is refused as well): a control
            # character cannot be written in an xml part at all, so it is dropped rather than writing a file no reader
            # can open. The .csv / .tsv / .txt keep it (they are plain text), and the docs say so.
            continue
        elif 0xD800 <= o <= 0xDFFF:
            continue          # half a surrogate pair: no encoding holds it (a lone one made every format fail)
        elif o in (0xFFFE, 0xFFFF):
            continue          # not characters in XML 1.0: a file holding one was refused whole by our own reader
        else:
            out.append(ch)
    return "".join(out)


def _col(i):
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def to_xlsx(script):
    """The script as .xlsx: one sheet, a header row, one row per line. Written with zipfile and plain XML (the reader in
    this module parses it back), so no spreadsheet library is needed."""
    head = "".join(f'<c r="{_col(i)}1" t="inlineStr"><is><t>{_xml_escape(h)}</t></is></c>'
                   for i, h in enumerate(COLUMNS))
    body = []
    for n, r in enumerate(script, start=2):
        cells = []
        for i, key in enumerate(COLUMNS):
            v = r["balloon"] if key == "balloon" else r.get(key, "")
            v = _defuse(_cell_text(v))
            ref = f'{_col(i)}{n}'
            if key == "balloon":
                cells.append(f'<c r="{ref}"><v>{int(v)}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is>{_xlsx_text(v)}</is></c>')
        body.append(f'<row r="{n}">' + "".join(cells) + "</row>")
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData><row r="1">{head}</row>' + "".join(body) + "</sheetData></worksheet>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets><sheet name="Script" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


# ---------------------------------------------------------------- .docx (wordprocessingML, written by hand)
def to_docx(script):
    """The script as .docx: one table, a header row, one row per line, every run escaped. Written with zipfile and plain
    XML, as the .xlsx is."""
    def cell(text, bold=False):
        # every line of the text is its own <w:p> — a paragraph is what Word keeps for Enter, and what a LibreOffice or
        # Word save writes back; <w:br/> alone (the old form) was Shift+Enter, so a break made with Enter came back glued.
        b = "<w:rPr><w:b/></w:rPr>" if bold else ""
        paras = []
        for part in str(text).split("\n"):
            paras.append(f'<w:p><w:r>{b}<w:t xml:space="preserve">{_xml_escape(part)}</w:t></w:r></w:p>')
        return "<w:tc>" + "".join(paras) + "</w:tc>"

    head = "<w:tr>" + "".join(cell(h, bold=True) for h in COLUMNS) + "</w:tr>"
    body = []
    for r in script:
        cells = []
        for key in COLUMNS:
            v = r["balloon"] if key == "balloon" else r.get(key, "")
            cells.append(cell(_defuse(_cell_text(v))))
        body.append("<w:tr>" + "".join(cells) + "</w:tr>")
    table = ('<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>' + head + "".join(body) + "</w:tbl>")
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{table}<w:sectPr/></w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


TXT_CONT = "|"      # how a continued line is marked in the .txt script; the space after it is the writer's, and an
                    # editor that trims trailing spaces must not turn a continuation into something else
TXT_KEPT_LINE = "kept: as drawn"   # a line the lettering shows as the page's own art: its own line, never a suffix
# The block's note line, exactly as `to_txt` writes it: `(<kind> · <font> · <size> · <direction>)`, every empty part left
# out and the parts joined with " · ". The kind is one of the three `rows` gives a piece and the direction is always
# there, so the line always opens with one of those words and closes with the other. Told apart by that shape alone,
# because a translator may type a line of their own in brackets right after the translation ("(whisper)"): that one is
# no note line, and treating it as one dropped it without a word. The middle may hold anything (a font of the person's
# own may have brackets in its name), so only the opening and closing words tell the note apart.
TXT_NOTE = re.compile(r"^\((?:sfx|balloon|text) · (?:.*? · )?(?:vertical|horizontal)\)$")


def _txt_field(label, text):
    """["original: first", "| second", …] — a line holding a newline goes on as marked continuation lines, so the newline
    survives a trip through the plain text and back (a block parser reads one line per field otherwise)."""
    parts = str(text).replace("\r\n", "\n").split("\n")   # a CR LF is one break, as everywhere else
    out = [f"{label}: {parts[0]}"]
    # "|" then one space then the text, so a line that is empty reads "| " and a continuation is never bare "|"; the
    # READER accepts both, because an editor may trim the trailing space off an empty continuation
    out.extend(f"{TXT_CONT} {p}" for p in parts[1:])
    return out


# ---------------------------------------------------------------- .txt (one block per page)
TXT_HOWTO = "A line that goes on is written on the next line starting with | (for example: | and the rest)."


def to_txt(script, title=""):
    """The plain script: one block per page, `[balloon n]` then the original and the translation line under it. A line
    kept as drawn is marked on a line of its own (TXT_KEPT_LINE), then come the piece's kind, font, size and direction in
    brackets and the line's `check:` value.

    Its first line is the project's title and the second says how a line goes on (TXT_HOWTO): a translation with a break
    in it is written on `| ` lines, and a line typed without that mark cannot be told from the block's end. The reader
    skips everything before the first page line, so both lines are the file's own prose and never a row."""
    out = []
    if title:
        out.append(title)
        out.append(TXT_HOWTO)
        out.append("")
    page = None
    for r in script:
        if r["page"] != page:
            page = r["page"]
            if out:
                out.append("")
            out.append(f"=== page {page} ===")
        out.append(f"[balloon {r['balloon']}]")
        out.extend(_txt_field("original", _defuse(_cell_text(r["original"]))))
        out.extend(_txt_field("translation", _defuse(_cell_text(r["translation"]))))
        if r.get("keep"):
            # its own line, so a translation that happens to END with these words is not mistaken for the mark (which
            # is what the suffix form did: "ends (kept as drawn)" read back as "ends")
            out.append(TXT_KEPT_LINE)
        meta = " · ".join(x for x in (r.get("kind") or "", r.get("font") or "", str(r.get("size") or ""),
                                      r.get("direction") or "") if x)
        if meta:
            out.append(f"({meta})")
        if r.get("check"):
            out.append(f"check: {r['check']}")   # the import's proof that the line is still as exported
    return ("\n".join(out) + "\n").encode("utf-8")


def build(script, fmt, title="", name="script"):
    """-> (bytes, file name) of the script in one of SCRIPT_FORMATS. name: the file's own stem (the server passes
    "<title>_<dst>", as the .cbz is named), so a person's exports do not all land as "script.csv"."""
    if fmt not in SCRIPT_FORMATS:
        raise ValueError(f"format: {' or '.join(SCRIPT_FORMATS)}")
    if fmt == "tsv":
        return to_csv(script, "\t"), f"{name}.{fmt}"
    data = {"csv": to_csv, "xlsx": to_xlsx, "docx": to_docx}.get(fmt)
    if data is not None:
        return data(script), f"{name}.{fmt}"
    return to_txt(script, title), f"{name}.{fmt}"


# ---------------------------------------------------------------- back in: every format
# one XML part of a .xlsx / .docx (`_xml`). A script's table sits about ten elements deep. A word processor writes
# about 13 elements round every cell, 9 of them formatting (LibreOffice: tcPr, tcW, tcBorders, pPr, pStyle, bidi, jc
# and two rPr round one p / r / t), so a script of MAX_ROWS rows saved by it is about 2.4 million elements and 0.9
# million attributes. The formatting is parsed and counted but never built (`_xml`'s `skip`), and a built element keeps
# only the attributes the reader reads, so the two kinds of bound differ:
XML_DEPTH = 100
XML_ELEMENTS = 4_000_000       # elements parsed in one part: the bound on time (a few seconds)
XML_ATTRIBUTES = 8_000_000     # attributes parsed in one part: the bound on time
# elements built into the tree plus the attributes they keep: the bound on memory (measured at it: about +460 MB and 5 s
# for one part at most; a MAX_ROWS script saved by LibreOffice builds about 0.75 million)
XML_KEPT = 2_000_000
# what a .docx's document part holds round its text: parsed, never built (none holds a line's text; a `w:tab` inside
# `w:pPr` is a tab STOP, not a tab in the text, so building it would put a tab into the cell)
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DOCX_SKIP = frozenset(_W + n for n in ("rPr", "pPr", "tcPr", "trPr", "tblPr", "tblPrEx", "tblGrid", "sectPr",
                                        "proofErr", "bookmarkStart", "bookmarkEnd", "lastRenderedPageBreak"))
_XML_DECL = re.compile(r"<\?xml\b[^>]*?\bencoding\s*=\s*([\"'])(.*?)\1", re.S)
_DTD = re.compile(r"<!\s*(doctype|entity)", re.I)


class _Refused(ValueError):
    """A refusal raised inside the parser's handlers: it leaves the parser as it is (a plain sentence)."""


def _utf8_part(blob, what):
    """One part's bytes, checked to be UTF-8 text — what Office and LibreOffice write, and the only encoding the parser
    is then allowed to read (`_xml` holds expat to it, so the text checked here is the text parsed). Refused: bytes that
    are not UTF-8 (a UTF-16 or UTF-32 byte-order mark among them), a NUL (UTF-16 / UTF-32 without a mark reads as UTF-8
    full of NULs, and XML has no NUL), an XML declaration that names another encoding, and a DOCTYPE or ENTITY written
    in any case. -> the part's text."""
    try:
        text = bytes(blob).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{what} has a part that is not UTF-8, so it is not read") from None
    if "\x00" in text:
        raise ValueError(f"{what} has a part that is not UTF-8, so it is not read")
    decl = _XML_DECL.match(text)
    if decl and decl.group(2).strip().lower() not in ("utf-8", "utf8"):
        raise ValueError(f"{what} has a part that is not UTF-8, so it is not read")
    if _DTD.search(text):
        raise ValueError(f"{what} declares a DTD or an entity, so it is not read")
    return text


def _et_name(name):
    """expat's "uri}local" (namespace_separator "}") as ElementTree's "{uri}local"."""
    return "{" + name if "}" in name else name


_X_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")


def _decode_x_escapes(text):
    """`_xHHHH_` -> the character it names: the way Excel and LibreOffice store a character XML cannot carry (a control
    character, some of the odd planes). Undecoded, a bell came back as the literal `bell_x0007_here`.

    Only a code point XML 1.0 allows is put back (an `_x0000_` stays as it is written: there is no such character to
    return), and a doubled escape (`_x005F_x0007_`, the escape of the literal `_x0007_`) decodes to the plain text."""
    if not isinstance(text, str) or "_x" not in text:
        return text

    def put(m):
        o = int(m.group(1), 16)
        if o < 0x20 and o not in (0x09, 0x0A, 0x0D):
            return chr(o)          # a control character XML cannot carry, which is exactly what this form is for
        if o == 0x09 or o == 0x0A or o == 0x0D:
            return chr(o)
        if 0xD800 <= o <= 0xDFFF or o == 0xFFFE or o == 0xFFFF:
            return m.group(0)      # not a character: leave the spelling alone
        return chr(o)
    return _X_ESCAPE.sub(put, text)


def _xml(blob, what, skip=frozenset(), attrs=None):
    """Parse one part of a .xlsx / .docx -> its ElementTree root: the one way every part is read.

    The part must be UTF-8 (`_utf8_part`) and expat is held to UTF-8, whatever the part's declaration or first bytes say,
    so the refusals below hold in the only encoding the parser reads. A DOCTYPE, an entity, a notation or an external
    entity is refused by the parser itself as well, so nothing in a part can expand: its text is at most its own size
    (checked as it is read). An element nested deeper than XML_DEPTH, more than XML_ELEMENTS elements or more than
    XML_ATTRIBUTES attributes parsed, or more than XML_KEPT elements and kept attributes built, are refused while
    parsing, before the tree they would make is built. Every refusal and every parse error is a plain sentence
    (ValueError).

    skip: element names (ElementTree's `{uri}local`) that are parsed and counted, but neither they nor anything inside
    them is built: the formatting round a word processor's text. attrs: the attribute names a built element keeps (None:
    all of them); a reader names the ones it reads, so a part's attributes take no memory beyond those."""
    _utf8_part(blob, what)
    tb = ET.TreeBuilder()
    seen = {"depth": 0, "elements": 0, "attributes": 0, "kept": 0, "chars": 0, "skipping": 0}
    limit = len(blob)

    def refuse(*_args):
        raise _Refused(f"{what} declares a DTD or an entity, so it is not read")

    def start(tag, a):
        seen["depth"] += 1
        seen["elements"] += 1
        seen["attributes"] += len(a)
        if seen["depth"] > XML_DEPTH:
            raise _Refused(f"{what} has a part nested more than {XML_DEPTH} deep, so it is not read")
        if seen["elements"] > XML_ELEMENTS:
            raise _Refused(f"{what} has a part with more than {XML_ELEMENTS} elements, so it is not read")
        if seen["attributes"] > XML_ATTRIBUTES:
            raise _Refused(f"{what} has a part with more than {XML_ATTRIBUTES} attributes, so it is not read")
        if seen["skipping"]:           # inside a skipped element: counted above, not built
            seen["skipping"] += 1
            return
        name = _et_name(tag)
        if name in skip:
            seen["skipping"] = 1
            return
        if attrs is None:
            kept = {_et_name(k): v for k, v in a.items()}
        else:
            kept = {n: v for n, v in ((_et_name(k), v) for k, v in a.items()) if n in attrs}
        seen["kept"] += 1 + len(kept)
        if seen["kept"] > XML_KEPT:
            raise _Refused(f"{what} has a part with more than {XML_KEPT} elements and attributes to read, so it is "
                           f"not read")
        tb.start(name, kept)

    def end(tag):
        seen["depth"] -= 1
        if seen["skipping"]:
            seen["skipping"] -= 1      # the skipped element's own end brings it back to 0
            return
        tb.end(_et_name(tag))

    def data(text):
        seen["chars"] += len(text)
        if seen["chars"] > limit:      # cannot happen without an entity: the bound on expansion, held all the same
            raise _Refused(f"{what} has a part whose text is longer than the part, so it is not read")
        if not seen["skipping"]:
            tb.data(text)

    p = expat.ParserCreate("UTF-8", "}")
    p.buffer_text = True
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    p.StartDoctypeDeclHandler = refuse
    p.EntityDeclHandler = refuse
    p.UnparsedEntityDeclHandler = refuse
    p.NotationDeclHandler = refuse
    p.ExternalEntityRefHandler = refuse
    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = data
    try:
        p.Parse(bytes(blob), True)
        return tb.close()
    except _Refused:
        raise
    except (expat.ExpatError, AssertionError):   # (TreeBuilder.close asserts a whole tree)
        raise ValueError(f"{what} is not readable as XML") from None


def _sheet_name(z, what):
    """The first worksheet's entry name in a .xlsx: the workbook's own part, or the only sheet in the archive. Only the
    NAME is looked up here (from the directory); `_read_part` opens it."""
    names = z.namelist()
    want = "xl/worksheets/sheet1.xml"
    if want in names:
        return want
    sheets = sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml"))
    if not sheets:
        raise ValueError(f"{what} holds no worksheet")
    return sheets[0]


def _docx_table(z, what, cap):
    """The tables of a .docx's main part (the one entry this format needs)."""
    if "word/document.xml" not in z.namelist():
        raise ValueError(f"{what} holds no document")
    # the formatting is parsed, never built, and no attribute is kept: the reading needs only the text's own elements
    return _xml(_read_part(z, "word/document.xml", what, cap), what, skip=_DOCX_SKIP, attrs=())


# a script is a small file; its unpacked total is this many times limits.max_script_mb, and that is the whole rule
UNPACK_FACTOR = 5


def _unpack_limit(limits):
    """The bytes an .xlsx / .docx may unpack to, exactly once: `UNPACK_FACTOR` × the script's own cap.

    `limits` is the cap on the script's own bytes (what the route passes, limits.max_script_mb). It used to be that the
    route passed `cap * 5` and `_zip_pair` multiplied by 5 again, so the documented 50 MB was really 250 MB; the factor
    now lives here and the route hands over the bare cap. A pair is still understood (the module stays usable on its own)
    and its second number wins, so a caller that has already worked out its total is not multiplied twice."""
    if limits is None:
        return None
    try:
        _page_bytes, total_bytes = limits
    except TypeError:
        return int(limits) * UNPACK_FACTOR
    return int(total_bytes)


class _ScriptZip(zipfile.ZipFile):
    """A script archive that keeps its own bytes: `_read_part` inflates an entry from them itself (zipfile would stop at
    the declared size, so a check on what it hands over could never see more)."""

    def __init__(self, blob):
        self.raw = memoryview(blob)
        super().__init__(io.BytesIO(blob))


# what opening or reading a damaged archive can raise besides ValueError (none of these is one, so each would reach the
# route as a 500): a bad header, CRC or name, a cut-off stream, an encrypted entry, a method zipfile lacks
_ZIP_FAULTS = (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError,
               OSError, struct.error, IndexError, KeyError)


def _damaged(what, name=None):
    return ValueError(f"{what}{'/' + name if name else ''} is damaged or encrypted, so it cannot be read")


def _script_zip(blob, what, limits):
    """Open an .xlsx / .docx and refuse it before a byte is unpacked if its entries add up to too much.

    Two things this must not repeat: the old code built the size check's entry list from the `.xml` / `.rels` names only,
    so a 500 MB `bomb.bin` was invisible to it and read fine; and `download._zip_sizes` is a page-archive rule (one page's
    size, the pages' total), which is the wrong shape here. Every entry in the directory counts, whatever its name, and
    the total is the script's own `_unpack_limit`. Nothing is decompressed to make that judgement: `ZipInfo.file_size` is
    the declared size in the central directory, which is what a bomb has to lie about to get through — and the declared
    size is checked again against the bytes actually inflated (see `_read_part`). A file that is no zip, or a damaged
    one, is a plain refusal."""
    try:
        z = _ScriptZip(blob)
    except (ValueError,) + _ZIP_FAULTS:
        raise ValueError(f"{what} is not a zip file") from None
    total_cap = _unpack_limit(limits)
    total = 0
    for info in z.infolist():
        size = info.file_size
        if total_cap is not None and size > total_cap:
            z.close()
            raise ValueError(f"{what} is too big: its entries unpack to more than {total_cap / download.MB:g} MB")
        total += size
    if total_cap is not None and total > total_cap:
        z.close()
        raise ValueError(f"{what} is too big: its entries unpack to more than {total_cap / download.MB:g} MB")
    return z, total


_LOCAL = struct.Struct("<IHHHHHIIIHH")      # a zip entry's local header (30 bytes), APPNOTE 4.3.7
_LOCAL_SIG = 0x04034B50
_NOT_PLAIN = 0x01 | 0x20 | 0x40             # flag bits: encrypted, patch data, strong encryption
_STORED, _DEFLATED = 0, 8                   # the two methods Office and LibreOffice write


def _read_part(z, name, what, total_cap):
    """One part of a script archive (a `_script_zip`), read only when it is needed, inflated here from the archive's own
    bytes, and never to more than the size its directory declares.

    zipfile stops reading an entry at its declared size, so a check made on the bytes it hands over could never see
    more: the re-check lived in zipfile, not here. So the entry's stored bytes are taken from the archive (after a local
    header that must name the same file as the directory) and inflated with room for one byte past the declared size:
    that byte is the tell, and an entry that holds more than its directory says is refused; one that holds less, a
    stream cut short and a CRC that does not match are refused too. Only stored and deflated entries are read; an
    encrypted entry or another method is refused in words — every fault a plain ValueError. An entry the reader never
    asks for (media, a binary) is never inflated at all: `_script_zip` judges it from the directory."""
    info = z.getinfo(name)                       # KeyError -> not in the archive: the caller's own sentence
    size = info.file_size
    if total_cap is not None and size > total_cap:
        raise ValueError(f"{what} is too big: its entries unpack to more than {total_cap / download.MB:g} MB")
    raw = z.raw
    try:
        off = info.header_offset
        sig, _v, flags, method, _t, _d, _crc, _cs, _us, nlen, xlen = _LOCAL.unpack(raw[off:off + _LOCAL.size])
        local = bytes(raw[off + _LOCAL.size:off + _LOCAL.size + nlen])
        local = local.decode("utf-8" if info.flag_bits & 0x800 else "cp437")
    except (ValueError,) + _ZIP_FAULTS:
        raise _damaged(what, name) from None
    if sig != _LOCAL_SIG or local != info.orig_filename or (flags | info.flag_bits) & _NOT_PLAIN:
        raise _damaged(what, name)
    if method != info.compress_type or method not in (_STORED, _DEFLATED):
        raise ValueError(f"{what}/{name} is compressed in a way a script is not written, so it cannot be read")
    start = off + _LOCAL.size + nlen + xlen
    data = raw[start:start + info.compress_size]
    if len(data) < info.compress_size:
        raise _damaged(what, name)
    if method == _STORED:
        out = bytes(data)
    else:
        d = zlib.decompressobj(-15)
        try:
            out = d.decompress(data, size + 1)   # +1: one byte past the declared size is the tell
        except zlib.error:
            raise _damaged(what, name) from None
        if len(out) <= size and not d.eof:
            raise _damaged(what, name)           # the stream stops before its end
    if len(out) > size:
        raise ValueError(f"{what}/{name} is bigger than its directory says")
    if len(out) < size:
        raise ValueError(f"{what}/{name} is smaller than its directory says")
    if zlib.crc32(out) != info.CRC:
        raise _damaged(what, name)
    return out


# the spreadsheet main namespace, once
_SS_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
# parsed, never built (`_xml`'s skip): a run's formatting and the furigana guide in the shared strings, and everything
# of a sheet but its cells' values (a formula's own text is not the cell's text either)
_STRINGS_SKIP = frozenset(_SS_NS + n for n in ("rPr", "rPh", "phoneticPr"))
_SHEET_SKIP = frozenset(_SS_NS + n for n in (
    "sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "f", "sheetProtection", "autoFilter", "mergeCells",
    "phoneticPr", "conditionalFormatting", "dataValidations", "hyperlinks", "printOptions", "pageMargins", "pageSetup",
    "headerFooter", "rowBreaks", "colBreaks", "ignoredErrors", "drawing", "legacyDrawing", "tableParts", "extLst",
    "rPr", "rPh"))


def _shared_strings(z, what, cap=None):
    """A .xlsx's shared string table -> [str], in index order.

    A spreadsheet does not put text in the sheet: a text cell holds a NUMBER pointing into `xl/sharedStrings.xml`, and
    Excel and LibreOffice both write files that way, so without this table every text cell reads as empty (which is how
    every .xlsx a person saved was refused as "no page, balloon and translation columns"). A string item may hold several
    runs (`<r><t>`), a phonetic run (`<rPh>`, Japanese furigana — NOT part of the text), and line breaks as `<w:br/>`-like
    `<br/>` or as a newline inside `<t>`; the runs are joined and the phonetic ones skipped. cap: `_unpack_limit`, so the
    part is refused if it alone passes the script's unpacked total."""
    name = "xl/sharedStrings.xml"
    if name not in z.namelist():
        return []
    root = _xml(_read_part(z, name, what, cap), what, skip=_STRINGS_SKIP, attrs=())
    ns = _SS_NS
    out = []
    for si in root.findall(ns + "si"):
        out.append(_runs_text(si))
    return out


def _runs_text(holder, ns=_SS_NS):
    """The text of a string item or a cell's `<is>`: its runs joined, a `<br/>` a newline, a PHONETIC run (`<rPh>`) left
    out entirely — a phonetic run is a subtree of its own, so it has to be skipped as a subtree, not as one node."""
    parts = []
    for node in holder:
        tag = node.tag
        if tag == ns + "rPh":      # furigana: the guide, not the text
            continue
        if tag == ns + "t":
            # a `<t>` may carry a break inside it as a literal newline (LibreOffice, Excel, and what this module now
            # writes): keep it, or a cell that was one run with an Alt+Enter comes back glued
            parts.append(node.text or "")
        elif tag in (ns + "br", ns + "cr"):
            parts.append("\n")
        elif tag == ns + "tab":
            parts.append("\t")
        elif tag == ns + "r":      # a run: its own children
            parts.append(_runs_text(node, ns))
        elif tag in (ns + "v",):   # a plain value
            parts.append(node.text or "")
    return "".join(parts)


def _cell_text_of(c, shared, what):
    """One cell's text: a shared-string pointer, an inline string, or a plain value — with its runs joined.

    `t="s"` is a shared string (its `<v>` is an index), `t="inlineStr"` holds `<is><t>` in the sheet itself, `t="str"`
    a formula's text result, and no `t` at all a number. Runs are joined and a `<br/>` becomes a newline, because a
    spreadsheet's Alt+Enter is a line break and must not silently disappear."""
    ns = _SS_NS
    kind = c.get("t") or ""
    if kind == "e":
        # t="e" is an ERROR cell: the spreadsheet could not evaluate it (a translation starting with - or + was taken
        # for a formula). Reading it as text would import "#NAME?" as the line, so it is refused in the caller's words.
        raise ValueError(f"{what} holds a spreadsheet error cell, not a text: the script was changed by a spreadsheet")
    if kind == "s":
        vs = list(c.iter(ns + "v"))
        if not vs or not (vs[0].text or "").strip():
            return ""
        try:
            i = int(vs[0].text.strip())
        except ValueError:
            raise ValueError(f"{what} has a cell pointing at a shared string that is not a number") from None
        if i < 0 or i >= len(shared):
            raise ValueError(f"{what} has a cell pointing at shared string {i}, of {len(shared)}")
        return _decode_x_escapes(shared[i])
    if kind == "inlineStr":
        holder = c.find(ns + "is")
        if holder is None:
            return ""
        return _decode_x_escapes(_runs_text(holder))
    parts = []
    for node in c:
        if node.tag == ns + "is":
            parts.append(_runs_text(node))
        elif node.tag in (ns + "v", ns + "t"):
            parts.append(node.text or "")
    if not parts:
        return ""
    return _decode_x_escapes("".join(parts))


SHEET_COLUMNS = 16384      # XFD: a spreadsheet's last column
SHEET_ROWS = 1048576       # …and its last row
_CELL_REF = re.compile(r"([A-Za-z]{1,3})([0-9]{1,7})")


def _cell_column(ref, before, what):
    """A cell's column (1 = A) from its reference ("C12"), held to a spreadsheet's own sheet (A … XFD, rows 1 …
    1 048 576); a cell without a reference is the one after the cell before it (`before`), as SpreadsheetML has it."""
    if not ref:
        col = before + 1
    else:
        m = _CELL_REF.fullmatch(ref)
        if not m or not 1 <= int(m.group(2)) <= SHEET_ROWS:
            raise ValueError(f"{what} has a cell whose reference is not a cell of a sheet")
        col = 0
        for ch in m.group(1).upper():
            col = col * 26 + (ord(ch) - 64)
    if col > SHEET_COLUMNS:
        raise ValueError(f"{what} has a cell past a sheet's last column (XFD)")
    return col


def _xlsx_rows(blob, what, limits):
    """The cell texts of a .xlsx's first sheet -> [[str]] per row: the header's columns that name one of ours (the first
    of each name, in the header's order), and only those.

    A cell names its own column, so a row is never built as a list up to its last cell: one cell far to the right made a
    list that long for every row (`AAAAAAA2` is column 321 272 407, about 2.6 GB a row from a 474-byte sheet). The
    reference is bounded (`_cell_column`), the first row with text is the header, a later row keeps only the header's
    known columns (read() needs no other; gaps are never filled), a row without text in them is left out, and a sheet
    with more rows than a script holds is refused as soon as the count passes it."""
    z, _total = _script_zip(blob, what, limits)
    cap = _unpack_limit(limits)
    with z:
        shared = _shared_strings(z, what, cap)         # only the parts the reading needs are ever decompressed
        # a cell's reference and type are the only attributes the reading uses
        root = _xml(_read_part(z, _sheet_name(z, what), what, cap), what, skip=_SHEET_SKIP, attrs=("r", "t"))
    ns = _SS_NS
    keep, out = None, []
    for row in root.iter(ns + "row"):
        col, cells = 0, {}
        for c in row.iter(ns + "c"):
            col = _cell_column(c.get("r"), col, what)
            if keep is None or col in keep:
                text = _cell_text_of(c, shared, what)
                if text:
                    cells[col] = text
        if not cells:
            continue
        if keep is None:         # the header: its columns that name one of ours
            names, keep = set(), []
            for k in sorted(cells):
                name = _norm(cells[k]).lower()
                if name in _COLUMN_KEYS and name not in names:
                    names.add(name)
                    keep.append(k)
        out.append([cells.get(k, "") for k in keep])
        if len(out) > MAX_ROWS + 1:
            raise ValueError(f"{what} holds more than {MAX_ROWS} rows; a script holds at most {MAX_ROWS}")
    return out


def _docx_rows(blob, what, limits):
    """The first table of a .docx -> [[str]] per row, in cell order."""
    z, _total = _script_zip(blob, what, limits)
    with z:
        root = _docx_table(z, what, _unpack_limit(limits))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    table = root.find(".//" + ns + "tbl")
    if table is None:
        raise ValueError(f"{what} holds no table")
    out = []
    for tr in table.findall(ns + "tr"):
        row = []
        for tc in tr.findall(ns + "tc"):
            # a cell's paragraphs are its lines: Word stores Enter as a new <w:p>, Shift+Enter as <w:br/>, and a
            # LibreOffice or Word save keeps both. Joining the paragraphs with nothing (the old form) glued
            # "Wait!" + "Come back!" into "Wait!Come back!".
            paras = []
            for p in _cell_paragraphs(tc, ns):
                parts = []
                for node in p.iter():
                    if node.tag == ns + "t":
                        parts.append(node.text or "")
                    elif node.tag in (ns + "br", ns + "cr"):
                        parts.append("\n")   # SoftBreak/Break: a line break within a paragraph
                    elif node.tag == ns + "tab":
                        parts.append("\t")
                paras.append("".join(parts))
            row.append(_decode_x_escapes("\n".join(paras)))   # Word's own spelling for a control character
        out.append(row)
    return out


def _cell_paragraphs(tc, ns):
    """A table cell's paragraphs IN DOCUMENT ORDER (`findall` would give only direct children of the cell, which misses
    any paragraph nested in a content control). A cell with no `<w:p>` at all is one empty paragraph, so it reads as ""."""
    paras = [n for n in tc.iter(ns + "p")]
    return paras or [tc]


def _csv_delimiter(text):
    """The separator the file itself uses: whichever of ``,`` and ``;`` splits the HEADER row into our column names.

    A person's Excel saves ``;`` where the locale's decimal comma is the list separator (Korean, German, French …), and
    the header is the one row whose field names we know, so it is the honest thing to sniff. Counting separators would
    guess from the body's content; the header cannot be guessed wrong, and a file whose header is neither is left to the
    normal refusal. The header is the first line with a character that is not a space, found without splitting the text
    (a split was one string a line: ten million for a file of empty lines)."""
    m = re.search(r"\S", text)
    if m is None:
        return ","
    end = text.find("\n", m.start())
    line = text[text.rfind("\n", 0, m.start()) + 1:end if end >= 0 else len(text)]
    best = None
    for delim in (",", ";"):
        try:
            fields = next(csv.reader([line], delimiter=delim), [])
        except Exception:
            continue
        hits = sum(1 for f in fields if f.strip().lower() in _COLUMN_KEYS)
        if best is None or hits > best[1]:
            best = (delim, hits)
    return best[0] if best and best[1] else ","


def _csv_rows(blob, what, delimiter=None):
    """The rows of a .csv (UTF-8, with or without a BOM), with ``,`` or ``;`` as its separator -> [[str]] per row, as
    `_xlsx_rows` gives a sheet's: read row by row, the first row with text is the header, a later row keeps only the
    header's columns that name one of ours (read() needs no other), a row without text in them is skipped as it comes,
    and a file with more rows than a script holds is refused as soon as the count passes it. (Every row used to be built
    first and counted after: a 10 MB file of empty lines was ten million lists, about +800 MB.)

    `csv.reader` raises `csv.Error`, which is NOT a `ValueError` — a field over Python's 131072-character limit came out of
    here as an uncaught `_csv.Error`, so the route (which catches `ValueError` for a bad script) let it reach the guard and
    answered 500. It is caught here and said in the module's own sentence, one plain refusal like every other bad script;
    `CELL_CHARS` (20000) is the limit the cells are actually held to, so a field that long is refused for that reason
    where this catches it first."""
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{what} is not UTF-8 text") from None
    # a .tsv's separator is its name's: no sniffing (a tab is never in a cell), so a header written with tabs is read as
    # tabs even when its column names would also split on a comma
    delimiter = delimiter or _csv_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    keep, out = None, []
    try:
        for row in filter(None, reader):   # an empty line is an empty row: dropped before it is looked at
            if keep is None:      # the header: the first row with text, and its columns that name one of ours
                if not any(row):
                    continue
                names, keep = set(), []
                for k, cell in enumerate(row):
                    name = _norm(cell).lower()
                    if name in _COLUMN_KEYS and name not in names:
                        names.add(name)
                        keep.append(k)
                out.append([row[k] for k in keep])
                continue
            cells = [row[k] if k < len(row) else "" for k in keep]
            if not any(cells):
                continue          # a blank row (a spreadsheet leaves them at the end): never kept, never counted
            out.append(cells)
            if len(out) > MAX_ROWS + 1:
                raise ValueError(f"{what} holds more than {MAX_ROWS} rows; a script holds at most {MAX_ROWS}")
    except csv.Error as e:
        raise ValueError(f"{what} is not a readable csv ({e})") from None
    return out


# ---------------------------------------------------------------- the .txt script back in
def _txt_rows(blob, what):
    """"[balloon n]" blocks -> rows of (page, balloon, original, translation). This is the only format whose reading is
    text rather than a table, so it has its own small parser; it reads what to_txt writes.

    What a word processor or a Windows tool saves is the same script: it decodes as UTF-8 with or without a BOM, its line
    ends may be CR LF, and a page line may end in a space or a tab. A .txt with any of those must read as the one the
    export wrote, so the BOM is taken off by the decoder, the CR comes off each line BEFORE its header is matched, and the
    page line's own trailing marks are part of its pattern.

    A translation followed by a line that carries no `| ` mark is a row the .txt cannot hold: the unmarked line ends the
    field, and writing the first line alone would lose the rest without a word. Such a row is marked (`_unmarked`) and
    skipped by the reader's caller with its own reason. The `| ` mark is the only way a line goes on, and the file's first
    line says so."""
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{what} is not UTF-8 text") from None
    rows, page, cur = [], None, None
    for line in text.split("\n"):   # a CR is a formula start here, not a line end (splitlines would eat it)
        line = line.rstrip("\r")
        m = re.match(r"^=+\s*page\s+(.+?)\s*=+\s*$", line, re.I)
        if m:
            page = m.group(1).strip()
            continue
        m = re.match(r"^\[balloon\s+([0-9]+)\]\s*$", line, re.I)
        if m:
            if len(rows) >= MAX_ROWS:
                # counted AS the rows are made: a .txt of more blocks than a script holds is refused before the rest
                # of them are built (10 MB of them used to build 873811 rows, about +242 MB, before the refusal)
                raise ValueError(f"{what} holds more than {MAX_ROWS} rows; a script holds at most {MAX_ROWS}")
            cur = {"page": page, "balloon": int(m.group(1)), "original": "", "translation": ""}
            public_field = None
            rows.append(cur)
            continue
        if cur is None:
            continue
        if line.strip() == TXT_KEPT_LINE:
            cur["_keep"] = True
            cur["_field"] = public_field = None
            continue
        if line.startswith(TXT_CONT):
            # a continuation of the field above it: the newline inside a line, written marked so it cannot be mistaken
            # for a new field. A bare "|" is a continuation too (an editor trimmed the space off an empty line), and the
            # text after the marker is kept as it is: it is a line of the script, so a trailing space in it is content.
            field = public_field
            if field:
                rest = line[len(TXT_CONT):]
                if rest.startswith(" "):
                    rest = rest[1:]   # the writer puts exactly one space after the marker
                cur[field] = cur[field] + "\n" + rest
            continue
        # the space `to_txt` puts after the colon is not part of the value: keep it out of the field, or `_undefuse`
        # would look at it instead of at the defusing apostrophe (that is why an "=" line came back as "'=danger")
        if line.startswith("original:"):
            cur["_field"] = public_field = "original"
            v = line[len("original:"):]
            cur["original"] = v[1:] if v.startswith(" ") else v
        elif line.startswith("translation:"):
            cur["_field"] = public_field = "translation"
            v = line[len("translation:"):]
            # the writer puts ONE space after the colon; take that one, not every leading space (a line may start with
            # spaces of its own; a line kept as drawn is marked on its own line, TXT_KEPT_LINE, never in the text)
            cur["translation"] = v[1:] if v.startswith(" ") else v
        elif line.startswith("check:"):
            # the line's check value (to_txt's own line; a value never holds a space, so the spaces round it go)
            cur["_field"] = public_field = None
            cur["check"] = line[len("check:"):].strip()
        else:
            # A line that is none of those, right after a translation, is a second line the person typed without its
            # `| ` mark: the .txt has no way to tell it from the end of the block, so it used to vanish and only the
            # first line was written. The block's own lines are not that: a blank line ends the block (every writer
            # puts one between pages), and the writer's note line (TXT_NOTE) follows the translation.
            # The note line is told apart by its own exact shape, not by brackets: a translator may type a line of
            # their own in brackets ("(whisper)"), and taking any bracketed line for the note dropped that line without
            # a word. Such a line is marked like any other unmarked one, so the caller skips the row and says why.
            if public_field == "translation" and line.strip() and not TXT_NOTE.match(line.strip()):
                cur["_unmarked"] = True
            cur["_field"] = None
    for r in rows:
        r.pop("_field", None)
        r["keep"] = bool(r.pop("_keep", False))
        r["unmarked"] = bool(r.pop("_unmarked", False))
    if len(rows) > MAX_ROWS:   # (unreachable from a file: the count above refuses first; kept so the bound is the parser's)
        raise ValueError(f"{what} holds {len(rows)} rows; a script holds at most {MAX_ROWS}")
    return rows


def _norm(value):
    """A cell as the comparison uses it: text, the defusing apostrophe off, and the spaces a spreadsheet pads around a
    value trimmed. A tab or a carriage return at the start is NOT padding: it is a formula start, so it stays until
    _undefuse has seen it. A CR LF inside the text is one break (the writers normalise it, and so does this)."""
    s = _undefuse(value).replace("\r\n", "\n")
    # a spreadsheet pads a NUMBER cell or asks for a text cell's leading zeros, but a comic line's own edge spaces are
    # content: only the padding a spreadsheet adds around an unquoted value is taken (a quoted csv field keeps every
    # character, so this is the csv writer's job already — and a script cell is not a number).
    return s


def read(blob, fmt, what="the script", limits=None, file_bytes=None):
    """The script back in -> [{"page", "balloon", "original", "translation", "check"}], every cell defused back to its
    text. "check" is the row's check value ("" for an empty cell), None when the script has no check column (a .txt: no
    "check:" line in the block); Jobs.script_rows decides what that means.

    A .xlsx / .docx is a zip, so it first passes the script's unpacked total over every entry of its directory
    (`_script_zip`: 5 x limits.max_script_mb, checked before anything is read), then each part it needs is inflated and
    checked against its declared size (`_read_part`) and parsed by `_xml` (UTF-8 only; no DTD, no entity; depth,
    elements and attributes bounded, and the tree it builds), then each cell's text is capped. A .csv / .tsv is read
    row by row and refused as soon as it passes MAX_ROWS rows (`_csv_rows`).
    file_bytes: the cap on the file itself (the server's limits.max_upload_mb, which its body limit already enforces;
    passed here so the module is safe on its own too)."""
    if file_bytes is not None and len(blob) > file_bytes:
        raise ValueError(f"{what} is too big: at most {file_bytes / download.MB:g} MB per file")
    if fmt == "csv":
        table = _csv_rows(blob, what)
    elif fmt == "tsv":
        table = _csv_rows(blob, what, "\t")
    elif fmt == "xlsx":
        table = _xlsx_rows(blob, what, limits)
    elif fmt == "docx":
        table = _docx_rows(blob, what, limits)
    elif fmt == "txt":
        rows = _txt_rows(blob, what)
        return [{"page": _norm(r["page"]), "balloon": r["balloon"],
                 "original": _cell_text(_norm(r["original"])),
                 "translation": _cell_text(_norm(r["translation"])),
                 "check": None if r.get("check") is None else _cell_text(_norm(r["check"])),
                 "unmarked": bool(r.get("unmarked"))} for r in rows]
    else:
        raise ValueError(f"format: {' or '.join(SCRIPT_FORMATS)}")

    # a table: the header names the columns, so a column added or moved is still read correctly
    if not table:
        raise ValueError(f"{what} holds no rows")
    head = [_norm(c).lower() for c in table[0]]
    if "page" not in head or "balloon" not in head or "translation" not in head:
        raise ValueError(f"{what} has no page, balloon and translation columns")
    at_page, at_num = head.index("page"), head.index("balloon")
    at_tr = head.index("translation")
    at_src = head.index("original") if "original" in head else None
    at_check = head.index("check") if "check" in head else None
    out = []
    for row in table[1:]:
        if not any(_norm(c) for c in row):
            continue      # a blank line a spreadsheet leaves at the end
        def at(i):
            return row[i] if i is not None and i < len(row) else ""
        try:
            num = int(_norm(at(at_num)))
        except ValueError:
            raise ValueError(f"{what}: a row's balloon is not a number ({at(at_num) or 'empty'})") from None
        out.append({"page": _norm(at(at_page)), "balloon": num,
                    "original": _cell_text(_norm(at(at_src))),
                    "translation": _cell_text(_norm(at(at_tr))),
                    "check": None if at_check is None else _cell_text(_norm(at(at_check)))})
    if len(out) > MAX_ROWS:
        raise ValueError(f"{what} holds {len(out)} rows; a script holds at most {MAX_ROWS}")
    return out

# SPDX-License-Identifier: AGPL-3.0-only
"""The `ComicInfo.xml` a .cbz carries, so comic readers open a manga project in manga mode.

ComicInfo is the de-facto metadata file comic readers (Komga, Kavita, Tachiyomi/Mihon, YACReader, ComicRack) read from
inside a `.cbz`; `Manga` is the field that tells them which way a project reads. `YesAndRightToLeft` is the value a
right-to-left (Japanese / manga) project needs, `No` the one for a left-to-right project — there is no `Yes` in the
schema's enumeration for this case, and `Yes` (by itself) does not promise the pages turn right to left.

**What is written, and what is not.** Only the four fields the app actually knows: the page count, whether it reads right
to left, the language when the caller has one, and (because the schema wants it) the `ComicInfo` wrapper with its
namespace-free `xmlns:xsi`/`xsi:schemaLocation` pair. **No title, series, writer, publisher, dates, page type, web link,
user name, machine name or path** — a .cbz is a file people share, and anything written here travels with it. The page
count is the number of pictures in the archive, never of anything on disk.

**Byte-identical with the browser.** `web/comicinfo.js`'s `ComicInfo.xml(pageCount, rtl, lang)` produces exactly these
bytes for the same arguments (`tests/test_pdfwrite.mjs` compares the two), so a .cbz built in the page and one built by
the app's server carry the same file. That is why the text is spelled out here character for character instead of going
through ElementTree: an XML library's choice of quotes, attribute order and self-closing form is the library's, not ours,
and the two sides have to agree.
"""
import re

# The ComicInfo 2.0 schema's two attributes (the file is read by tools that check them). Written on the wrapper only.
_HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n'
         '<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
         'xsi:noNamespaceSchemaLocation="ComicInfo.xsd">\n')

# The characters XML 1.0 forbids anywhere in a document (C0 except tab / LF / CR, plus a lone surrogate half). A language
# tag with one is not a language tag; it is dropped rather than escaped, because no escape can make it legal.
_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _text(value):
    """A string safe as XML text and as an attribute value: the five characters that must be escaped are escaped, and
    the characters XML cannot carry at all are dropped (see `_XML_BAD`)."""
    s = _XML_BAD.sub("", "" if value is None else str(value))
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;").replace("'", "&apos;"))


def comicinfo_xml(page_count, rtl, lang=None):
    """The ComicInfo.xml text for a project -> str (UTF-8, no BOM).

    page_count: the number of pictures in the archive (a whole number > 0).
    rtl: the project reads right to left -> `<Manga>YesAndRightToLeft</Manga>`, else `<Manga>No</Manga>`.
    lang: a BCP 47 tag (`ko`, `en`, `ja`, `zh-hant` …) -> `<LanguageISO>`; left out when None or blank.
    ValueError for a page count that is not a whole number > 0, or not an int at all.
    """
    if isinstance(page_count, bool) or not isinstance(page_count, int):
        raise ValueError("page_count: a whole number")
    if page_count <= 0:
        raise ValueError("page_count: more than 0")
    out = [_HEAD,
           f"  <PageCount>{page_count}</PageCount>\n",
           "  <Manga>" + ("YesAndRightToLeft" if rtl else "No") + "</Manga>\n"]
    tag = _text(lang).strip() if lang is not None else ""
    if tag:
        out.append(f"  <LanguageISO>{tag}</LanguageISO>\n")
    out.append("</ComicInfo>\n")
    return "".join(out)

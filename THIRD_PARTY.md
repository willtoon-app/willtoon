# Third-party models, fonts and programs

What the app uses that is not its own code, with the licence each is used under, **as facts**: name, licence as its source
states it, the source address, and when that was read. No row is a legal opinion. Sources of the facts: the licence files
in `fonts/licences/`, the installed packages' own metadata, and the model cards and source pages named below, read on the
dates given. Recheck
before every release: a card or a licence can change.

Willtoon's own code is under the GNU Affero General Public License version 3 only (AGPL-3.0-only: `LICENSE`, `NOTICE`).
Nothing listed here is relicensed by that: each keeps its own licence.

The page in the browser (`web/`) uses **no third-party code and no outside font**: plain JavaScript, the browser's own
WebCrypto, and the fonts below served by the app itself.

## Models (not in this repository; installed into `paths.models`)
| Model (as the app uses it) | Used for | Licence as stated by its source | Source address | Read |
|---|---|---|---|---|
| koharu-layout-highres (mayocream) | 🔎 finding panels, bubbles, text blocks | Apache-2.0; its NOTICE: fine-tuned from RF-DETR Seg 2XL (Apache-2.0 per the rf-detr README: "every RF-DETR-Seg size (Nano through 2XLarge)") | huggingface.co/mayocream/koharu-layout-highres (card, NOTICE); github.com/roboflow/rf-detr | 2026-11-24 |
| ↳ its training data | — | the card says it was trained on the full Manga109 set; Manga109's terms name "academic purposes" and "non-commercial organizations" (Manga109-s is the commercial subset). The weights contain no images | huggingface.co/datasets/mayocream/manga109-segmentation; manga109.org | 2026-11-24 |
| manga-ocr-base (kha-white) | 🔎 reading Japanese | Apache-2.0; trained on Manga109-s | huggingface.co/kha-white/manga-ocr-base | 2026-11-24 |
| PP-OCRv5 mobile det, Korean PP-OCRv5 mobile rec, PP-OCRv6 small rec (PaddlePaddle, ONNX exports) | 🔎 reading Korean and English | Apache-2.0 (licence text kept beside the files: `models/ocr/LICENSE-PaddleOCR.txt`) | huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec; the det and the v6 rec models' addresses are not recorded in this repository | 2026-11-24 |
| East Slavic, Latin and Cyrillic PP-OCRv5 mobile rec (PaddlePaddle, ONNX exports) | 🔎 reading Russian, Polish and Ukrainian | Apache-2.0 (each repository's card; the same licence text: `models/ocr/LICENSE-PaddleOCR.txt`) | huggingface.co/PaddlePaddle/eslav_PP-OCRv5_mobile_rec_onnx, latin_PP-OCRv5_mobile_rec_onnx, cyrillic_PP-OCRv5_mobile_rec_onnx (the exact commits: `tools/models.json`) | 2026-11-28 (East Slavic), 2026-12-17 (Latin, Cyrillic) |
| LaMa-manga (`anime-manga-big-lama.pt`) | 🧽 erasing the old lettering | MIT (`mayocream/lama-manga`), from `dreMaz/AnimeMangaInpainting` (MIT), from LaMa (Apache-2.0) | huggingface.co/mayocream/lama-manga; huggingface.co/dreMaz/AnimeMangaInpainting | 2026-11-24 |
| Qwen4-35B-A3B (GGUF, two builds) | 🔎 the second text finder: finding text outside speech balloons (signs, clothes, screens, sound effects) | apache-2.0, the `general.license` field inside the GGUF file itself (read from the file, 2026-12-07); the card's own licence statement was not read, and `general.repo_url` in that file names `huggingface.co/unsloth` | huggingface.co/unsloth/Qwen4-35B-A3B-GGUF (stock pass: 2 shards, 24.7 GB + 11.5 GB, plus `mmproj-F16.gguf`, 0.9 GB, 37.1 GB in all, sha256-pinned in `tools/models.json`); our faster trimmed copy (shard 1, 10.0 GB; 47.2 GB for both passes) is not published yet; the installer lists the files as optional and does not download them, they are put in `models/qwen4/` by hand | 2026-12-07 |
| Gemma 4 26B-A4B-it (Google) | 🈂 translating; the optional "vlm" reader | Apache-2.0 | huggingface.co/google/gemma-4-26B-A4B-it; ai.google.dev/gemma/docs/gemma_4_license | 2026-11-24 |

Model weights never enter this repository.

## Fonts shipped in `fonts/` (all SIL Open Font License 1.1; full texts in `fonts/licences/`)
| Font | Files | Used as | Copyright line / source address (from its licence file) |
|---|---|---|---|
| GenEi Antique v6 (おたもん) | `GenEiAntiqueNv6-M.ttf` | Japanese default (`ja_antique`) | okoneya.jp/font/ (Reserved Font Name, see `OFL-GenEiAntique.txt`; built on Source Han Sans, © Adobe, Reserved Font Name 'Source'); notes in Japanese: `README-GenEiAntique-ja.txt` |
| Dela Gothic One | `DelaGothicOne-Regular.ttf` | `ja_shout` | Copyright 2020 The Dela Gothic Project Authors, github.com/syakuzen/DelaGothic |
| Reggae One (Fontworks) | `ReggaeOne-Regular.ttf` | `ja_sfx` | Copyright 2020 The Reggae Project Authors, github.com/fontworks-fonts/Reggae |
| Comic Neue | `ComicNeue-{Regular,Bold,Italic,BoldItalic}.ttf` | English default (`en_comic` …) | Copyright 2014 The Comic Neue Project Authors, github.com/crozynski/comicneue |
| Bangers | `Bangers-Regular.ttf` | `en_shout` | Copyright 2010 The Bangers Project Authors, github.com/googlefonts/bangers |
| Gaegu | `Gaegu-{Regular,Bold}.ttf` | `hand`, `hand_bold` (Korean; 2,350 syllables, other lines fall back) | Copyright 2018 The Gaegu Project Authors (no address in the file) |
| Balsamiq Sans | `BalsamiqSans-{Bold,Regular,Italic,BoldItalic}.ttf` | Russian default (`ru_comic` …; every Russian letter) | Copyright 2011 The Balsamiq Sans Project Authors (github.com/balsamiq/balsamiqsans) |
| Russo One | `RussoOne-Regular.ttf` | `ru_shout` | Copyright (c) 2011-2012, Jovanny Lemonad (jovanny.ru), with Reserved Font Name "Russo" |
| Resource Han Rounded CN 0.990.7 (Cyano Hao) | `ResourceHanRoundedCN-Bold.ttf` | Chinese Simplified default (`zhs_round`; all of GB 2312 6,763 / 6,763) | Copyright © 2018—2022 Cyano Hao; Portions © 2014-2021 Adobe (Reserved Font Name 'Source'); github.com/CyanoHao/Resource-Han-Rounded (the font is OFL 1.1, the build code MIT: `OFL-ResourceHanRounded.md`) |
| Resource Han Rounded TW 0.990.7 (Cyano Hao) | `ResourceHanRoundedTW-Bold.ttf` | Chinese Traditional default (`zht_round`; Big5 13,061 / 13,061), Vietnamese default (`vi_comic`) | the same copyright line and licence file |
| LXGW Marker Gothic v1.012 (LXGW) | `LXGWMarkerGothic-Regular.ttf` | `zh_comic` (a marker-pen comic hand, both scripts) | Copyright 2021-2026 The LXGW Marker Gothic Project Authors (github.com/lxgw/LxgwMarkerGothic) |
| Ma Shan Zheng | `MaShanZheng-Regular.ttf` | `zhs_brush` (Simplified sound effects) | Copyright 2018 The Ma Shan Zheng Project Authors (github.com/googlefonts/mashanzheng) |
| Willtoon Signs 1.000, cut from Noto Emoji 3.002 (one colour) | `WilltoonSigns-Bold.ttf` (20,976 bytes) | the picture signs comics use (an anger mark, sweat drops, a sleep sign, faces …: 41), lent to a line whose font lacks them; no font to choose. Changed by us (`tools/signs_font.py`): Bold only, the other signs left out, a sign one em wide and raised to the letters' height, a name of its own | Copyright 2013 Google LLC (no Reserved Font Name); github.com/google/fonts, `ofl/notoemoji`: `OFL-NotoEmoji.txt` |
| Nanum Gothic 3.020 (Sandoll / NHN) | `NanumGothic-{Bold,Regular}.ttf` (2,073,868 / 2,054,744 bytes; SHA-256 `f96298f9…c674` / `76f45ef4…2e31`, full values in `tools/models.json`) | Korean fallback: all 11,172 syllables; stands in for a Korean key whose own font is not installed (Bold for the bold keys, Regular for `soft`) and for a line with a syllable the chosen font lacks | Copyright (c) 2010, NHN Corporation (http://www.nhncorp.com), with Reserved Font Names Nanum, Naver Nanum, NanumGothic … (see `OFL-NanumGothic.txt`); downloaded 2026-11-24 from raw.githubusercontent.com/google/fonts/06bfe0d6…/ofl/nanumgothic/ (upstream github.com/googlefonts/nanumgothic) |

The logo `web/logo.svg` holds letter outlines (no font file): the name from Quicksand Bold (Copyright 2011 The Quicksand Project Authors, SIL Open Font License 1.1, `fonts/licences/OFL-Quicksand.txt`).

## Fonts of the page in `web/uifonts/` (all SIL Open Font License 1.1; the texts beside the files: `web/uifonts/OFL-*`)
The interface's own type (`web/uifonts.css`; the font lists `--sans` / `--head` in `web/style.css`).
Each file is a subset in woff2 of the original named here: the characters the interface needs (Latin; for Korean the
2,479 syllables the font draws, for Japanese JIS level 1 kanji, kana and the page's own characters), cut in two per weight
for Korean and Japanese (`-a` = what the interface writes, `-b` = the rest, loaded only when a page shows one of its
characters). Outlines, metrics and the copyright / licence records are unchanged. Two copyright lines reserve the font's
name, and OFL 1.1 condition 3 keeps a changed copy from using it, so those files carry another name inside (name table):
Quicksand → "Willtoon Round", Nanum Square Round → "Willtoon Hangul", Resource Han Rounded → "Willtoon Hanzi" (its licence
reserves the name "Source"). The Chinese faces are cut in three per weight: `-a` = what the page itself writes in that
language, `-b` / `-c` = the everyday characters in two halves (GB 2312 levels 1 / 2; Big5 level 1, two halves).

| Font (CSS family) | Files | Copyright line (from the font / its licence file) | Original, as downloaded 2026-11-28 |
|---|---|---|---|
| Nunito 3.602 (Willtoon Sans) | `willtoon-sans.woff2`, `willtoon-sans-italic.woff2` (weights 400–700) | Copyright 2014 The Nunito Project Authors (github.com/googlefonts/nunito) | github.com/google/fonts `ofl/nunito/` at commit 50268007…, `Nunito[wght].ttf` (SHA-256 `bb55a5ca…5207`), `Nunito-Italic[wght].ttf` (`b520cc87…29c8`) |
| Quicksand 3.006, Bold (Willtoon Round; inside: "Willtoon Round") | `willtoon-round-700.woff2` (headings) | Copyright 2011 The Quicksand Project Authors (github.com/andrew-paglinawan/QuicksandFamily), with Reserved Font Name "Quicksand" | github.com/google/fonts `ofl/quicksand/` at commit 50268007…, `Quicksand[wght].ttf` (`39c9b642…e1cc`), instanced at 700 |
| Nanum Square Round 1.000 (Willtoon KO; inside: "Willtoon Hangul") | `willtoon-ko-{400,700,800}-{a,b}.woff2` (Regular → 400, Bold → 500, ExtraBold → 600–900) | Copyright (c) 2010, NAVER Corporation, with Reserved Font Names Nanum, … NanumSquareRound, … (full list in `OFL-NanumSquareRound.txt`); font file: Copyright ⓒ 2017 NAVER Corporation, designed by Sandoll Communications | hangeul.naver.com/font, archive `nanum-square-round.zip` (`7ebb5ef7…d6aa`); the licence text from the page that site links as the full licence (help.naver.com/service/30016/contents/18088) |
| M PLUS Rounded 1c 1.060 (Willtoon JA) | `willtoon-ja-{400,500,700}-{a,b}.woff2` (700 also for 600–900) | Copyright 2016 The Rounded M+ Project Authors (font files); licence file: Copyright 2021 The M+ FONTS Project Authors (github.com/coz-m/MPLUS_FONTS) | github.com/google/fonts `ofl/mplusrounded1c/` at commit 50268007…, `MPLUSRounded1c-{Regular,Medium,Bold}.ttf` (`fd003ca2…d882`, `8c4bf1b2…972d`, `c698330e…a890`); licence text from github.com/coz-m/MPLUS_FONTS at eb604901… (the Google Fonts folder holds none) |
| Nunito 3.602, Cyrillic (Willtoon Sans; ExtraBold for headings as Willtoon Round) | `willtoon-sans-cyr.woff2`, `willtoon-sans-cyr-italic.woff2` (weights 400–700), `willtoon-round-cyr-800.woff2` (headings: Quicksand has no Cyrillic) | Copyright 2014 The Nunito Project Authors (github.com/googlefonts/nunito) | the same Nunito files as above |
| Resource Han Rounded 0.990, CN and TW (Willtoon ZHS / Willtoon ZHT; inside: "Willtoon Hanzi") | `willtoon-zh-hans-{400,500,700}-{a,b,c}.woff2`, `willtoon-zh-hant-{400,500,700}-{a,b,c}.woff2` (Regular → 400, Medium → 500, Bold → 700, also for 600–900) | Copyright © 2018—2022 Cyano Hao; Portions © 2014-2021 Adobe (http://www.adobe.com/), with Reserved Font Name 'Source' (licence file `OFL-ResourceHanRounded.md`: the fonts under SIL OFL 1.1) | github.com/CyanoHao/Resource-Han-Rounded release v0.990, `RHR-CN-0.990.7z` (SHA-256 `e7005f7b…9dc7`), `RHR-TW-0.990.7z` (`44cdea2d…bc36`); `LICENSE.md` from the same repo (`826ce32a…7968`) |

Licence files read 2026-11-24. Fonts of the machine the app also offers when they are installed (not shipped here): Nanum Square Round / Barun Gothic / Square / Myeongjo (OFL), Noto Sans / Serif CJK (OFL),
IPAex (IPA Font License), Lato, Comfortaa, Fira Sans Condensed, Noto Serif (OFL). A published build must ship every font
it offers.

## The pictures in `docs/img/`
The README's pictures show pages of Willtoon's own comic, in the Korean original and in English, translated and lettered
with Willtoon, and the app's Edit mode with one of them. The comic is our own work, all rights reserved; its pages are not
under AGPL-3.0 or any other licence and are included only as pictures of this app. No licence text goes with them (there is
none to give). Their record is `docs/img/meta.json`.

## The pictures in `web/why/`
The small pictures of the "Why Willtoon?" window show pages of Willtoon's own comic. They are our own work, all rights
reserved; they are not under AGPL-3.0 or any other licence and are included only as pictures of this app. No licence
text goes with them (there is none to give).

## The pictures in `web/howto/img/`
The pictures of the How to use page show the app with a page of a Japanese comic in the public domain, translated and
relettered with Willtoon (the picture changed only where text was replaced). Published in 1926 by 東京朝日新聞社; its
authors died in 1965 and 1967, so its term has ended in Japan (2017), in the United States (2021) and in Korea. Source of
the scan: the National Diet Library of Japan, https://dl.ndl.go.jp/pid/1717943. That page is not covered by this
repository's licence.

## Code from other projects
The pipeline is a port of the 📖 Manga tab of the author's own earlier project (same author, no third-party licence),
which was written against the models above. Every source file of this repository was searched on 2026-11-24 (heads
read, whole tree searched) for other projects' names, "ported / adapted / copied from", addresses and licence lines,
and the page (`web/`) for bundled
libraries (minified files, licence banners, source maps, imports of packages): the page and the agent bridge (`mcp/`) contain no library and no other project's file. Three places follow
another project's published code; nothing else in this repository comes from another project. All three are under the
Apache License 2.0, whose text is in `LICENSES/Apache-2.0.txt`.

| Where | What follows the other project | From (licence as its source states it, read 2026-11-24) | The term that lets it be part of an AGPL-3.0-only work |
|---|---|---|---|
| `transapp/worker/ocr.py`, `MangaOCR.__call__` | manga-ocr's input preparation (grey, then RGB, through the ViT image processor) and its four-step text post-processing (whitespace removed, `…` to `...`, runs of `・` / `.` to dots, `jaconv.h2z(ascii=True, digit=True)`); the file says "same pre/post-processing as its package" | manga-ocr (kha-white), github.com/kha-white/manga-ocr: Apache License 2.0 (its `LICENSE`) | Apache-2.0 §4: derivative works may be redistributed under other terms if the recipients get a copy of the Apache licence, changed files say so and its notices are kept. FSF licence list (gnu.org/licenses/license-list.html): Apache 2.0 is "compatible with version 3 of the GNU GPL"; the AGPLv3's terms "effectively consist of the terms of GPLv3" plus its §13 |
| `transapp/worker/paddle_ocr.py`: `_box_score`, the post-process in `PaddleReader.find_lines`, the class list in `PaddleReader.__init__` | PaddleOCR's DB post-process (`box_score_fast`: mean probability inside a box; threshold, contours, minimum-area rectangle, "unclip" by area × ratio / perimeter) and its CTC class list (`use_space_char`), written again with OpenCV and NumPy | PaddleOCR (PaddlePaddle), github.com/PaddlePaddle/PaddleOCR: Apache License 2.0, "Copyright (c) 2016 PaddlePaddle Authors" (the same text beside the models: `models/ocr/LICENSE-PaddleOCR.txt`) | as above |
| `transapp/worker/inpaint.py`, class `Lama` | only the way a TorchScript LaMa is called (picture padded to a multiple of 8, values in 0 … 1, `model(image, mask)`); no line of IOPaint's was found | IOPaint (Sanster), github.com/Sanster/IOPaint: Apache License 2.0 | as above |

Written from documents, not from code: the MCP transport (the MCP specification), and the formats named by RFC 3986, RFC 4180, RFC 9110 and
Crockford's base32 alphabet.

## Dependencies (installed, not copied)
Not in this repository and not relicensed by it: each is installed by pip, npm or apt, and keeps
its own licence. "Licence as stated" = the installed package's own metadata (read 2026-11-24 from the versions named: the
app's Python environment); a package
not installed on the author's PC: its public licence page, named. The last column quotes the term of that licence, or the
FSF licence list (gnu.org/licenses/license-list.html, read 2026-11-24), on use together with GPLv3 / AGPLv3 code. No row
is a legal opinion.

| Package (version read) | Licence as stated | Installed by · used for | Use together with an AGPL-3.0 work |
|---|---|---|---|
| torch 2.14.1, torchvision 0.29.1 | torch: Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND MIT; torchvision: BSD | `tools/install.py` · every model | FSF list: Apache 2.0, the modified (3-clause) and FreeBSD (2-clause) BSD, Boost and Expat licences are compatible with GPLv3 |
| transformers 5.20.1, huggingface-hub 2.2.0, safetensors 0.8.0, tokenizers 0.23.3, sentencepiece 0.2.2 | Apache 2.0 (sentencepiece: Apache-2.0) | the same · manga-ocr's model; safetensors loads the layout model | Apache 2.0: compatible with GPLv3 (FSF list) |
| rfdetr 1.7.0 | Apache License 2.0 | the same · the layout model. Install plain `rfdetr`, never `rfdetr[plus]` (another licence) | the same |
| supervision 0.28.0 | MIT | the same · needed by rfdetr | Expat ("MIT"): compatible with the GPL (FSF list) |
| onnxruntime 1.32.0 | MIT License | the same · the PaddleOCR readers | the same |
| opencv-python-headless 5.1.0.95 | Apache 2.0; the libraries built into the wheel: its `LICENSE-3RD-PARTY.txt` (not re-read) | the same · picture work | Apache 2.0 (FSF list) |
| Pillow 12.3.0 (with libraqm, HarfBuzz, FriBidi) | MIT-CMU; libraqm MIT, HarfBuzz MIT, FriBidi LGPL-2.1 (the bundled ones as their projects state them, not re-read) | `requirements.txt`, the same · pictures, lettering (vertical Japanese needs raqm) | MIT-CMU is not a separate entry of the FSF list page read; LGPLv2.1: "compatible with GPLv2 and GPLv3" (FSF list) |
| psd-tools 1.27.0 (with attrs, read 26.1.0) | MIT (License-Expression in its metadata, read 2026-11-30); attrs: MIT | `requirements.txt`, the same · the flattened picture of a Photoshop PSD / PSB upload, read in the decode process (`transapp/pageimport.py`) | Expat ("MIT"): compatible with the GPL (FSF list) |
| NumPy 2.5.2 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | the same | modified BSD, Expat, zlib, CC0: compatible with the GPL (FSF list); 0BSD is not on the list page read |
| fugashi 1.5.2, unidic-lite 1.0.8 | fugashi: MIT AND BSD-3-Clause (with MeCab's licence file); unidic-lite: MIT (classifier), its dictionary under the UniDic Consortium's BSD-style licence (`LICENSE.unidic`) | the same · phrase breaks for Japanese lettering | Expat, modified BSD (FSF list) |
| jaconv 0.5.0, fontTools 4.68.0, PyYAML 6.0.3 | MIT | the same | Expat (FSF list) |
| aiohttp 3.14.5 | Apache-2.0 AND MIT | `requirements.txt`, the same · the local server | Apache 2.0, Expat (FSF list) |
| PhotoshopAPI 0.9.1 | its `METADATA` says `License: BSD-3-Clause`; its `LICENSE` reads "BSD 3-Clause License / Copyright (c) 2024, Emil Dohne" (installed package, read 2026-11-30); home page https://photoshopapi.readthedocs.org/, source https://github.com/EmilDohne/PhotoshopAPI | pip, pinned in `requirements.txt` and `tools/install.py` (APP_PIP; checked by the doctor) · writes the layered PSD / PSB of the professional export (`transapp/psdout.py`) | BSD-3-Clause (FSF list) |
| psd-tools 1.27.0 | its `METADATA` says `License-Expression: MIT`; its `LICENSE` begins "Copyright (c) 2019 Kota Yamaguchi" with the MIT permission text (installed package, read 2026-11-30) | pip, pinned in `requirements.txt` and `tools/install.py` (APP_PIP; checked by the doctor) · encodes the merged composite section PhotoshopAPI leaves empty (`transapp/psdout.py`), and reads every written file back in the tests | Expat (FSF list) |

Programs the app starts as separate programs (not imported, not in this repository):

| Program (version read) | Licence as stated | Installed by · used for | Use together with an AGPL-3.0 work |
|---|---|---|---|
| llama.cpp (`llama-server`, build b9553) | MIT, "Copyright (c) 2023-2026 The ggml authors" (github.com/ggml-org/llama.cpp `LICENSE`) | `tools/install.py` (release archives) · the translator model, over HTTP | Expat (FSF list) |
| poppler-utils (`pdftoppm`, `pdfinfo`) | "GPL-2 or GPL-3" (Debian's copyright file of the package on the author's PC) | the user's system · PDF uploads (`transapp/download.py`) | started as a program; under its GPL-3 option, AGPLv3 §13 lets a covered work be combined with GPLv3 work |
| libarchive-c 5.3 | its `METADATA` says `License: CC0`, and its licence file is one line: the address of CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/). Home page: https://github.com/Changaco/python-libarchive-c (installed package metadata, read 2026-11-30) | `requirements.txt`, `tools/install.py` · reads .rar / .cbr and .7z / .cb7 uploads and links through libarchive (`transapp/download.py`) | CC0 1.0 is the public-domain dedication (FSF list: "CC0" is a free licence) |
| libarchive 3.6.0 (`libarchive.so.13`, Debian package `libarchive13 3.6.0-1ubuntu1.7`) | Debian's `copyright` of the package: `License: BSD-2-clause`, source https://www.libarchive.org/ (read at `/usr/share/doc/libarchive13/copyright`, 2026-11-30) | the user's system; the library the app loads through libarchive-c · RAR4, RAR5 and 7z reading | BSD-2-Clause (FSF list) |
| Playwright 1.55.0 (Chromium) | Apache-2.0 (its `package.json`) | optional, the user's npm · the page tests | Apache 2.0 (FSF list) |
| Node.js | its `LICENSE`: "Copyright Node.js contributors … Permission is hereby granted, free of charge" (MIT form) | the user's system · the agent bridge, tests | Expat (FSF list) |

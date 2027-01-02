# Contract: data formats, worker commands, HTTP API

Every module is built against this file. Change it first, then the code.

## 1. Words
- **project** (= job): one set of pages translated from `src` to `dst` (`en` / `ja` / `ko`, `src != dst`).
- **page**: one picture; its name is the file's base name (`001`, `002`, …). A page's bytes may be **PNG, JPEG (an MPO —
  a camera's multi-picture JPEG — is a JPEG: its first picture), WEBP, BMP, GIF or AVIF**, whatever its file name says, and nothing else: a
  picture outside these is refused as "not a picture file", before it is decoded (`transapp/pageformats.py`). The same list
  holds for every way a page comes in — an upload, a zip, a direct link to a file — and for the worker's own reading of
  it. A drawing layer (`draw/001.<layer>.png`) is a PNG only.
- **block**: one text box the layout model found. **unit** (a "line" in the page): what gets one translation = a bubble with its
  blocks, or a caption / sound effect outside bubbles. Units are numbered from 1 in the **source language's** reading order.
- **keep original**: the unit is not erased and not lettered.

## 2. Data root
```
<data>/users/<user>/                       user = "local"
  favorites.json   {"projects": {"<id>": <time starred>}}
  orders.json      {"projects": ["<id>", …]}            own order, top first
  settings.json    {"targets": {"en": {...}, … "zh-hant": {...}}, "sources": {...}, "form": {...}}   (§6)
  projects/<id>/
    job.json
    src/001.jpg …        pages as given (reading order = name order); a scroll strip: the pieces it was cut into
    src_orig/…           only for a scroll strip: the pictures as they were given (moved here by the cut)
    src_cut/…            only while a strip is cut: the pieces being written (src/ is not touched until the cut is
                         recorded in job.json `strip_cut`; then src/ → src_orig/ and src_cut/ → src/ by renames, which the
                         next run completes after a stop; a src_cut/ of a cut not recorded is removed and the strip cut again)
    layout/001.json      what `detect` found (with the text finder: its finds merged in, and `finder`: "fast" | "stock" | "app")
    finder/001.json      🔍 the text finder's page log (§4): {seconds, used, found, added, dropped_big} or {note} (read the usual way); `cut`: balloons the reader found as one and the finder's words showed to be two or more (`qwen_merge.cut_joined`, also a part that was cut before and still holds two texts; each part's `bubbles` entry names another: `pair`, in a chain of three and more also all the others: `chain`); `boxed`: pieces that got their drawn box (§4); `boxed_error`: the class of the error that search ended with (the page stays as it was found, the app's log says it); `drawn`, `drawn_error`: the same for shapes that were drawings, no balloons (`worker/drawn_shape.py`); `through`, `through_error`: the same for pieces that got the see-through balloon they stand in (`worker/see_through.py`, §4); `bare`, `bare_error`: the same for pieces whose balloon has no outline (`worker/bare_shape.py`, §4)
    masks/001_text.png   label image (mode I): pixel value = block id, 0 = none
    masks/001_bubbles.png  label image (L): pixel value = bubble index + 1
    trans/001.json       the translation per unit
    clean/001.png        the page with the source lettering erased
    clean/001.json       the erase report: source ink left per erased piece (§2.5)
    out/001.png          the finished page;  out/001_fit.json = the lettering report
    out/001_facts.json   🤖 the source lettering's facts per line (§2.4a)
    out/001_left.json    🔎 the leftover check's answer (§5 `GET …/pages/{page}/left`)
    draw/001.json        🎨 the page's drawing (§2.6)
    draw/001.mul.png     its layers `mul`, `top`, `frames` (`001.top.png`, `001.frames.png`): 8-bit RGBA PNG, the size of
                         out/001.png, at most 24 MB each; only the layers that exist
    hist/001.json        ↶ ↷ the page's undo / redo history: its index (§2.7)
    hist/001/…           the snapshots of its steps and of its base (§2.7)
```
`<id>` = `YYYYMMDD-HHMMSS_<slug>`; it matches `[\w.\-]+` (letters of any script, digits, `_`, `-`, `.`) and is at most
200 bytes in UTF-8 (Hangul, kana and Han are three bytes each; a longer id is no project's, so a route answers 404 like an
unknown id and nothing touches the disk).
`draw/` is written only by the server's drawing routes and by a step of the page history (§5, `transapp/draw.py`,
`transapp/history.py`); no worker stage and no run reads, changes or removes it (a redo leaves it as it is; deleting
the project removes it with the folder). `headless.Session` (§8) leaves it out of `files()` and of its detail. A folder
written by an earlier version may still hold `draw/prev/…` (a one-level undo copy that is no longer kept): it is removed
at that page's next drawing change.

### 2.1 job.json
```json
{"id": "...", "title": "...", "urls": ["https://…"], "uploads": ["a.zip"],
 "options": {"src": "ja", "dst": "ko",
             "rtl": true,                // the pages read right to left: the order of the pieces and the reader's starting
                                         // direction (default: settings sources[src].rtl, else SOURCES[src].page_rtl)
             "strip": false,             // the pictures are one scroll strip (webtoon). Given true / false, or left out: then
                                         // true when SOURCES[src].strip_ratio > 0 and the median picture is taller than that
                                         // x its width. Always a bool once the pictures are there. true = the pictures are
                                         // joined in name order and cut again at the plain gaps between panels (strips.py)
                                         // before reading, and the pieces of every page are ordered top to bottom.
                                         // The cut runs in a process of its own (strip_cut.py: this Python, isolated, the
                                         // app's child environment) with at most limits.strip_cut_mb of memory (default
                                         // 1536) and limits.strip_cut_seconds (default 300), one cut at a time; past either
                                         // the project fails with "the strip was too large to cut into pages; split the
                                         // project or send it as pages" / "cutting the strip into pages took longer than
                                         // <n> seconds; split the project or send it as pages", its pictures unchanged.
                                         // A strip is at most limits.max_strip_width wide (default 3000), and each picture
                                         // stays within limits.max_page_mp also once scaled to the strip's width (checked
                                         // from the headers before anything is decoded): a guess takes such pictures as
                                         // pages; true for them is refused at create (§5, POST /api/projects), or, for
                                         // pictures behind links, fails the project with the same sentence
             "font": "round",            // a key of langs.TARGETS[dst].fonts
             "direction": "auto",        // one of TARGETS[dst].directions (default: the target's first, so "auto" for ja /
                                         // zh-hans / zh-hant, "horizontal" for the rest); a direction the target does not
                                         // letter is refused. ja "auto" | "vertical" | "horizontal"; zh-hant "auto" |
                                         // "vertical" | "horizontal"; zh-hans "auto" | "horizontal" | "vertical"; every
                                         // other target "horizontal" only
             "size": 1.0,                // project letter size, x the automatic size (0.6 … 1.6)
             "caps": false,              // letter in capitals (en, es, pt, de: the profile's own default; a user may flip it)
             "honorifics": "drop",       // "drop" | "keep" (en, es, pt, de, ru: the targets written in Latin or Cyrillic
                                         // letters; a target without the option refuses a value)
             "sfx": false,               // also translate sound effects
             "picture": true,            // show the translator each page picture
             "skip_plain": false,        // 👀 leave the pages with no art or no text out of the reading, erasing and
                                         // lettering, and keep them as they were in the output (a cover stays a cover):
                                         // every page is judged at the run's start (transapp/looks.py, CPU, no model) and
                                         // the ones judged "blank" or "text" are left out. "blank" is a page of one colour
                                         // with nothing drawn on it; "text" is a page of type with no drawn area — a page
                                         // with a picture or an illustration strip on it is never either one, however much
                                         // type it also holds. Default false: a professional's
                                         // file must not lose a page by itself. A page the check cannot read is never left
                                         // out. The run goes on either way; nothing is refused
             "finder": true,             // 🔍 the text finder: after the reading, a vision model (Qwen4, worker/finder.py)
                                         // finds every piece of text on the page, also outside balloons (signs, clothes,
                                         // screens, sound effects); its finds replace the blocks they overlap
                                         // (worker/qwen_merge.py). Default true (settings form.finder), the same in every
                                         // build; config.toml [finder] on = false turns it off on a machine. Without its model
                                         // files the pages are read the usual way and job.json says `finder_missing: true`.
                                         // A project made before the option has none: off. While it runs, the translator
                                         // model is started with -c finder.translator_ctx (16384)
             "art_text": "all",          // 🖼 text on the artwork (transapp/art_text.py): "all" = translate everything (the
                                         // lettering drawn on the art is lettered again, transapp/art_plan.py) | "narration"
                                         // = speech bubbles and narration only: balloons, boxed captions and pieces off a
                                         // balloon on a plain ground (layout unit `ground`: "plain", worker/ground.py) are
                                         // translated; every other piece off a balloon (`ground`: "art", and every kind
                                         // "sfx") starts kept as drawn (not erased, not lettered; its translation is still
                                         // made, so a person can untick keep). A text box a person added and a piece with
                                         // no `ground` are translated. Default "all" (settings form.art_text); any other
                                         // value is refused ("art_text: …"). A project made before the option has none: "all"
             "model": "",                // translator model key ("" = the configured one)
             "ocr": "",                  // OCR engine ("" = the first installed of SOURCES[src].ocr)
             "first": 20,                // only the first so many pages of the files (1 … 5000; transapp/download.py First): the
                                         // rest is counted and left out, never an error. In the order the whole files would
                                         // have given; a strip: its first pieces. None: a file of more pages than allowed is
                                         // refused whole. limits.max_pages stays a wall either way
             "first_out": 117},          // only with `first`: the pages of files that were not even sent (0 … 99999)
 "reader": {"rtl": true, "strip": false},   // the reader's direction and strip view (start from options.rtl / options.strip; the user may change them)
 "other_lang": {"found": "ja", "src": "ko"},  // 🈯 only while the project rests (`state` "awaiting") with the question on its page language
                                         // (transapp/page_lang.py): the speech balloons of its first pages clearly hold another
                                         // language's letters than the chosen one's, and not one of them the chosen one's. Nothing
                                         // was erased or translated yet, and nothing runs until it is answered (/resume {src})
 "lang_off": true,                      // only after a first reading that was killed while it looked for that: the next run reads
                                         // without the look, and the project is not asked
 "lang_answer": "ja",                    // the answer: the project is never asked again. Another language than the start's: what
                                         // was read in that one is read again from the first page; every option, hidden page,
                                         // title and note stays, the reading direction follows unless a person had turned it
 "signs": {"left": 3, "of": 8, "pages": ["006", "007", "008"], "wait": "…"},   // 🖌 the second round (transapp/signs_later.py; [features] art_plan): the run letters every
                                         // page with the app's plain letters and ends (`state` "done"); then the lines on the artwork are
                                         // planned (art_plan.py) and each of the `of` pages is lettered once more, `left` still to come (`pages`: their names).
                                         // Left out when nothing is to come. `wait` = why it waits for the graphics card, if it does. The
                                         // project is a finished one meanwhile (read, edited, exported); a line a person or an agent
                                         // changed since stays as it is, no step joins the history. A run of any project goes first; /stop
                                         // ends it (`state` "stopped"), /resume goes on. In job.json: {of, pages: {page: {line: mark}}, past?: {page: [mark]}}:
                                         // `past` = noted lines a person had changed when their turn came; one that is the noted one
                                         // again (↶, its old words) is noted again
 "caption_look": {"dst": "en", "face": "sans_bold", "weight": 3, "italic": false, "upper": false},   // the one look of the
                                         // project's captions (told text on the page's paper beside the panels; [art_plan] captions): taken
                                         // from one caption the translator model planned, then every caption is lettered in it by rule
                                         // (worker/caption.py: its own ink colour, the page's caption size, level lines, inside the free
                                         // paper round it; trans line `art.with` "rule", `rounds` 0). A number of the page that is
                                         // erased with the caption takes no room there; a printed one keeps its place, and the caption stands
                                         // beside, below or above it. One that does not fit is planned like any other line; when no planned
                                         // lettering is good enough either (`art.got` "app"), the letterer tries the rule again. A caption it has
                                         // to letter itself (far too many words, a size, a direction or a frame a person set) has the look's
                                         // font, capitals and ink there, and no edge; a font a person chose, and this app's letters chosen for
                                         // a line, stay. Another `dst` asks again
 "work": {"pct": 35, "readable": false},   // the app on your own PC (transapp/work_left.py): how much of the project's whole work is done,
                                         // the second round included, as one number: seconds worked ÷ (worked + still to come), with the seconds
                                         // this PC takes (measured, kept in pace.json beside the settings). It never goes back while the work
                                         // goes on (pages added begin it anew), is 99 at most while anything is left and 100 when nothing is.
                                         // `readable` = every shown page is lettered. In the list and the live "project" event too; left out for a
                                         // project that rests and was never counted. In job.json: {s, pct, n}. The hosted service sends none:
                                         // its page works out the same two fields from the clear status, in memory only (web/work_cloud.js)
 "looks": {"verdict": "comic", "pages": {"1": "comic", "2": "text", "3": "blank"}, "sampled": [1, 2, 3],
           "skipped": [], "skip": false, "kept": 0, "n": 3},   // 👀 the comic check (transapp/looks.py), written before the
                                        // reading and never a reason to stop: `verdict` is "document" when most judged pages
                                        // read "text" (`"unknown"` when no page could be judged); `pages` = {page: "comic" |
                                        // "text" | "blank" | "unknown"} for 1-based page numbers; `sampled` = the pages the
                                        // verdict was taken from (at most 8, spread over the project; with skip_plain on,
                                        // every page is judged); `skipped` = the pages skip_plain left out of the reading,
                                        // erasing and lettering (empty when it is off); `kept` = how many of those were
                                        // written into the output as they came in; `n` = the project's pages when it was
                                        // judged. `measures` per sampled page (the numbers behind the kind) is in the
                                        // file too. It is a fact for the page to warn about: no page is refused
 "decode": {"process": true, "mb": 2048, "seconds": 1800},   // the master files, see §2.1a: `limits.import_mb` /
                                         // `limits.import_seconds`; recorded on the project whose pages were decoded
 "strip_cut": {"from": 14, "pieces": 9, "width": 690, "height": 21800, "forced": 0},   // only after a strip was cut: pictures
                                         // given, pieces made, the strip's size in px, cuts made where no plain gap was found.
                                         // Written as soon as the pieces are in src_cut/, before they are put in place (§2).
                                         // Its presence = the cut is done (never done twice)
 "first": {"n": 20, "of": 137},          // only when options.first left pages out: the first n of so many (first_out among
                                         // them). After a strip's cut both count its pieces, and `files` [n, of] is the count
                                         // before the cut. The project's page says it ("First 20 of 137 pages")
 "state": "queued", "progress": {"step": 3, "of": 12}, "note": "", "error": "",
 "created": 0.0, "updated": 0.0, "run_started": 0.0, "finished": 0.0,
 "timings": {"download": 0, "read": 0, "erase": 0, "translate": 0, "letter": 0, "total": 0},
 "glossary": {"<name in src>": "<name in dst>"},
 "names": {"v": 1, "set": {"<name in src>": {"tr": "<name in dst>", "by": "user" | "agent", "t": 0.0}},
           "off": ["<name in src>"], "later": [{"src", "from", "to", "by", "t"}]},
 "redo": [{"page": "003", "what": "translate" | "read" | "line" | "letter"}],
 "hidden": ["001", "014"]}              // 🙈 the pages the person hid (§5 …/pages/{page}/hide): in page order, each once,
                                        // only pages of src/; absent or [] = none. A hidden page keeps its files and stays
                                        // in the detail (`hidden: true`), but the run, every export and every reading list
                                        // leave it out (`Jobs.visible_pages`)
```
**`names`** (optional: absent in a project nobody changed a name in): the proper nouns a person set or took off in the
proper nouns list (`transapp/names.py`; the layer over `glossary`). Always: each `set` entry is in `glossary` with its `tr`; no `off`
entry is in `glossary`. The translator model never changes a `set` entry nor brings back an `off` one; `set` entries
are sent to it first and are not judged by the glossary rule. `later` = readings changed while the project ran: the
pages translated before still write `from`; one item per source and old reading, `to` = the reading in force (the caller
updates those pages, then names the source in `done`, §5 `POST …/edits`). A source and a reading: 1 … 40 characters on
one line; at most 200 `set` and 200 `off`. **One spelling per name:** a source that differs from one already in the list
only in capitals or spaces is refused with `"names: this name is in the list already in another spelling (capitals or
spaces): change that one"`. A person's reading for a spelling the model's `glossary` holds in other spellings replaces
those spellings (`null` takes them off too), and the model does not bring a second spelling of a name the list holds.

**`redo` `"letter"`:** the page's lines were changed by a multi-page edit (§5 `POST …/edits`) and the page is not lettered
again yet: no model work; the run's 🔤 stage takes it (never a model step).

**`hidden`:** a hidden page is skipped by every stage of the run (it gets no out picture; a page hidden before the run
is never read or translated) and is in no export: the `.cbz`, the script (and its import: its rows are skipped, "the
page is hidden"), the cleaned pages, the layered PSDs (one page: 404 "page … is hidden"). A multi-page edit (§5
`POST …/edits`) leaves its lines as they are (`skipped` `why` `page_hidden`); the page's own edit, drawing and
history routes still take it by name; a 🈂 / 🔎 redo leaves it as it is (§5 `POST …/redo`). The comic check's record
(`looks`) counts every page and a hide never rewrites it. `GET /api/projects` counts only shown pages (`n_pages`,
`n_done`; `n_hidden` beside them), so a hidden page never keeps a project from being finished. Shown again, a page that
was never lettered is lettered by the next ▶ Continue.

**Who translates** (`transapp/who.py`; switches in config.toml `[agent]`, `/api/info` `features.who` =
`{modes: ["app", "agent", "me", "mix"], finish_rest, style_note, letter_when}`):
- `options.who` = the start choice `"app"` (this app, the default) \| `"agent"` (the person's own AI agent, through the
  bridge, `docs/MCP.md`) \| `"me"` (the person types) \| `"mix"` (chosen page by page); `options.style_note` = the
  project's note for whoever translates (at most 2000 characters; sent to the agent with the proper nouns and to this
  app's translator in every request, §7). Both are written only when not the default (a project without them is `"app"`
  with no note).
- `who_pages` = `{page: "app" | "agent" | "me"}`: a page's own choice over `options.who` (a `"mix"` page not in it is
  undecided). The run translates and letters only ⚙ (`app`) pages; a 🤖 / ✍ page gets blank lines and its cleaned
  picture as its lettering, then waits; an undecided page is read and erased only.
- `awaiting` = `{agent: {pages, pages_done, lines, filled, lettered}, me: {…}, choose: n}` while pages wait (absent in a
  project that never waited); `note` is `await_choose` (undecided pages, it wins), `await_agent`, `await_me` or
  `await_both`. A line counts when it has source text and is not kept as drawn; `filled` = it has a translation;
  `lettered` = its page shows it (and, on a 🤖 page, it carries the agent's lettering or this app's accepted for it).
  When every waiting page is filled and lettered the project is `done` by itself.
- The detail (`GET /api/projects/{id}`) gives each page `who` and, on a 🤖 / ✍ page, `lines` = `{of, filled, lettered}`.

States: `queued`, `downloading`, `waiting` (for the graphics card), `reading`, `erasing`, `translating`, `lettering`, `done`,
`failed`, `stopped`, `awaiting` (pages wait for the person's agent or the person, or for their choice: not active, no ▶
Continue). Active = the first seven.

### 2.1a Imports
Pages of every kind are stored as PNG / JPEG only (`src/` holds what came in, `src_cut/` a strip's pieces, and the
reading works on PNG pages written by `pageimport.py` when the source needed it). A **PDF** page is rendered at its own
resolution: a scanned page at the resolution of its scan, a drawn (vector) page at 300 dpi, never under 2000 px on the
long side and never over `limits.max_page_mp`, on the PDF's CropBox. Nothing is refused before the first render from an
estimate of what the pages might weigh: the pages are rendered in order and their REAL written bytes are the cap. A page
over `limits.max_page_mb` is rendered again at a lower dpi until its own PNG fits (never under 60 dpi, at most four
lowerings), and refused only if it cannot fit even then; a file that cannot fit under `limits.max_unpacked_mb` is stopped
from the pages already written (after 5 pages) by projecting the rest at the lowest bytes a pixel of the last few pages,
refusing only when that is clearly over (1.25×), and the sentence names the measured size and a part of the file that
fits. A file that is not refused early and reaches the cap stops there, with the sentence saying what was really written,
the page it stopped at and a part that fits. A **TIFF** brings every page it holds, in their
order (1-bit fax / Group 4, 8 or 16-bit, grey, RGB, CMYK, LZW / ZIP / Group 4). A **Photoshop** file (PSD / PSB) is read
as its flattened picture: it needs "Maximize Compatibility" on when it is saved, and one saved without it is refused
with a sentence that says so (the layers are not put together again on the server). Colours: CMYK, wide-gamut RGB and
grey pictures with an ICC profile are converted through it to sRGB; 16-bit samples become 8-bit; transparency goes on
white; a phone photo's EXIF turn is applied. A plain PNG / JPEG is kept byte for byte.

PDF / TIFF / PSD pages and page pictures that cannot stay as they are (CMYK, 16-bit, an ICC profile other than sRGB,
transparency, an EXIF turn) are decoded in a **separate process** with `limits.import_mb` (default 2048, address space)
and `limits.import_seconds` (default 1800) for one upload or one link; past either the upload is refused with a plain
sentence and nothing is written. One decode runs at a time. The pictures a run sends the translator model (a page's
picture with its translation request, the reading step's crops of its text blocks) are made in that process too, from the
page as it is stored. A **locked PDF** (a password, or copy / print protection) is
refused: "save it without the protection first". No file is ever sent anywhere to be decoded; no layer is rebuilt.

### 2.2 layout/<page>.json (written by `detect`)
```json
{"page": "001", "w": 1414, "h": 2000, "src": "ja", "ocr": "manga-ocr", "ocr_pending": false,
 "panels": [[x0, y0, x1, y1]], "bubbles": [{"bbox": [..], "score": 0.9, "paper": true}],   // "paper" (optional): a closed
                                                 // region of plain paper found around text the layout model gave no balloon
                                                 // (one cut out of a balloon whose text turns out to be read already goes back to it);
                                                 // "drawn": true (optional): a face or the like with words on it, no balloon: off the
                                                 // map, no piece is on it (worker/drawn_shape.py);
                                                 // "through": true (optional): a pale balloon the drawing shines
                                                 // through, in its own shape (worker/see_through.py);
                                                 // "bare": true (optional, beside "paper"): a balloon without a drawn outline,
                                                 // straight on the picture (worker/bare_shape.py)
 "blocks": [{"id": 1, "kind": "text" | "sfx", "bbox": [..], "score": 0.8, "bubble": 0 | null, "vertical": true, "src": "…",
             "inside": 3}],                       // "inside" (optional) = id of the bigger block it sits in
 "units": [{"id": 1, "blocks": [1, 2], "bubble": 0 | null, "kind": "text" | "sfx", "bbox": [..], "src": "…",
            "vertical": true, "low": false, "columns": 3,      // "columns" only for merged caption columns
            "src_read": "…"}]}                    // "src_read" only after a hand correction (what the reader had read)
```
- `no_letters` (optional, on a unit with `hand`) = true: an added text box in which no letters were found to erase when it was
  added, and where the page's erase had taken none before, so nothing is erased under it.
- `panels_user` (optional) = the user's panel frames (Panels), `[[x0, y0, x1, y1], …]` (0 … 60 boxes; page pixels, whole numbers,
  clamped to the page, each side at least 12 px; `[]` = the user removed them all). Present, it is in force wherever a
  page's panels are read (reading order, the room a line outside a balloon may spread in: `jobs.page_panels`,
  `typeset.page_panels`); absent = the detector's `panels`, which are never overwritten. Written by the edit (§5); when it
  changes, `units` is put in reading order again with the detector's `_reading_order` (unit ids never change; only the
  order of the list does; the detector's merging of columns per panel is not redone). `detect` (🔎 Re-read page) writes a
  new layout without it.
- A unit's `src` = its blocks' readings joined with `SOURCES[src].joiner` ("" for ja, a space for ko / en).
- `ocr_pending: true` = the OCR engine is `vlm`: `detect` leaves every `src` empty; the server fills them with the translator
  model before translating (jobs.py reading stage 2), then sets `ocr_pending` to false. That stage sends the translator a
  crop of each text block, so with an external translator (`[llm] mode = "external"`) it runs only while the project allows
  page pictures (`options.picture`); otherwise it stops the project and asks for the language's own reader.
- Optional block keys (Paddle engines = Korean / English sources): `doubt: true` = the OCR is unsure of this block (low
  line scores, nothing read in a real box, one or two stray letters, lines that do not cover the block); `found: true` = the
  layout model missed it, the OCR's whole-page line search found it (text drawn on the art; no glyph mask: its box is
  erased); `letters: [x0, y0, x1, y1]` (on a found block in a balloon) = where its letters stand, when the text finder framed much more
  than them, often the whole balloon (`qwen_merge.letters_box`): the letter size is taken from it, never the place;
  `weak: true` = a found block read only weakly. The server's **reading stage 3** (jobs.py, only with a vision
  model and `options.picture`) sends the `doubt` blocks to the translator model with the OCR's text as a hint; it then
  clears `doubt`, sets `reread: true`, and keeps the OCR's text as `src_ocr` where the model's text replaced it.
- `reader_saw` (optional, on the layout; Japanese, Korean and Chinese only) = `[{"blocks": [ids], "src": "…"}]`: what the OCR had read where the
  text finder's blocks stand now, for a third opinion where the finder and the translator model read two texts (§2.4, fault `reading`). One entry
  holds the blocks that share a block of the OCR (it often reads a whole balloon where the finder boxes every row). Where these blocks are several
  lines of the page, the entry counts only when it says exactly what the finder says in all of them one after the other, and not for lines where
  the two readings have the same letters and only end a line elsewhere (the entry does not say where a line ends). No entry where the OCR read
  nothing, or where the finder's text was put together with the OCR's. A layout without it is read as before.
- A unit is `low` (unsure: kept as drawn unless the reader says otherwise) when its reading is empty or junk
  (`checks.junk_source`: one or two stray Latin letters, or marks that say nothing such as a lone `=` or `'`; marks that
  speak (`…`, `!?`, `♥`) are real pieces), or when it is a `weak` find the second reading did not confirm (`low_weak: true`
  until then). Outside balloons `detect` drops the reading of a piece made of such stray marks (unit and block `src`
  empty, no `doubt`): it is no line.
- A unit's `kind` is `sfx` for the layout model's sound-effect boxes outside balloons, for a found block read as a sound
  word (`detect.sound_word`), for a phrase in asterisks outside balloons (`detect.starred`: at most five words; with
  one asterisk left at most two, and with the opening one alone only one word or one word said again: two words after
  one asterisk are a footnote, a line), and for a drawn sound word found as text
  (`detect.drawn_sound`: outside balloons, one word of at most 4 Hangul / 6 kana / 8 Latin letters without any mark
  that the page's balloons do not say too, or a Korean sound of repeated syllables, letters at least 1.5 × the page's dialogue letters, drawn hollow: thin dark
  outlines that close in the letters' bodies). Decided in `detect` from the OCR's reading; a second reading does not
  change it. What the finder calls a sound is `text` where its box lies over a balloon; not where the same sound
  stands off the balloons too and the balloon has words of its own and shows no other ink in that box (`qwen_merge.behind`: a
  row of sounds that runs on behind the balloon): there it is an `sfx` piece on the part of the box beside the balloon, or no
  piece when next to nothing of it looks out.
- A text whose box the finder put just past a balloon is the balloon's last line, not a piece of its own, when it goes on where the
  balloon's lines end, in their size and between their ends, and the balloon shows more lines of ink than the finder boxed in it
  (`qwen_merge.next_line`); its box moves to that last line, its block is marked `past`: true. A cry that stands beside a balloon
  has its ink there: it stays a piece.
- Reading order of a strip page: top to bottom by the pieces' centres; pieces in one row band (centres closer than 10 %
  of the page width) in the reading direction, a piece right under another one of the band after it. Other pages: panel
  by panel; a panel drawn inside a bigger panel (85 % of its area) is no stop of its own, its pieces are read with the
  big panel's.
- More optional keys set by `detect`: on a unit `caption: true` (its balloon is a rectangular box set against a panel's
  side or the page's edge: narration, not speech), `keep_why: "logo"` (a decorated piece outside balloons with letters
  at least 3 × the page's usual size, of at most 2 words and 10 letters: it starts `low`, kept as drawn, until the
  reader switches it to translate; a longer drawn title or slogan is translated like any line), `keep_why: "partial"`
  (a text outside balloons, often tilted handwriting, of which the reader read only part, or a found block whose
  reading holds lines of very different height or direction, i.e. several texts: it starts `low`, kept as drawn, never
  erased or lettered as fragments; the reader may still switch it to translate), `keep_why: "repeated"` (a second
  reading that only copied the words of a touching piece: those words are cut from its start and end
  (`detect.settle_repeats`, sources written with spaces only, run before the erase); a piece left without text is kept
  as drawn, `low`), `keep_why: "art"` (the erase refused to wipe the drawing under its letters — an outlined caption or a
sound word drawn over the art: it is set by `Jobs.keep_unerased_art` when the erase reports `not_erased`, so the piece is
kept as drawn and the letters that are still on the page are what the leftover check reports; it is not the person's
choice, so a screen may say why it was not lettered), `keep_why: "faint"` (a text outside balloons whose letters hardly show on their
ground, `faint: true` on the unit (`worker/ground.py`: under 50 of 255 per channel), and whose two readings are two different texts
(`checks.two_guesses`): an artist's tiny signature; set when the translator model has copied the page's pieces), `keep_why: "tiny"` (a
text the finder found whose letters are under 15 px (`translate.TINY_PX`: a letter's share of its boxes) and, where the page has two or more other balloon texts that both readings agree on, under 0.7 of their middle size (`TINY_SHARE`), and which stands in one reading only
(`checks.unconfirmed`: the translator model's copy is another text, or lacks more than half of the words), or under 20 px (`EMPTY_PX`) where that
copy is empty, "nothing readable": on a drawn phone or a sign far off a reader makes up a likely text; it stays as drawn until a person
switches it. Where no copy came at all, or where the page's speech is about as small, the line is lettered with the fault `reading`), `low_score: true` (kept only because the reading scored low, off balloons, or in a balloon
  the text finder saw no words in, where the reader does not find its lines itself: a second reading that gives real lettering lifts `low`); on a block `angle` (degrees; a tilted line found by the whole-page search: it is erased along
  its own turned box) and `partial: true` (a found block outside balloons that belongs to a text region read only in
  part: the read lines hold under 60 % of the region's line area and a found text in it is tilted; or a found block
  whose reading holds several texts; a found text that turns out to sit in a paper balloon loses it). Every unit with a
  `partial` block gets `keep_why: "partial"`. A unit with any `keep_why` stays kept: the second reading does not lift
  its `low`, and the translation does not letter it even when it would letter an unsure sound effect (`jobs.py` sets
  `keep` in its `trans` entry); unless a person chose otherwise (`keep`, next).
- `keep: true | false` on a unit = a person (or their agent) changed "keep original" for this piece; absent = nobody
  chose. Written by the lines edit only where the choice really changed (💾 Apply sends every line's box). It wins over
  every rule above and over the erase's `not_erased` (`translate.chosen`), in each later run of the page: a line or the
  page translated again, a changed name or source text, blank lines for 🤖 / ✍, a project opened from its file. ↶ / ↷ move
  it with the page's lines; a second reading of the page makes new pieces, with no choice on them.
- Order of a run: detect → reading stage 2 (`vlm`) → reading stage 3 (doubt) → erase → translate → letter. The erase comes
  after the readings because they decide which found text is real.

### 2.3 trans/<page>.json
```json
{"units": {"1": {"src": "…", "tr": "…", "keep": false,
                 "scale": 1.25,          // 🔠 optional, 0.6 … 2.0 x the automatic size
                 "font": "heavy",        // 🔤 optional, a font key of the target language
                 "dir": "h",             // ↕ optional, "v" | "h": this line's direction (only where the target allows both)
                 "box": [x0, y0, x1, y1],  // ▭ optional: the line's hand text frame (page pixels, rules as panels_user §2.2)
                 "px": 31,               // optional, with `box`: the letter size the frame keeps (9 … 400)
                 "redo": true,           // optional: waiting to be translated again
                 "hint": "…",            // ☑ optional, with `redo`: the person's comment on a marked line (≤ 500, one line), for the translator
                 "look": {"v": 1, "by": "agent", "for": "<the translation it letters>", "t": 1765150000,
                          "off": [dx, dy],                    // optional: a later move (the page's frame drag), page px
                          "spec": {…}                         // EITHER the checked spec (every field filled, page px)
                          | "svg": "<svg …>", "region": [x0, y0, x1, y1]   // OR the sanitised SVG and the page rectangle it fills
                          | "default": true},                 // OR "this app's letterer", chosen for this line by `by`
                 "faults": ["shift"]},   // optional: what the translate step found on the line, for the lines list
 "names": {"<src>": "<dst>"}}
```

`faults` (optional) names what the translate step found on that line, so it can be shown and fixed by hand: `shift` (the
line looks like the piece next door's — the page's lines moved one piece along — or, asked again alone, may not be its own),
`empty` (no line of the piece's own could be had: nothing is set), `clock` (a clock-only source whose
line prints no digits) and `dropped` (the source holds two sentences or more, the line fewer, and the line is shorter than
these two languages usually run: a sentence of the piece was left out) and `foreign_script` (letters the target language
does not use, or an everyday word of another language, still stand in the line after it was asked again). The same marks are copied into the lettered
page's report (`out/<page>_fit.json`, §2.4), which is what the lines list and the MCP `get_page_lines` read; a hand edit of
the line, or a redo of it, clears them (`dropped` is written again when the redone line is still short; a redo that comes
back empty keeps the old line and its marks; a line kept as drawn carries no `dropped` mark, since it is never lettered,
and a change to keep clears it — unticking keep does not set it again, because a kept line was never asked again).
A unit with `box` is lettered inside exactly that rectangle (`typeset.user_box`): no balloon mask, no search for a better
place, no keeping off the ink; direction, font, `scale`, colour and outline as for any line; the size is the automatic plan
lowered until the text fits. Absent = the letterer finds the place. The erased picture is not touched by a frame.
A frame with `px` (a moved line: whoever makes a frame out of an automatic line's `area` gives the size its letters had,
the report's `size`) is lettered at that size first, in the direction and the number of lines of the last lettering
when that was at `px` too; the rectangle grows about its centre (4 % steps, at most 30 %, inside the page; the report's
`area` is the rectangle used) before the size is lowered by the plan above. So a move keeps the letter size and the
line count (the breaks themselves may move by a word where the balloon's shape had set them). `Jobs._edit` takes `px`
beside `box` and drops it when the frame is set to automatic or resized, or when the line's `scale` changes.
`look` (optional; `transapp/line_looks.py`) = the line's OWN lettering, made by the user's AI agent (`by: "agent"`, MCP
`letter_lines`; later the writing model, `"model"`). It is used only while the line's translation is still `for`
(fresh); a writer that changes the translation (💾 Apply, find and replace, a name, a redo, a script import) leaves it as
it is and it is simply not drawn any more (stale: this app letters the line). The spec's fields and limits: §2.3a.
**The text rule:** what a look writes (the spec's `lines` joined, or the SVG's text elements in order) must be the
translation, compared after Unicode width folding (NFKC) and case folding; whitespace removed for Japanese and Chinese,
else collapsed (a line break = a space, or no space where the translation has none); a hyphen at a line end the
translation lacks, and soft hyphens, dropped. One spec ≤ 4 KB, one SVG ≤ 24 KB as sent (48 KB stored), all looks of a
page ≤ 256 KB. 💾 Apply of the line (`Jobs._edit`, `letter_write.edit_look`): a new text drops the look (the same text
sent back keeps it); keep as original drops it; a changed size or font keeps a spec and changes only that in it (every
length x the new size / the size before, about its middle, so 100 % = as it was made; at the end of a length's range or
at the page's edge the line's `scale` is the one reached; a new spec clears an older `scale`), drops an SVG; a changed direction drops both; "this app's
letterer" stays with all three; a frame of the letters' own size dragged elsewhere moves the own lettering (`off`, not
stored as a frame), another frame drops the look and is kept; the unit's `look` sent with the Apply: null = removed,
"app" = this app's letterer (the page's "Use this app's lettering" on a line marked 🤖 or ⚠, `web/lines.js`: on a 🤖
page the line then counts as lettered, `who.look_fresh`), {"spec"} = a lettering of the (new) text (an SVG only through `…/letter`),
{"restore": {"by", "t", "off"?, "spec"} | {"by", "t", "default": true}} = a look as the project detail gave it,
put back exactly (its maker, time and move kept; `line_looks.restore` checks it again: only those keys, `by` agent /
model / user, `t` a whole number, `off` two whole numbers within the page, the spec one `check_spec` gives back
unchanged for the line's text; no SVG). ☑ "Undo this
change" of a marked line the agent lettered puts its earlier `look` back (§5 `…/marks/undo`; on the hosted service
the tab sends it as `{"restore"}` in the sealed edit, a stale one as null).
Readers accept the old key `ko` for `tr` (an older project folder can be copied in); writers write `tr`.
`keep` starts as `translate.keep_default`: the person's choice on the piece (§2.2 `keep`), else true for a piece off a balloon that
is only a page or panel number (`art_text.number`), for a piece that is only a mail or web address or an @name, also in a balloon
(`art_text.address`; there not in a form that speech run together has too: `SONO.IO`) or only a picture sign, also in a balloon
(`art_text.sign`: 💢, 💦💦, 💤; ♥ ★ ♪ only where a balloon holds nothing else, else they are lettered), for a piece off a balloon that is only
marks (`art_text.marks`: "!", "?!", "..."; a balloon without an outline is still looked for round them), for words that are for sure in the
project's target language already (`already.there`: an English slogan on a shirt, into English; a name, an unknown word or a line in two scripts
is translated as ever), for a sound effect while `sfx` is off and for a `low` piece; with `sfx` on, a
`low` sfx piece whose line holds target-script letters starts `keep: false`. A piece the worker marked `low` whose second
reading (§7) gave a real line is no longer `low` (it is erased, translated and lettered). Before the erase, an `sfx` piece
that reads like speech (`checks.speech_like`: a verb or sentence ending + ! / ?, not a cry or a sound word) becomes kind
`text` in the layout (`was_sfx: true`), whatever `sfx` says.

### 2.3a A lettering spec (`line_looks.check_spec`; the agent reads the same table from `get_lettering_guide`)

| Field | Type, range | Default | Meaning |
|---|---|---|---|
| `lines` | 1 – 12 strings, ≤ 200 characters each | (required) | the translation as drawn, one entry per line; vertical: one per column, the first = the right-most |
| `letter_height_px` | 6 – 400 | (required) | the height of a full letter of the line's script (a capital H / Н, a Hangul syllable, a full-height Han letter), page px |
| `center` | [x, y] inside the page | (required without `quad`) | the middle of the whole lettering, page px |
| `face` | comic, sans_bold, serif, handwritten, brush, pixel, stencil, rounded, shout | comic | the kind of lettering; the project's target language picks the font behind it (`worker/letter_spec.py` FACES) |
| `font` | a font key of the target language (`langs.TARGETS[dst].fonts`) | — | replaces the face's font |
| `weight` | 1 – 4 | 3 | 1 thin … 4 black; from 3 on a font without a bold file is thickened, never one that is heavy by itself, a dense character less |
| `italic` | true / false | false | |
| `writing` | horizontal, vertical (only where the target letters vertically) | horizontal | |
| `align` | left, center, right | center | vertical: left = top |
| `angle_deg` | −180 … 180 | 0 | the turn about the centre, clockwise |
| `quad` | 4 × [x, y] or null | null | perspective: the corners of the area the text is fitted into, reading order |
| `bend` | −1 … 1 | 0 | an arc across the line |
| `tracking` | −0.2 … 1.0 | 0 | extra space between letters × the letter height |
| `fill` | #rrggbb | #000000 | |
| `outline` | {color, width_px 0 – 40} or null | null | |
| `shadow` | {color, dx, dy −40 … 40} or null | null | |
| `case`, `plan`, `lang` | — | — | taken and not stored: `case: "upper"` applied to `lines`; the agent's own working; the project's language is used |

Numbers out of range are brought into range and said (`clamped`); an unknown field, a wrong type, a face / font /
writing the target cannot take or a text that is not the translation refuses the whole call. An SVG look: the root's
`viewBox` = the page rectangle it draws in (inside the page, each side 12 – 2048 px, ≤ 4 000 000 px²), letters as text
elements (a `font-family` that is not a face becomes `comic`), sanitised by `worker/svg_safe.py`; taken only where
`/api/info` `features.letter_svg` is true.

### 2.4 out/<page>_fit.json
`{"<unit id>": {"size": 34, "lines": 3, "mode": "fit", "dir": "h" | "v", "area": [x0, y0, x1, y1], "target": 36,
"scale": 1.25, "auto": 34, "most": 42, "font": "heavy", "font_fallback": true, "wide": true, "side": true, "clear": 21, "overflow": true, "dir_fallback": true,
"ends": [[50.0, 450.0, 0.0, 1.0]], "faults": ["outside", "order"]}}`
(optional keys only when they apply; `font` = the font the line was drawn in when it is not the project's; `font_fallback` = the
wanted font lacks a character of the line, so the line is in the language's fallback font; `dir_fallback` = vertical was wanted
but the vertical letterer is missing, so the line is horizontal; `wide` = a tall narrow source column lettered in a widened
box; `side` = outside balloons, set on one side of a drawn line that runs through the source lettering's place (not when its letters would come out far smaller there and small to read: `typeset.side_least`); `clear` = outside balloons, its letters had stood on a figure beside the source lettering's place (a head: something thick on the page that is not the ground under the old letters, `typeset.figures`) at this size, so it was set once more on its own ground only: smaller, a word broken (not when its letters would come out far smaller there: `typeset.CLEAR_LEAST`, even the smallest readable ones do not fit, or most of them only away from the old letters' place); `ends` = a balloon that is open on one side (white at a panel's edge, its map runs on into the gap or the page's margin) was lettered only as far as these lines, each [x, y, nx, ny] = a place on it and the way into the balloon (`worker/open_side.py`); `overflow` = too long: mode `below`, or a hand frame the text does not fit even at the smallest size; `target` = the size
aimed at; `auto` = beside `scale`: the size of these letters at scale 1; `most` = the size they get at scale 2, so a line whose
`most` is its `size` is as large as it gets). A `scale` under 1 is x `auto`: the line is laid out as at scale 1 and set smaller
where it stands, and the lines around it stay. A line with `px` (§2.3) has neither.

`as` = a short mark of what the line's size was planned from (its words, font, direction, place and panel; not its `scale`; not in the
project detail). A page lettered again after an edit (💾 Apply, ↶ ↷, find and replace, an added box, a line translated again) keeps
the letter size of every line whose mark is the same: a neighbour's longer or shorter words change the room beside it, not its
letters. Smaller only where that size no longer fits. Where the plan has another size than the one kept, the page remembers it
(§2.4a `kept`): the line has it again as soon as there is room, and when another change of it is taken back; `target` is that
size then, so another `scale` of the line counts from it (`auto`, `most`). A larger scale never gives it smaller letters than
it had, a smaller one never larger ones. A report of an earlier version has no `as`: there the edit itself says which lines it
changed (a line now in another font is planned anew). A page read or translated again as a whole has no report: it is lettered as
the first time, and the sizes kept before are gone.

A mark written with a space before it (`!` `?` `:` `;` `,` `»` `)`, as French sets most of them) stays on the line of its word, `«` on
the line of the word behind it (`letter_h.held`). So does a dash between spaces (`Lena — my sister`), but for one behind a finished
sentence, which may open what the next speaker says, and for one that would make the letters more than a tenth smaller (`letter_h.DASH_LEAST`);
Korean keeps its own way with a dash. The rows a model chooses for a line on
the artwork keep the same rule (`letter_h.rows_kept`), and so do the rows it is shown as an example; Japanese and Chinese rows
there never begin with a mark their own rule forbids (`cjk_break.pieces`). In a Japanese or Chinese line a space is drawn only between
two words of a script that is written with spaces (a name: Anna Lee; `cjk_break.segments`); every other space is left out. Such a word,
its accents and its apostrophe too, is never broken over two lines; in a column it lies on its side from three letters on.

`mode` (`transapp/worker/typeset.py`):
| Value | Meaning |
|---|---|
| `fit` | at the planned size, inside the balloon / the box |
| `loose` | at the planned size, with a thinner margin (balloon) or a slightly bigger box (outside balloons) |
| `stack` | a short word in a tall narrow balloon, one letter per line (a target that wraps by words: `TARGETS[].wrap != "cjk"` — every target but ja, zh-hans, zh-hant) |
| `small` | smaller than the floor size, still inside |
| `over` | at the floor size a little past the balloon's edge, with an outline |
| `below` | last resort: smaller than the floor; a word longer than any line reaches past |
| `per-piece` | sound effects (and projects with too few balloons): sized on their own |
| `user` | set inside the line's hand frame (`trans` `box`, §2.3) |
| `none` | nothing fitted at all: the smallest size, drawn as a fallback inside the page (`faults: ["over"]`) |
| `agent` | 🤖 drawn from the line's own lettering (`trans` `look`, §2.3) by `worker/agent_letters.py` before typeset's own loop; typeset keeps its own lines clear of these letters |

Keys of a line drawn from its look, beside `size`, `lines`, `dir`, `area`, `faults`: `by` (who made the look), `look`
(`spec` \| `svg`), `font` (a spec's font key, when not the project's), `size_ratio` (the size drawn ÷ the original's
letter size), and the original lettering's facts (§2.4a): `src_px`, `src_fill`, `src_outline`, `src_outline_px`,
`src_angle`, `src_dir`, `src_stacked`. Every other lettered line gets the same facts after typeset's loop.

`area` (every line) = the rectangle the letters were set in, in page pixels; for mode `user` exactly the hand frame. The
page draws it as the frame it is about to move, also when the frame is automatic.

`faults` (optional, a list; shown in the page's line list) = what went wrong with the line (`typeset.piece_faults`):
| Value | Meaning |
|---|---|
| `over` | the letters reach past the balloon's edge (mode `over`), or past the hand frame at the smallest size |
| `small` | lettered smaller than the floor size (mode `small`) and smaller than the source's own letters: not given when the line is at least 0.95 x the source's measured letter size (a sign or a phone screen's line lettered as small as it is drawn; the mode stays `small`) |
| `below` | lettered below the floor (mode `below`), or below the readable size inside a hand frame |
| `outside` | in a balloon: more than 2 % of the new letters' pixels lie outside the balloon (not given together with `over`) |
| `on_ink` | more than 2 % of the new letters lie on ink still drawn there (a balloon's outline, a panel frame, art poking in; also checked outside balloons) |
| `blank` | the letters cannot be told from what they are drawn on (the same colour as the ground) |
| `empty` | a balloon whose source lettering was erased got no new letters |
| `mixed_dir` | a target lettered vertically by default (ja, zh-hant): the balloon is lettered against the project's direction (lines in a project of columns, or the reverse) |
| `ink_left` | in a balloon: source lettering is left inside it after erasing |
| `order` | in a balloon of a vertical source: its blocks are out of the reading order (columns read right to left) |
| `repeated` | two pieces of the page carry the same source text (at least 70 % of the shorter reading's letter pairs, and at least 4 pairs, are in the other's) and their boxes overlap or touch (within a tenth of the smaller one's height): one caption read twice, so its words are lettered twice; or, for two pieces outside balloons that are not both sound effects, one lies right under the other (up to 1.5 × the smaller one's height away, overlapping sideways by half the narrower one's width): a sign's words again on a plate under it. Marked in the layout before the erase (`transapp/jobs.py` `mark_repeated`, the piece's `repeated` = the other piece ids) and added to this report after the run's lettering stage (`add_repeated_faults`) |
| `not_erased` | the piece's source letters were left on the erased page and the translation sits on or beside them: the erase report (§2.5) says `not_erased`, or the piece is lettered although the erase kept it (`inpaint.unerased`, still missing after the page was erased again) |
| `not_measured` | the erase of the piece could not be checked (the erase report's `not_measured`); the page shows it quietly (ℹ, the line not marked) |
| `shift` | the line looks like the piece next door's: the piece's own numbers are missing from its line while a neighbouring line prints them (a model that split one numbered piece moves every later piece's line along). Written on the trans entry (§2.3) and copied here after every lettering (`add_trans_faults`); also a line that was asked again alone and may still not be its own (`translate.doubtful`), or that came back with the words of a line beside it (`checks.said_beside`); cleared by a hand edit or a redo of the line |
| `clock` | the piece's source is only a clock (`4:30`, `오후 2:15`, `2.15 pm`) and its line prints no digit (the model wrote the time as words). Written on the trans entry (§2.3) and copied here after every lettering (`add_trans_faults`); cleared by a hand edit or a redo of the line |
| `dropped` | the line says less than its piece. Either it is cut off inside its sentence (`checks.halved`, not for a sound effect): it stops on a comma where the source ends its sentence; or the source ends with a mark, the line with none, and the line is under 0.7 x the direction's usual length; or, from 8 em of source on, the line ends without a mark and is under 0.35 x that length; or the line stops at a pause (`...`) that stands inside its piece (`checks.broke_off`: the piece does not trail off itself, it has more pauses with words before and behind them than the line, and the line is shorter than usual; one last word closed by its own mark is enough, the name in `And the winner is... Rosa!`, and there the length is not asked; the second question then asks the piece cut behind its pauses too). Or a whole sentence is missing: the piece's source holds two sentences or more and its line holds fewer, while the line is shorter than the direction usually writes (under 0.8 x the direction's own measured share, `checks.yardstick`) and about a sentence's worth is missing (the shortfall is at least 0.5 x the share x the shortest substantial source sentence): a sentence of the piece was left out. A sentence the line does not have is not counted as lost when a join sits where the source's own sentence boundary falls and the line is long enough to hold both clauses (a known gap: a comma inside the sentence the line kept can still read as that join when the kept sentence is long, and the lost sentence is then not seen) (a comma merge the rule clears: `알았어. 바로 갈게.` → `Okay, on my way.`; `잠깐만요. 지금 갈게요.` → `Hold on, coming!` is NOT cleared — the line holds too little of the two sentences for the rule to credit the merge), nor when it is the open tail of a caption outside a balloon (a source whose last segment has no sentence end, running on into the next piece, and only while the line really carries that tail: the line is measured against the TWO lengths it could have, both in the target's own measure through the direction's share — without the tail, share x (the source's em − the tail's em); with it, share x the source's em — and the tail counts as carried only when the line is nearer the second (a line shorter than 0.65 x the "without" length is taken as a compressed rendering of what it kept, the shape a running-on caption has, and is forgiven — so a line that short which lost its tail is not seen: a known gap); a line that reached the first length without putting the tail there is missing a sentence, and the finished sentence that is also missing stays counted; a caption whose last sentence DOES end, even inside a closing quote, bracket or `~`, or in a drawn-out ending (`よねー`, `なー`), is closed and its drop is checked). Runs of `...`, `．．．` and `。。。` are one pause, never a sentence end; a `。` or `.` after an ellipsis is the sentence end it is (`そうか…。` ends a sentence). A German `12.` is an ordinal only before a month or after a word that takes a date or a rank (`am`, `der`, `im`, `vom` …), so `Er ist 12. Er geht noch zur Schule.` is two sentences. The rule is a hint, not a proof: on the direction's own worked examples, 56 of the 308 one-sentence cuts are missed as balloons and 60 as captions, and 0 of the 746 whole examples are flagged either way; on a set of 33 made-up right lines the mark flags 7, and the line retry asks the same 7 again; on a held-out set of 36 made-up right lines and 43 made-up drops it flags 6 and catches 35. The tail rule is the same in every direction (`checks._TAIL_SHORT` 0.65, `checks._TAIL_CARRY` 0.6). A known gap: a caption whose unfinished last sentence was lost is caught in 90 % of the directions tried on made-up lines; into Korean the direction's share measures a faithful line too short, and into Portuguese a short first sentence is credited as a merge. A source's sentence ends are read from the TEXT's own script: a Latin abbreviation inside a Korean or Japanese line (`Mr.`, `Ph.D.`, `a.m.`) is no sentence end. A terse translation that merges two short sentences and a line that lost its second sentence measure the same on every gate the rule has: that is the trade-off, and the numbers say nothing more about its cause. A page whose lines moved carries `shift` instead (the short line there is another piece's). Written on the trans entry (§2.3) and copied here after every lettering (`add_trans_faults`); cleared by a hand edit or a redo of the line |
| `reading` | the line's source may be read wrong: the text finder and the translator model each read the piece (the unit's `src_finder` and `src`), and the text taken holds less than 0.85 of the letters the finder saw (`checks.doubtful_reading`: letters and digits only, in their order, any case, accents and old or small kana aside; from 5 letters on, and two long readings of over 500 letters are not compared). Also a line whose copy by the translator model left out words the finder saw: they are put back in their place (`checks.nothing_lost`, `put_back` on the unit), read once only; from four letters on, or from two where the two readings are one text otherwise. (The other way round, words the copy took from another piece of the page are taken out again without a mark, `checks.only_its_own`: the finder saw them there and not here, that piece still says them, and what is left is what the finder saw here. A copy of nothing but a neighbour's words is no reading: the finder's text stays, `put_back`. Before that, for the whole page at once: a copy that IS another piece's text, the pieces answered in another order, goes back to the piece where the finder saw it, `checks.in_the_wrong_piece`; a piece no copy is left for keeps the finder's text, `put_back`. So does a piece whose long copy is the text next door with its rows in another order, if the finder saw none of it here and that piece still says it. So does a piece whose copy is only an end of the text next door, down to one letter and its mark, where that piece still says it and the finder's own text here is a clear one or stands in the copy of a third piece beside that one's own. Last, what a copy breaks off that the finder read whole: a word that is only the beginning or the end of the finder's word at its place, in a script without spaces one to three letters left out of a text that is the same otherwise, or a copy of under 0.8 of the finder's letters with at most one letter of its own: the finder's letters come back, `checks.cut_short`, `put_back`; not letters read otherwise, there the copy counts. And in Japanese and Chinese a copy that has the finder's letters in a muddle, the columns of a balloon mixed up: it steps back in the finder's text twice or more, after fewer than 7 letters each time, whole lines in another order aside: the finder's text stays, `checks.jumbled`, `put_back`. There, too, what a copy says a second time by a slip goes out again, before anything is put back: a Chinese character that is its neighbour's double where the finder saw another one, or three letters and more twice in a row where the finder saw them once, `checks.said_again`, `put_back`. Last, in Japanese, Korean and Chinese, where the text is still not the finder's: the app's own reader had read the place before both of them (`reader_saw`, §2.2); where it says exactly what the finder says, letter for letter, and the copy differs by more than marks on kana, the finder's text stays, `checks.finder_was_right`, without this fault (two of three agree; `checks.THIRD_MARK` would give it); where it read the whole piece and says exactly what the copy says, and letters of the finder's went back into that copy by one of the rules above, the copy stays as it came, `checks.copy_was_right`, still with this fault (only where what the finder has more stands between letters of the copy: a first or a last row can be missing in both; and never words of another piece); where the copy has the letters that look like it in place of a day's number before a month (Ukrainian, Russian), the finder's number goes back, `checks.day_back`, with this fault; in every language, where the text says "not" less often than what the finder read, the text stays and the line gets this fault, `checks.lost_not`, `put_back` (one letter copied wrong turns a sentence into its opposite; a "not" that only the copy has gets none); where it read the whole piece and says a third thing, nobody can tell which is right: the text stays, and in the languages of `checks.THREE_TEXTS` (Japanese, Simplified Chinese) the line gets this fault, `checks.three_texts`, `put_back`; in Korean and Traditional Chinese it gets it where the reader has the finder's letters at a place the text reads otherwise, `checks.two_against_one`.) No model call of its own. On five sample projects (175 translated lines, 34 of them read wrong): 34 lines marked, 30 of them with a mistake in the source, 9 wrong lines not marked (both readings wrong alike, short sounds, a line read once); clean pages carry none. Not for a line kept as drawn, a sound effect, a line whose source a person corrected (`src_read`), or a piece the finder did not place (there is no second reading then). One exception: a piece off balloons whose text is marks alone stays as drawn (`art_text.marks`); where the finder read two letters or more there, the line carries this fault all the same, so that no untranslated word is missed (`translate.unread_words`). The report has no entry for a line that is not lettered: the project's detail gives it `fit` = `{"faults": ["reading"]}`, only while the finder's words would be lettered with the project's options (`translate.words_as_drawn`: not a sound while 🔊 is off). Written on the trans entry (§2.3) when the page is translated and copied here after every lettering (`add_trans_faults`); cleared by a hand edit of the line (on its page, or `/edits` with `what` "edit") or its source and by Keep, kept by a redo of the line (its source is still the same) and by a find and replace or a name change |
| `foreign_script` | the line, asked once more, still holds letters its language does not use: `source_script` (the source's own) or `checks.foreign_script` (a third script: a Cyrillic or Thai word in a Japanese line, a Latin word in small letters in a Russian one; in a line of a language in Latin letters an everyday word that only another one of them writes, `checks._other_latin`: a Spanish sentence in a French line, a German word left in a Spanish one). Names, titles, brands, addresses, faces like (´ω`), a spelling a person set and letters the piece itself prints are none. Written on the trans entry (§2.3) and copied here after every lettering (`add_trans_faults`); cleared by a hand edit, a redo that brings a clean line, or a change to keep |
| `clipped` | 🤖 a line drawn from its look: letters cut at the page edge or at the SVG's own region |
| `on_letters` | 🤖 a line drawn from its look: over the letters of another own-lettered line drawn before it |
| `look_stale` | 🤖 the line has a look made for another translation: this app lettered it |
| `look_failed` | 🤖 the look could not be drawn here (e.g. an SVG where no SVG can be drawn): this app lettered it |

A line drawn from its look is checked like any line for `outside`, `on_ink`, `blank`, `ink_left`, `order`.
`not_erased` and `not_measured` come from `clean/<page>.json` and are added after every lettering of the page (`transapp/jobs.py`
`add_erase_faults`); `shift`, `clock`, `dropped`, `reading` and `foreign_script` come from `trans/<page>.json` and are copied by `add_trans_faults`; the erase report's
`ink_left` is not copied (the letterer measures `ink_left` itself).
For a line in a hand frame only `over` / `below` are checked (`repeated`, `not_erased` and `not_measured` come from the layout
and the erase report, not from the fit).

### 2.4a out/<page>_facts.json (written by the letterer, `agent_letters.page_facts`)
`{"v": 1, "lines": {"<unit id>": {"bbox": [x0, y0, x1, y1], "src_px": 28.5, "src_fill": "#111111", "src_outline":
"#ffffff" | null, "src_outline_px": 3 | null, "src_angle": -4.0, "src_dir": "h" | "v", "src_stacked": false}}}` — the
ORIGINAL lettering of every line not kept as drawn, lettered or not (a page left to the agent has no translations when
it is first lettered), measured from the source page against the erased one, so the numbers do not move between
letterings; null where nothing could be read. Beside `lines`, only when there is one: `kept` = {"<mark>": size}, the sizes the
page's lines keep against the plan (§2.4 `as`; "<mark>*1.5" = at that `scale`, "<mark>*1.5<" = the size at scale 1 it was counted
from there; the newest 1000). Rewritten with every lettering of the page; one of the page's files
(`Jobs` PAGE_FILES). The project detail (§5 `GET /api/projects/{id}`) gives each unit `facts` from it (for a line not
lettered yet), `look` (without the SVG text), `lettering` (`agent` \| `app_by_agent` \| `stale`) and `balloon`.

### 2.5 clean/<page>.json (written by `inpaint`)
`{"units": {"<unit id>": {"ink": 0, "blobs": 0, "same": 0.02, "left": 0.0}, "<unit id>": {"ink": 57, "blobs": 4,
"same": 0.1, "left": 0.05, "fault": "ink_left"}, "<unit id>": {"ink": null, "blobs": null, "same": 0.9, "left": 0.8,
"fault": "not_erased"}, "<unit id>": {"ink": null, "blobs": null, "fault": "not_measured"}}}` — one entry per piece that
was erased (kept pieces are not listed).
`ink` = pixels of source ink still dark in the erased page inside the piece's area (its balloon within the piece's box,
or, off balloons, its text boxes near its letters; for a piece off the balloon map written on a small plain box in the
art, a sign, a tag, a chat bubble, both measures look inside that box only: `inpaint.ground_box`): they differ from the area's paper by more than 120 (sum over R, G,
B), were ink in the source too, and form blobs of 6 px or more of at most 1.6 letter sizes that touch neither kept text
nor the area's edge. `blobs` = how many such blobs. `null` = not measured (the area is art or screentone: more than a
quarter of it is ink after the erase). `same` = the share (0 … 1, three decimals) of the piece's letter pixels the
erase left as they were in the source (within 24 of it, summed over R, G, B; letter pixels = those under its text mask
more than 90 off the ground there, less thin lines crossing the mask's edge); measured on art and screentone too;
absent when the piece has fewer than 20 letter pixels. `left` = the same share with letters taken against their local
ground (more than 90 off the median of the erased page in a 15 px window round each pixel, in blobs lying at least half
inside the text mask), so that art left whole under a box-shaped mask does not count as letters left (`inpaint.letters_left`);
measured in balloons, on art and on screentone; absent under 20 letter pixels. `fault` (at most one): `ink_left` when
`ink` >= 20; else `not_erased` when `same` >= 0.75 or `left` >= 0.3; `not_measured` when neither `ink` nor `same` was
measured and `left` is under 0.3 or absent; else absent. `none: true` (with `ink` and `blobs` null, no fault) = an added
text box in which no letters were found: nothing was erased for it. `through: true` (beside the measures, no fault) = the
piece's balloon lets the drawing shine through and its letters could not be told from it for sure
(`inpaint.not_sure_through`; never an added text box): before it is lettered `Jobs.keep_unerased_art` keeps it as drawn, in a
balloon or not (`keep_why: "art"`, §2.4), unless a person chose to letter it.
Rewritten by every erase of the page, before the picture; removed with the page's other files by a 🔎 Re-read page. A page
is lettered only over an erased page whose report lists exactly the pieces it letters (`erased.whole`; an added box with
`none` fits either way). A piece now lettered that is not listed (the erase kept it; the translation then chose to letter
it, e.g. a sound effect), one kept as drawn that is listed, a removed box that is listed (a run stopped, or the app ended,
between a change and its erase) and a page without its picture make the page be erased again before it is lettered (the
old `clean/<page>.png` and this file removed; once per lettering; no step in the history): after the run's translation
stage (the quick lettering during the translation skips such a page), in 💾 Apply, in an edit of several pages, with
➕ Text box and with ↶ ↷. A page erased before this report existed is lettered as it is. The lettering report (§2.4)
measures `ink_left` on its own; it takes `not_erased` / `not_measured` from this file. In the hosted service it is
one more sealed object under `clean/`.

### 2.6 draw/<page>.json (written by the drawing routes, §5; in the hosted service sealed by the page, with `sha` added, §5.2)
`{"v": 1, "rev": 3, "w": 1414, "h": 2000, "frames": [frame shape, …], "parts": ["mul", "top", "frames"]}` — `w`, `h` =
the size of the layers (the lettered page's when they were saved); `parts` = the layer pictures that exist; `rev` grows
with every change (a save, a clear, an undo or redo of the page history) and never goes back, also after a clear (then `parts` and `frames` are
empty). A frame shape: `{"id": whole number ≥ 0, unique on the page, "panel": whole number ≥ 0 | null, "pts": 3 – 24
corners [x, y] (|v| ≤ 65536, rounded to 1/16 px), "width": 1 – 60, "color": "#rrggbb", "cover": corners | null,
"cover_width": 1 – 120}`; at most 200 shapes on a page. The lettered page `out/<page>.png` is never changed by a drawing;
the download (§5 `…/download`) puts a page with a drawing of its own size in flattened.

### 2.7 hist/ — the page's undo / redo history (`transapp/history.py`; written through `transapp/jobs.py`)
One history per page, shared by everyone who changes the page: the person in the page, an AI agent (§5, header
`X-Willtoon-Who`) and the translator model's runs.
```
hist/<page>.json             {"v": 1, "seq": 7, "cursor": 5, "base": {"t", "parts"},
                              "steps": [{"id": "s0007", "who", "what", "n"?, "wait"?, "t", "parts"}]}
hist/<page>/<id>.text.json   {"layout": …, "trans": …}: layout/<page>.json and trans/<page>.json after the step
                             (without the `redo` marks of §2.3)
hist/<page>/<id>.mask_text.png, <id>.mask_bubbles.png
                             copies of masks/<page>_text.png / _bubbles.png: only with the base, a re-read step, an added
                             box and a text step after which they are not the last saved ones (older lines need their own
                             masks to be erased and lettered again)
hist/<page>/<id>.draw.json, <id>.draw.<mul|top|frames>.png
                             the page's drawing after the step ("no drawing" is a snapshot too); local app only
```
- `<id>` = `s` + at least 4 digits (from `seq`, never reused; an index entry with another id is dropped when read), or
  `base` for the base's snapshots. `parts` ⊂ `["text", "draw", "hide"]`: a step keeps only the parts it changed. The state at
  `cursor` k = per part the newest snapshot among the base and `steps[0 … k−1]`; `steps[k …]` are the undone ones. A new
  step drops them and their files. A step whose snapshot file is missing is passed over (the next older one is in force).
- `who`: `"user"` | `"agent"` | `"model"` (a label, never an access rule). `what`: `edit` (lines' text, keep, size, font,
  direction or source; `n` = lines changed), `frames` (only text frames or panel frames; `n` = text frames changed),
  `line` (lines translated again by the model; `n` = lines marked at the run's start), `retranslate` / `reread` (🈂
  Re-translate page / 🔎 Re-read page), `addbox` (➕ a text box a person added on a page, §5 `…/pages/{page}/addbox`;
  `n` = 1): its undo takes the line away again, `draw` (a saved drawing; `n` = strokes, when the save sent it), `draw_clear`
  (a removed drawing), `letter` (🤖 lines lettered by the agent's own lettering, §5 `…/letter`, nothing else changed;
  `n` = lines; a call that also set a translation makes an `edit` step; one step per page of the call), `replace` (🔍
  find and replace over the project; `n` = lines changed on that page) and `names`
  (a change to the proper nouns; `n` as `replace`): a multi-page edit makes one step per changed page; `hide` /
  `show` (🙈 the page hidden / shown again, §5 `…/pages/{page}/hide`; part `hide`, no snapshot file: the step itself
  says the mark, which lives in job.json `hidden`). `t` = seconds since 1970.
- **The base** = the page as it was first lettered (nothing undoes below it). It is made at the end of a run for every
  lettered page without a history, or just before the first hand edit, page redo or drawing change of such a page. A
  page that is not lettered has no history — until it is hidden or shown: then its history starts with an empty base
  (its text joins the base when the run letters it). More than 30 steps (`DEPTH`): the oldest folds into the base
  (never the step a page waits at, `wait` below: while it is the oldest, the two oldest hide / show steps after it go).
- **Steps:** a 💾 Apply that changed something (`who` from the request; recorded after the files are written, before
  lines join the queue); a drawing save or a removal that removed something; at the end of a run, a `model` step for
  every page the model worked on again (a page redo, lines translated again). Work of the model from a run that was cut
  off becomes its `model` step before a hand edit or a history step is laid over it. A change that leaves the text as
  it was makes no step. Whole-project matters are not in the history: name, links, reading direction, strip view,
  options, stars, order, settings.
- **Undo / redo of a step** puts every part it named back from the snapshot in force at the new cursor: a text part
  writes both JSON files back (and the masks when they differ), erases the page again when what is erased differs
  (another reading, a line's keep flag) or `clean/<page>.png` is missing, then letters it (as 💾 Apply does: no model
  run); a drawing part is copied back under a new, higher `rev` (§2.6); a `hide` step's undo shows the page again, its
  redo hides it (a `show` step the other way round), and nothing is lettered.
- The headless session (§8) keeps the text part only. `hist/` is deleted with the project and is not
  in the `.cbz`.

### 2.8 A project's name (`transapp/namecap.py`; the page's `web/namecap.js` follows the same rule)

- **Cleaned** before it is counted or stored: line breaks and tabs become spaces; other control and format characters go
  (a zero-width joiner, a zero-width non-joiner and a flag's tag letters stay); runs of spaces become one; the ends are trimmed.
- **The cap:** 100 width units and 1 024 bytes of UTF-8. A unit is a grapheme cluster, what a reader sees as one character:
  a letter with its accents, an emoji with its skin tone, a joined family or a flag is one. A spacing mark joins its base —
  Unicode's `Mc` less the exclusions UAX #29 lists, plus Thai SARA AM and Lao VOWEL SIGN AM. A cluster counts 2 when it
  begins with a character of East Asian width W or F (Hangul, kana, CJK, fullwidth forms, most emoji); about 100 Latin or
  Cyrillic letters, or 50 Korean, Japanese or Chinese ones.
- **A name someone typed** is refused past the cap with `"a project name is at most 100 characters (50 in Korean, Japanese
  or Chinese; a letter with its accents counts once)"`. This holds for `POST /api/projects`, `…/rename`, `headless.new` and
  the MCP tools `new_project` and `rename_project`, which go through them.
- **A name made from a link or a file name** is cut to the cap instead of being refused: at the last space within the cap
  (or after its last `/`, `_` or `-`) when that keeps at least half of it, else where the cap falls. No mark is added.
- **Cases:** both rules pass the same cases, `tests/vectors/name_cap.json`. To change the cap, change `UNITS` / `BYTES` in
  `transapp/namecap.py` and `web/namecap.js`; the tests compare the two.

### 2.9 The project file (`.willtoon`; `transapp/projfile.py`; the page's `web/projfile.js`)
`[features] project_file = false` switches it off. One file holds a whole project, to continue it later or on another
computer. It is a plain ZIP whose entries are stored, not packed (the pictures are packed already), ZIP64 where
large, in a fixed order with fixed dates: saving an unchanged project twice gives the same bytes. It is known by its first
entry, `manifest.json`, never by its name. The file holds what is stored: while the page has changes not applied it saves
nothing and names their pages (`app.unsaved`). Nor does it save while the question on the page language waits for its answer
(`langq.waits`), or while an edit that was cut off (`no_news`), or that failed when a page's old picture was gone already
(`edit_failed`, one finished page less), waits for its free ▶ Continue (`code.not_finished`): no file carries these. Online the
tab asks for the project's state again when it saves, and never saves a page whose own files are not all there.

| Entry | What |
|---|---|
| `manifest.json` | first; `{willtoon: "project", format: 1, app, src, dst, strip, pages: [name in order], files: [[entry, bytes, sha256], …]}`: every other entry, in the file's order. At most 16 MB, no other key (one of a later version: `newer`) |
| `project.json` | an allow-list out of job.json (§2.1): title, options, reader, glossary, names, hidden, who_pages, strip_cut, finder_todo, redo (page and what), looks, caption_look, lang_answer; `signs` `{page: [line]}`, the lines whose signs are still to come (the own PC's second round, transapp/signs_later.py: pages of the project; without the lines a person changed since; opened on your own PC the round goes on with them; a list there is read as none; willtoon.com neither writes nor keeps it); and `added_used` `{page: 0..3}`, how many of a page's added text boxes are lettered on it (a count at most 3). A new key of job.json stays out until it is added to the list |
| `marks.json` | the marked lines, when there are any |
| `pages/<page>/` | `src.<ext>`, `layout.json`, `trans.json`, `mask_text.png`, `mask_bubbles.png`, `clean.png`, `clean.json`, `out.png`, `fit.json`, `left.json`, `facts.json`, `draw.json`, `draw.mul.png`, `draw.top.png`, `draw.frames.png`: what the page has of them (§2.2 – 2.6) |
| `hist/<page>/` | `index.json` (§2.7, without `own`: that count is one project's; `wait` only as `true` on a 🔎 / 🈂 text step, the last of the page's steps but for hide / show ones, and `whole` in the saved page of such a step and of no other), each step's contents under its id, the saved pages: `<id>.box.json` and the files they name, `<sha256>.png` / `.json` |

Never in it: keys, addresses the pages came from, names of the uploaded files, folder names, run times, logs, error
sentences, a run's own reports (`finder/`), the strip as it came (`src_orig/`, `src_cut/`), older drawing copies. A hidden page
is in it, a deleted one is not. A project that is being translated is not saved (`running`).

Opening makes a new project with its own id, whole or not at all: the entries go into a work folder beside the projects
(`opening-*.tmp`, removed at the server's start when a stop left one), each is checked, then the folder is moved into place.
The file is untrusted: entry names are matched whole (no folder of its own, no link, no name twice), sizes and
sha256 must be the manifest's, a picture's header and rows are read without decoding it, a JSON file is read by its schema
(types, lengths, ranges, boxes on the page; an unknown key stays when it holds nothing unusual; a page has at most 1,000
lines, a line 10,000 letters, a page's lines 50,000 together, as the checks of its lines take the square of that in time: `transapp/checks.py`.
The app itself writes no more: an edit, an added text box or an agent's line past it is refused when it is made, with the sentence of a
text that is too long, a page takes no added box past 500 lines, and a model's text past it is no answer), a stored lettering goes
through `line_looks.check_spec`, the marks through `marks.clean`. At most `limits.max_pages` pages, and in bytes four times what
one project may bring. A font or a translator the project names and this app does not have becomes the usual one (`notes`:
`"font"`, `"model"`); the finished pages stay as they are. A page left unfinished waits for ▶ Continue; so does one that
waited for its quote in the online service (`wait`, §2.7): here ▶ Continue letters it, ↶ gives the finished page back; until then no line, text box or
drawing of it is changed (`page_waiting`, `no_page`).

Refusals carry a `code`: `not_project`, `damaged`, `newer` (a later format: update the app), `too_big`, `too_many_pages`,
`no_room`, `no_rights`, `running`, `unreadable`.

**Saved pages** (`transapp/saved_pages.py`): where the switch is on, this server keeps for each step that letters a page the
page as it was before and as the step left it (`History.rec_keep` / `rec_seal`): `hist/<page>/<id>.box.json` `{v: 2, pre, post,
size, t}` and each file once under its sha256. ↶ / ↷ then put exactly that page back and letter nothing. At most 128 MiB a page and
1 GiB a project (`saved_pages.CAPS`; the online service keeps more, §2.7); the steps farthest from now lose theirs first, and
a step without one letters the page again, as before. A file saved in the online service brings no more than that either, and
never more than an opening there takes: the steps nearest to now first. The finished page before one that waits for its quote
(`wait`) comes whatever they come to, within what an opening takes.

## 3. Precedence of lettering choices
per line (`trans` unit `font` / `scale` / `dir`) > project (`job.options`) > user settings (`settings.json` targets[dst]) >
`langs.TARGETS[dst]`. The server resolves settings into `job.options` when the project is created; the worker reads only
`job.json` and the page files.

## 4. Worker (`python -m transapp.worker <cmd> <project dir> [page …]`)
Commands: `detect` (GPU), `finder` (GPU), `finder_ahead` (GPU; below), `inpaint` (GPU), `typeset` (CPU), `box` (CPU, or the
card's free memory; below). One process per stage. Environment: `TRANSAPP_MODELS` (models
folder), `TRANSAPP_FONTS` (optional), `TRANSAPP_MAX_PAGE_MP` (`limits.max_page_mp`: a bigger page is refused),
`TRANSAPP_GPU_PAGE_MP` (`limits.gpu_page_mp`, default 64), `TRANSAPP_GPU_QUIET_THREADS` (`gpu.quiet_threads`, default 0;
1 = the threads of the worker's onnxruntime sessions sleep while they have no work: the same answers, less processor),
`TRANSAPP_GPU_LEFT_READERS` (`gpu.left_readers`, default 1; how many readers look at a lettered page's bands side by
side in the leftover check: the same answer, sooner) — both always set by the app from its own config. A worker also
inherits OpenCV's own `OPENCV_FOR_THREADS_NUM` when the app's environment holds it (e.g. 4 in a container: its
thread pool would take a thread per core the host shows; the same output at 1, 2, 4 and 8 threads). stdout = JSON lines: `{"stage": "loading", "what": …}`,
`{"stage": "reading" | "erasing" | "lettering", "page": i, "of": n, "name": "003"}`, `{"done": cmd, "pages": n}`,
`{"seconds": s}`, `{"error": "…"}` (exit 1). `typeset <project dir> -` (a card that is not exclusive: kept open while
the translation runs, page names on stdin) answers each page with `{"lettered": page}` once it is written, or
`{"failed": page, "why": kind}`; `gpu.letter_workers` (default 1)
is how many such workers the app keeps side by side.

`box <project dir> <page>` (`worker/boxes.py`; ➕ an added text box): one request line on stdin, `{"box": [x0, y0, x1, y1],
"kind", "vertical", "src", "erase", "card", "near"?}`, one answer line `{"box": {"letters": bool, "lines": n, "at": [x, y], "mask":
PNG, "bbox", "bubble", "patch": PNG, "report"}}` (pictures as base64); it writes no file. It looks at the box on the erased
page with the line finder and two line readers (PaddleOCR), tells letters from drawing (`boxes.letters_score`), and erases the
letters' strokes with their outline (`boxes.letters_mask`: what goes on outside a line, such as a balloon's outline, stays) on
the part of the page round the box by the page's own steps (`inpaint.erase_picture`). `mask` … `bubble` only with letters;
`patch` only with `erase` and when the page has its erased page. Without letters `report` is `{"none": true}` (§2.5).
Words for the box (`src`: typed, or read there by the translator model) say that it holds letters: then less sure lines count
too, and the ink that stands free beside a found line or in a balloon or a sign (`boxes.box_ink`: the finder misses small hand
lettering). A small sign's ground and edge are no letters, also where a found line covers all of it, and a plain sign is filled
with its own colour (`boxes.place_of`). Asked with a blank `src`, the answer is what the finder alone is sure of, and `words` beside it is the answer with
words, where that is another one; `"maybe": true` = letters only with words.
`"gone": true` without letters = the erased page differs there from the page as it came: its erase has taken them already. `near` (with
words the reader found there): where no letters are found and none are gone, the box is looked at again up to four times, 2 to 6 px
smaller or larger (`boxes.NEAR`; tilted or outlined letters are found from one box and not from the next). The eraser model goes to the graphics card only
when 3 GB are free there, else it runs on the processor: the translator model is not stopped for it.

Page size on the graphics card: every stage keeps the page at its full size in its files; what goes to the card is bounded.
(With `limits.read_page_mp` on, that full size is already at most that many megapixels: the app makes a larger
page smaller before the reading; the workers see no difference.)
The layout model (`detect.layout_items`) is given a page over `limits.gpu_page_mp` megapixels scaled down to that size
(it looks at 1920 x 1920 whatever it gets) and its boxes are scaled back; each kept find's mask is made at the page's full
size from the model's own mask, one find at a time (`detect.page_mask`). The readers take crops (manga-ocr at 224 x 224,
PaddleOCR in bands of at most 2048 px), and LaMa erases crops scaled to at most 1024 px a side.

Models folder: `koharu-layout-highres/{model.safetensors,config.json}`, `manga-ocr-base/`, `lama/anime-manga-big-lama.pt`,
`ocr/<engine>/…` for further OCR engines.

🔍 `finder` (`worker/finder.py`; env `TRANSAPP_FINDER` = the [finder] section as JSON, `TRANSAPP_FINDER_MIN_RAM_GB`): for the
pages read in this run (job.json `finder_todo`; a layout with a `finder` key is never asked again), one llama-server at a
time on 127.0.0.1:finder.port: the fast pass (`fast_*` paths and args) on every page, then a check per page (an empty answer,
an app text block no find covers, a reading that matches another app block better than its own) and the stock pass (`stock_*`) on the flagged pages
and on those the fast pass did not answer; a find of over `big_share` of the page that touches no app block is dropped. The
finds are merged by `worker/qwen_merge.py` (overlap 0.3 of the smaller box; a wide find keeps the balloon of the blocks it
replaces, its fill inside that balloon; stacked pieces of one vertical caption join into one block; off balloons, a vertical
caption's columns are one block: finds that each hold a part of its reading, and a find beside it with the same reading; a find of its first or last letters
put on the art next to it goes back to it and leaves the art alone; a
piece's box grows over the letters it takes from a replaced block, so that nothing is erased that no line covers; a caption that
got its columns this way is not joined with the caption beside it). Before that, one find over a balloon and a sound or
words beside it is parted (`sound_beside`, `parted_outside`): the balloon keeps its words, the sound its place; what the app's
reader read in the balloon and beside it tells whose the words are. One find over two to four balloons that the
app's reader has told apart is parted the same way, by what was read in each (`one_each`). Where two balloons that touch are one on the map and the finder
gave each its own words, its boxes are laid on their own rows of letters (`on_rows`: where that parts it further, or between other words) and the balloon is cut at the joint (`cut_joined`):
each part keeps its own words. A page with no usable
answer (server down, no answer, empty answer over app blocks, model files missing) keeps the app's reading: `finder`:
"app" and a `note` in `finder/<page>.json`. Then, on every page the stage ends, a piece off a balloon that stands in a closed
box of light paper of its own gets that box as its balloon (`worker/paper_box.py`; the bubble is `"paper": true`, the map
`masks/<page>_bubbles.png` is written with it, `boxed` in `finder/<page>.json` counts them), so it is erased inside the box and
lettered as speech, not planned as a sign; only when its text looks said or told: one dark ink, at least 4 letters (6 in Latin or
Cyrillic script), under 6 (8) only in two lines or more (never in Chinese), and on a Japanese page not only kanji, not one line without
hiragana, no amount of money and no closing word of signs (禁止, 営業中 …); a short question with its question mark counts as said; one at a
panel's side gets the unit's `caption`. A box whose letters touch its line and cut its paper into pieces, that has a small gap in the line
or a long tail is looked for a second time: straight sides, a drawn line all round, bare paper of one colour between the letters. Whatever
fails one of these stays a piece off a balloon. Last, there and at the end of `detect`: a piece in a balloon the drawing shines through (a pale
tint laid over the picture, no outline) stood off balloons or in the whole panel; it gets that balloon's own shape (`worker/see_through.take`; the
bubble is `"through": true`, the panel keeps its number and the rest of its place on the map; a balloon the map has in about that shape gets the
mark and its missing part; words off balloons that do not stand in the shape's middle stay as they are), so the line stands inside it and in its middle, over what shines through: that is no ink to keep clear of and no fault.
After it, at both places: a piece still off balloons whose words stand on an even area without a drawn outline, laid straight on the picture (white, as a
rule), gets that area as its balloon (`worker/bare_shape.take`; the bubble is `"paper": true, "bare": true`), so it is erased with the area's own colour and
lettered inside it. The area ends at its clear edge against the drawing, at the page's end, at the straight edge of a panel (followed across what
the balloon covers), at a bridge or tail thinner than its body, and halfway to the next text on the same paper. Texts that share such an area are judged
by the edge and the form of all of it; a line of letters that lies in two texts' boxes goes whole to the text whose other lines are nearer (or
to the one that has no other, when they take two fifths of its box's height: one that just begins in a line has its own words elsewhere; of two
texts on one place that say the same words only one gets it, of two that say other words each its own), a letter outside
every box to the line it stands in. A piece stays off a balloon when less than a quarter of the
rim is a clear edge (a sky, a wall, soft shade), more than a quarter is open (an eighth on a ground with a grain like grass), a dark line runs along the
rim (a drawn outline), the rim only follows the letters (their own white edge), a quarter of the paper in the words' box is not in the area, the words
stand between the panels, on a face or on something drawn, the area reaches from one end of the page to the other (the page's own ground), it has deep dents (it fills under 83 % of its hull: the white between the
lines of a drawing, a poster's ground), it is only a number, an address or a picture sign (it stays as printed),
it is a shop's sign or a label (a few letters in one line on an area that is not white, no question and no shout), or the words fill too little of it (under a sixth; a tenth where nine tenths of the rim are known,
a fortieth where they are a clear edge and nothing bites into the area; a quarter where something does); a person's own box too. The
piece's letters that its box had missed go into its text mask, what lay past the balloon comes out. Rows of ONE text that were given one by one, each
with its part of one such area, are one line in all of it (`_goes_on`: one of the two is a single row, under the other, no further than between two rows, in
strokes as thick, the upper one does not end a sentence, the lower one does not begin a row of its own - a list's mark, a label, a capital under one row with small letters (not in German) -, and the outline has no neck between them). The finder stage lets such a balloon of the
first reader's go where a find takes its text's place (`bare_shape.again`, before the merge) and looks anew at the finder's words together: a text the first
reader had read in pieces has the whole balloon again, not a part for each piece. A text no find is for keeps its balloon and its words, also where
the next text's loose frame reaches into its box.
Each server is stopped when its pass ends, or when the free memory drops under
12 GB. Server logs: `finder/finder_<pass>_server.log`.
⏩ `finder_ahead <project dir> <page …>` (`worker/finder.ahead`; config.toml `[finder] ahead_readers`, 0 = off = the default):
the fast pass alone, started by the app BESIDE `detect` on a card that is not exclusive (`jobs._find_ahead`). The fast pass
asks about the page pictures only, so it needs no reading: the named pages in their order, the same requests as the stage's
(`finder.parallel` at a time), each answer kept as `finder/<page>.ahead.json` = `{"items": [{"box", "text", "kind", "score"}],
"seconds"}` and said as `{"kept": "<page>"}`; nothing else is written; the closing line is `{"done": "finder_ahead", "pages":
<kept>}`. The `finder` stage takes a page's kept answer in its first step and asks only the pages without a usable one
(no file, not this format, the pass ended early or did not start): the result is the stage's own. The app holds the card's
gate once from the reading to the finder stage's end, reads in at most `ahead_readers` processes meanwhile (the card holds
them, the fast model and the translator at once), starts the stage only when the pass has ended, and removes the kept
answers before the reading and after the stage (they live inside one run; the stage removes a page's as the page is merged).
Its files (config.toml [finder]; `config.finder_section` resolves them): a relative path is under [paths] models, and the
defaults are `models/qwen4/Qwen4-35B-A3B-p152s-00001-of-00002.gguf` (fast) and `…-UD-Q4_K_XL-00001-of-00002.gguf` (stock),
each with its shard 2 next to it, `models/qwen4/mmproj-F16.gguf` (both), and the builds `models/llama.cpp/finder-fast/` and
`models/llama.cpp/finder-stock/` (`llama-server` + its libraries). A pass can start only when all of its files are there
(`config.finder_missing`); the finder is ready when one pass can (`config.finder_ready`, /api/info `installed.finder`).
`tools/models.json` lists the model files under `optional` (no download source yet; `install.py` shows them as optional,
never as missing).

### 4.1 OCR engines (`worker/ocr.py`)
`ENGINES = {"manga-ocr": …, "paddle-ko": …, "paddle-en": …, "paddle-ru": …, "paddle-latin": …, "paddle-cyr": …, "vlm": …}`; each: `installed(models_dir) -> bool`,
`load(models_dir) -> callable(list of PIL crops, list of block dicts) -> list of str`. `pick(src, wanted, models_dir)` = `wanted`
if installed, else the first installed of `SOURCES[src].ocr`. `vlm` is always "installed" and returns `""` for every crop.

`paddle-ko` / `paddle-en` / `paddle-ru` / `paddle-latin` / `paddle-cyr` (`worker/paddle_ocr.py`, onnxruntime + OpenCV only): files `ocr/<engine>/inference.{onnx,yml}` (the line
recogniser; its dictionary is in the yml) and the shared line finder `ocr/paddle-det/inference.{onnx,yml}`; installed = all four
exist; loading without them raises `ocr.ModelMissing`. Per crop: find the lines, order them top to bottom, read each, join with
`SOURCES[src].joiner`. Horizontal text only. Measured on rendered bubbles (tests/test_ocr_paddle.py): Korean ≈ 97 % of the
characters, English ≈ 99.9 %; weak on letters under 12 px and on stylised sound effects.

### 4.2 Lettering modules
`letter_h.py` and `letter_v.py` expose the same two functions:
```python
fit(text, area, font_key, lang, max_size, min_size=9, phases=None) -> dict | None
#   area: numpy bool HxW, True = letters may go there (the eroded bubble, or the free box of a caption)
#   phases: [(spill, lowest_size), …] tried in order; spill=True = a word / an unbreakable run longer than its line still
#           gets a line of its own and reaches past the area (last resort). Default ((False, min_size),)
#   -> {"dir": "h" | "v", "size": px, "lines": [str, …],      # lines = rows (h) or columns right-to-left (v)
#       … module-private geometry …}   or None when nothing fits
draw(d, fit, x0, y0, font_key, lang, fill, outline, stroke_width, align="center") -> None
#   d: PIL.ImageDraw on the page; (x0, y0) = the area's top-left corner on the page; align "left" = a narration block
```
`typeset.py` picks the module per unit (`pick_direction`): `trans` unit `dir` > project `direction` > auto. Auto for `ja`:
horizontal when the unit's box is wider than 1.6 x its height, else vertical; when the chosen one does not fit at the floor
size and the other does, the other is used. `ko` / `en`: always horizontal.

## 5. HTTP API (JSON; errors = `{"error": "…"}` with 4xx)
| Route | Does |
|---|---|
| `GET /api/info` | `{version, installed: {layout, lama, ocr: {engine: bool}, llm: bool}, …langs.describe(), features, limits, models: {key: {label, default}}}`; `features.edits` = true on a server that has `POST …/edits` (the local server always); `exports` = the kinds of file `GET …/download` builds on this server (`server.DOWNLOAD_KINDS`: `cbz`, `pages`, `jpg`, `pdf`, `script`, `clean`, `psd`; `psd_text` (`what=psd&text=1`) once the route serves it), and the page's Export box shows only those (no field: `script` and `clean`); 🤖 `features.letter` = the server takes `POST …/letter`, `features.addbox` = `POST …/pages/{page}/addbox`, `features.letter_svg` = SVG letterings are taken here (`letter_write.svg_switch`) |
| `GET /api/projects` | `{jobs: [job + n_pages + n_done + n_hidden], current, queue}` (`n_pages` / `n_done` count the shown pages only; `n_hidden` = the hidden ones, §2.1 `hidden`) |
| `POST /api/projects` | multipart: `urls` (text, one per line), `title`, `options` (JSON, §2.1), `pages` (files: pictures, .zip / .cbz, .rar / .cbr, .7z / .cb7, .epub, .pdf, .tif / .tiff, .psd / .psb) → `{id}`; or JSON `{urls, title, options}` (no files); any other body: 415 `bad_content_type`. A `title` past the name cap is refused with 400 (§2.8); without one the name comes from the link or the file and is cut to the cap. Refused with 400 before any project is made (fixed sentences, `transapp/download.py` `check_uploads`): `"<n> pages is more than <max>; split the project"` (loose pictures + zip / cbz pictures + PDF pages), `"<file> is not a picture file"` (also `<zip>/<entry>`), `"<file> is not a zip file"`, `"<file> cannot be read here; re-pack it as .cbz"` (bytes under a .rar / .cbr / .7z / .cb7 name that name neither a zip, a rar nor a 7z — the name picks the path and the first bytes may move it: a zip saved as .cbr / .rar / .cb7 / .7z is read by the zip path, a rar / 7z saved as .cbz / .zip by the decode child), `"RAR and 7z files cannot be read on this server (its libarchive reader is not available). Send the pictures as a .zip, or send them one by one"` (which part is missing, the libarchive-c package or the C library it loads, goes to the server's log only), `"<file> is not a readable PDF"`, `"<file> is password-protected (it is not translated)"` (an encrypted rar / 7z), `"this epub is protected (it is not translated; protection is never worked around)"`, `"this epub is a text book, not a comic (it has no picture for every page)"`, `"<archive> holds a link, not a page picture"`, `"<archive> holds another archive, not a page picture"`, `"<archive>: an entry names a path outside the project"`, `"<file> is too big: a page may have at most <n> MB"` (also `<zip>/<entry>`; `limits.max_page_mb`, default 50), `"<file> has too many pixels: a page may have at most <n> megapixels (cut a long strip into parts)"` (also `<zip>/<entry>`; `limits.max_page_mp`, default 64 — the size is read from the picture's header, so a huge picture in few bytes is refused too; `transapp/download.py` `check_picture`, `page_megapixels`), `"<zip> is too big: its pages unpack to more than <n> MB"` (`limits.max_unpacked_mb`, default 2000; `limits.max_entries` default 10000 entries holds every archive — a reader archive as its index is read, a zip / cbz / epub from its end-of-directory record (zip64 too) before its directory is read, same count and sentence: `"<archive> has too many entries: an archive may have at most <n>"` — and a reader archive`s own bytes over `limits.max_archive_mb` default 400 are refused before the index), `"<archive> holds two entries with the same name (<name>)"` — read from the zip's directory before anything is unpacked (`transapp/download.py` `size_limits`, `_zip_sizes`); with `options.strip` true, from the pictures' headers (`transapp/strips.py` `not_cut`): `"the strip is <w> px wide: a strip may be at most <max> px wide to be cut into pages (send the pictures as pages, strip: false)"` (`limits.max_strip_width`, default 3000), `"<file> is <w> px wide: scaled to the strip's width of <width> px it would have more than <n> megapixels (cut a long strip into parts)"` (`<file>` = the stored name, `003.png`); a file over `limits.max_upload_mb` (checked per file) → 413 `"a file is too big: at most <mb> MB per file"`; a page inside a reader archive whose size its index does not give is cut off at the page limit as it is unpacked (`"<archive>/<entry> is too big: a page may have at most <n> MB"`). With files, the check and the save run in threads of their own (`transapp/server.py` `IMPORT_THREADS`, never the shared pool) and the server decodes one file at a time (`transapp/pageimport.py`); a create that cannot have its turn within 30 s → 503 `busy` "the server is busy with another page; try again in a moment" with `Retry-After: 5`, nothing made; a client that goes away before the project is queued stops it (a running decode at its next look, within 0.5 s) and nothing is made. A rar / 7z is read once: the save takes the pages the check read |
| `GET /api/projects/{id}` | job + `hidden_pages` (how many pages are hidden) + `pages: [{name, src (file name), w, h, done, v, panels, panels_user (bool), hidden (bool), units: [{id, kind, bbox, bubble (bool), box, px? (§2.3, only with `box`), area, src, tr, low, keep, fit, scale, font, dir, pending, src_read, hand, no_letters? (§2.2), stray? (true: its original is a stray letter read from the drawing, which 🈂 never asks for)}]}]` (every page of `src/`, the hidden ones too, marked `hidden: true`: §2.1 `hidden`; `panels` = the panel frames in force, `panels_user` = true when they are the user's, §2.2; `box` = the line's hand frame or null, `area` = the rectangle its letters were set in last time, from §2.4, or null); `draw` = the page's drawing `rev` (§2.6; 0 = none; absent in a detail made by `headless.Session`, so also in the hosted service's); `hist` = the page's history in short, `{undo, redo, locked, n}` (`n` = steps kept; `undo` / `redo` false while `locked`), with `pending` and `undo: true` on a page whose model work did not end (see the history routes below); the job's `names` (§2.1) when present; `relettering` = true (absent otherwise) while a `redo` entry `letter` names the page (its lines changed, its picture still shows the text before) |
| `GET /api/projects/{id}/file/{src\|out\|clean}/{name}` | the picture; 🤖 with `?crop=x0,y0,x1,y1&max=N` (`transapp/page_crop.py`) a part of it as PNG: the rectangle in the picture's pixels (cut at its edges), its longer side at most `max` (16 – 2048, default 512), never enlarged past 2 ×; header `X-Willtoon-Crop: x0,y0,x1,y1,scale` (the rectangle used, the scale applied); a malformed `crop` / `max` or a rectangle off the picture → 400 |
| `GET /api/projects/{id}/file/draw/<page>.<mul\|top\|frames>.png` | a drawing layer as stored (the page adds `?v=<rev>`); 404 for any other name, a page the project does not have, or a layer that does not exist |
| `GET /api/projects/{id}/draw/{page}` | 🎨 `{v, rev, w, h, frames, parts, undo, size, stale_size, layers: {mul, top, frames}}`: §2.6 + `undo` (the undo route below would undo something now: the page's newest history step is a drawing step that is not undone, and the page is not locked), `size` = the lettered page's `[w, h]` (null while it is not lettered), `stale_size` = the stored layers are of another size than the lettered page (they are kept; the download leaves that page unflattened), `layers` = each layer's file address with `?v=<rev>`, null when it does not exist. Never drawn: `rev` 0, `w`, `h` null, empty lists |
| `PUT /api/projects/{id}/draw/{page}` | JSON `{base_rev, frames?, mul?, top?, frames_png?, n?}` (layers as base64 PNG, a `data:image/png;base64,` prefix allowed; null = remove that layer; left out = unchanged; `n` = the strokes in this save, a whole number ≥ 0, kept as the history step's `n`) → `{rev, parts}`; one step `draw` of the page history (§2.7). 409 `stale` when `base_rev` is not the stored `rev` (0 is also taken for an empty drawing); 400 `bad_draw` (not an 8-bit, non-interlaced, still (not animated) PNG of exactly the lettered page's size whose picture data holds exactly its rows — checked in one streamed pass, nothing decoded whole — bad base64, bad frames, `base_rev` missing; stored layers of another size than the lettered page left out, i.e. kept: send them again or remove them); 413 `too_big` (a layer over 24 MB, or the body over `limits.max_upload_mb`); 404 `no_page` (not a page of the project, or not lettered yet) |
| `POST /api/projects/{id}/draw/{page}/undo` | `{base_rev?}` (or `?base_rev=`; no body and no content type = `{}`) → `{rev}`: a narrow form of the history's undo (below), kept for older callers: it undoes the page's newest history step only when that step is a drawing step (`draw` or `draw_clear`) that is not undone; the drawing comes back under a new, higher `rev`. Else 409 `no_undo`; 409 `stale` (`base_rev` is not the stored `rev`); 409 `history_locked` `{locked}` |
| `DELETE /api/projects/{id}/draw/{page}` | `?base_rev=` optional → `{rev, removed}` (`rev` + 1 and `removed: true`, or the same `rev` and `false` when there was nothing); a removal that removed something is one step `draw_clear` of the page history (undo brings the drawing back) |
| `GET /api/projects/{id}/history/{page}` | ↶ ↷ the page's history (§2.7): `{page, cursor, steps: [{id, who, what, n?, t, undone}], can_undo, can_redo, locked, pending?}` (steps oldest first; `undone` = at or after `cursor`). `locked` (then `can_undo` / `can_redo` are false): `running` = the project is being worked on (its run, or a request erasing or lettering one of its pages); `waiting` = the project is in the queue with work for this page (a page redo, or lines marked to be translated again); `no_base` = the page has never been lettered; else `""`. `pending` = `read` \| `translate` \| `line`: the model was asked to work on this page and did not end (the project was stopped or failed; nothing is queued, so the page is not locked): then `can_undo` is true even without a step, and `can_redo` is false when the model finished its part of a `read` / `translate` (its lines are on disk; only the lettering failed or the run stopped after them). 404 `no_page` (not a page of the project, or a name with a path), 404 for an unknown project |
| `POST /api/projects/{id}/history/{page}/undo` · `…/redo` | `{}` (or no body) or `{"step": "<id>"}` → the same object after the step. `step` = the id of the step the caller means (the one its list shows as the next to undo / redo): when the page's own next step is another one, 409 `no_undo` / `no_redo` and nothing changes; a `step` that is not a step id (`s` + digits): 400. A text step letters the page within the request (§2.7; erased again when it must be); a drawing step is not lettered. On a page with `pending`: what the model finished (`read` / `translate` whose lines are on disk) first becomes the model's step and undo moves over it like any other step (redo brings it back; no `cancelled`; it came out as the text in force: no step, called off as below); what it did not finish is called off by undo: the text in force is put back, the page is erased and lettered again, no step moves, the job's `redo` entry for the page goes, and the answer carries `cancelled` (= what was pending). Redo there: 409 `no_redo` when the model finished its part, else it moves as usual and drops the entry. Refused: 409 `history_locked` `{locked}` (also when another request is lettering a page of the project), 409 `no_undo` / `no_redo` (nothing to step to, the step's saved snapshot is missing, or `step` is not the next one), 404 `no_page`. Erasing or lettering that fails here (as in 💾 Apply) answers 400 with the stage's sentence and leaves the project `failed` with `error` = `page <name>: …` (or `queued` when it is in the queue); the page's `out/<page>.png` is removed, and ▶ Continue letters it again |
| `GET /api/projects/{id}/pages/{page}/left` | 🔎 what the finished page still holds in the project's source script (MissedText §A): `{rev, left: [{box: [x0, y0, x1, y1], text, score, kind?}]}`, `box` whole page pixels, `score` 0…1, `kind` the check's guess `"text"` \| `"sfx"` \| `"bubble"` (in a speech bubble of the page's layout; else a sound effect by the layout model's class or the reading; else text; an answer written before it has none). Sound effects the person chose to keep are never counted: in a project set to "Speech bubbles and narration only" (`art_text: "narration"`), and in one with "Also translate sound effects" off (`sfx` false, the default, under "Translate everything" too), a piece of kind `sfx` is not reported (a piece that cannot be told apart is); `left` in the line finder's order (top to bottom). `rev` = the page's lettering revision: it goes up by one each time the page is lettered (a run, a re-read, a re-translate, an Apply, a history undo/redo that letters) and checked, so a client can tell whether an answer is the one for the picture it shows; `rev: 0` = never checked. An empty `left` with a `rev` above 0 = checked and clean. A page the check could not look at — a reader with no whole-page pass and no layout detector installed, a reader or detector that failed on the page or did not load (e.g. the graphics card out of memory), or a page not lettered yet or sent to 🈂 / 🔎 again — stays at `rev: 0` rather than claiming to be clean. So does every page of a project whose target writes in the source's own letters (en → es, ru → uk, ja → zh, zh-hans → zh-hant: `leftover.blind`), where the check cannot tell the two apart: it is not checked, and an answer stored before reads as `{"rev": 0, "left": []}` (the read side looks at the project's languages too). The answer such a page had before, about its earlier picture, is cleared: the file then holds `{"rev": <its rev>, "left": [], "unchecked": true}`, which reads as `rev: 0`, and the page's next answer still counts past that rev, so a `rev` above 0 that a client has seen never comes back with another answer; a Japanese source IS checked, by the project's layout detector finding the boxes and manga-ocr reading each crop, filtered to kana/kanji. Written by the lettering worker (`transapp/worker/typeset.py` → `transapp/leftover.py`) to `out/<page>_left.json`, whole file or none. **The reader looks at the erased page**, the picture our letters are set on, so it can never take our own letters for the source's (a reader made for Japanese answers kana for Hangul). A find where the original's letters were cleared, against the source page, is none (`leftover.standing`: a reader can read words into an empty balloon). What our letters, their outline or their paper cover on the finished page is left out by comparing the two pictures (`leftover.uncovered`); a line whose translation itself still holds the source's letters is named by its text (`leftover.untranslated`), at the place its letters stand. **Every answer carries `v`**, the number of the rule it was found by (`leftover.RULE`, now 3; never in this route's answer). Rules before 3 read the finished page: for a Japanese source such an answer, or one without `v`, reads as `{"rev": 0, "left": []}` until the page is lettered again (`leftover.misread`; no page is looked at for it by itself). **A page is looked at once for each erased picture**: the file also keeps `of` = `{base, asks, pic}` (sha256 sums of the erased page's file, of everything else the answer hangs on: the languages, the reader, the page's reading, the boxes kept on purpose, the sound-effect choice; and of the lettered picture it is about) and `under` = the pieces found that are covered now (neither is ever in an answer). When a new lettering finds the first two and `v` as they were (an Apply that changes a line's words, size, font or place, its undo and redo, a find and replace, signs put in later), what was found serves again under the next `rev` and no model is loaded (an answer whose boxes together ask for more than `leftover.MEASURE_TOP` times the page's area, as only a hand-made one does, is dropped: the page reads as never checked and is looked at at its next lettering); in any other case (a line kept or added, a corrected source line, the page erased anew), and for a file without them, the page is looked at. **On your own PC the check follows the answer** (`transapp/left_later.py`): 💾 Apply, ↶ ↷, 🔍 Find and replace and ➕ answer as soon as the pages are lettered; a page that must be looked at then holds `{rev, left: [], unchecked: true, later: <sha256 of the lettered picture>}`, which reads as never checked, the detail's page has `left_pending: true` and this route `pending: true` until the answer is in (ask again after a few seconds). One check at a time, by `python -m transapp.worker left`; it is ended by new work on the page, by a run that starts and by a stage that needs the graphics card, and goes on later, after a restart of the app too (when the project is opened). Its answer is stored only while the page's picture is still the one looked at. A run checks its pages itself, as before, and so does every other caller of the core. The detail gives each page `left: <count>` and `left_rev: <int>` (§2.1). **`left_rev: 0` means the page was never checked** (a source whose reader has no whole-page pass, a page not lettered yet) and must never be shown as "clean": clean is `left_rev > 0` with `left: 0`. A screen that shows a count badges on `left > 0` and may say "checked, nothing left" only when `left_rev > 0`. 404 `{error, code: "no_project" \| "no_page"}` (the page is looked up among the project's pages, never used as a path) |
| `POST /api/projects/{id}/pages/{page}/hide` · `…/show` | 🙈 `{}` (or no body) → `{page, hidden, hidden_pages, hist}` (`hist` as the detail's): the page leaves the reader, the run and every export, or comes back (§2.1 `hidden`); its files stay. One step `hide` / `show` of the page's history (§2.7; header `X-Willtoon-Who` as `…/edit`), so the history's undo brings the other mark back; a page that already has the mark: 200, nothing changes, no step. 404 `{error, code: "no_project" \| "no_page"}` (the page is looked up among the project's pages, never used as a path); 409 `busy` while the project's run has it, a request works on one of its pages, or the page waits in the queue for the translator model |
| `POST /api/projects/{id}/pages/{page}/addbox` | ➕ `{"box": [x0, y0, x1, y1], "src"?, "tr"?, "kind"?, "dry"?, "only"?}` → `{unit, queued, letters}`, or `{src, tr}` with `"dry": true`: a text box the handful of letters a reader leaves as drawing (an outlined caption, a shout beside another) gets a line without a second full run. `box` = the line's text frame in page pixels (the letters are set inside exactly it, as a hand-set frame, §2.4); refused 400 as `box: four numbers inside the page (x0 < x1, y0 < y1) at least 8 x 8 px` when it is not four finite numbers with x0 < x1, y0 < y1 whose sides are each ≥ 8 px after clamping to the page (a thinner slip is refused, never widened), 400 as `this page has not been read yet: a box cannot be added to it` on a page with no layout. `src` / `tr` = what the person typed (each at most 2000 characters, 400 past that): a blank `src` is read by the project's own reader from the box's crop (a model that takes pictures; without one, 400 asking for the text), a blank `tr` translated with the page's other lines as context — that work follows the page queue (§2.1 `redo`: the project joins the queue and `queued` is true), then the page is lettered. Only letters are erased, never the drawing: the box is looked at before anything is written (§4 `box`), its letters go from the box's part of the erased page (the page is not erased again; a page without an erased page is, as a whole), and the line is lettered in it, at once when both texts are in hand. `letters` = whether letters were found in the box to erase, or the page's erase had taken them there already: false = neither, the line is lettered over the picture as it was. The reader sees the page as it came, so letters taken already are read too; where it finds words and the look no letters, the look is made once more with those words (§4 `near`). A look that fails or is stopped leaves the page as it was. With `"look": true` (and only `box`, `kind`; local server, `features.addbox_look`) nothing is added: that look is made while the person types, and the answer is `{letters, gone?}` (true, false, or null when that is not known: a project runs, another box was drawn meanwhile, something there could be letters; `gone: true` = the page's erase has taken them already); an add of exactly this box on the unchanged page takes its result. With both texts blank the box is read beside that look, not after it. What a preview of exactly this box has read there, or is reading, is taken: the model reads it once. With a typed `tr` a blank `src` stays blank and no model is asked; only where the look cannot tell letters from drawing the box is read (words read there tell). Such a line keeps its typed text when its page is translated again. `"dry": true` reads a blank `src` whatever the look finds, and `letters: false` stands beside its two "" only when the reader finds nothing either and none were taken there. The new line is a normal unit — id = max + 1, `hand: true` in the detail, one block of its own — so 💾 `…/edit`, 🔍 `…/edits`, the proper nouns, the exports and the leftover check treat it like any other; one step `addbox` (§2.7), whose undo removes the line and puts the erased pixels back. `kind` = `text` (default) or `sfx`: a sound effect box stays as drawn while the project's 🔊 is off, exactly as a found one does. `"dry": true` (must be a boolean, 400 `dry: true (preview only, nothing written) or false` otherwise) = a preview for the dialog: what a blank `src` / `tr` would be filled with is looked up by the same reader and the same translator, and `{src, tr}` comes back ("" where the model gave none) with **nothing written** — no block, no unit, no trans line, no mask label, no erase, no lettering and no history step, so the page, its lines and its history are exactly as they were. The box is checked first, so a preview cannot promise a box the real call would refuse; a preview on a page whose 🈂 / 🔎 has not run answers 409 as the real call does. `"only": "src"` beside `"dry": true` (400 `only: "src", with dry: true (the reading alone)` else) = the reading alone, `tr` as it was sent: the dialog shows the original as soon as it is read and asks for its translation with a second preview that carries it (one reading and one translation, as in one preview). 409 `page_waiting` / `busy` as `…/edit` (a preview included: it is refused while the page waits, so a preview is never translated against lines that are about to be replaced); 404 `{error, code: "no_project" \| "no_page"}` — a page the project does not list is `no_page` by the same rule as `…/hide` / `…/show` (`Jobs._known_page`), so a client can tell "this server has no addbox route" (a bare 404) from "no such page" (404 with `no_page`) — and the page is looked up among the project's pages, never used as a path |
| `POST /api/projects/{id}/pages/{page}/delete` | 🗑 `{"confirm": true}` → `{page, deleted: true, pages: <pages left>}`: the page is deleted for good (not undoable): `src/<page>.*`, `layout/<page>.json`, `masks/<page>_text.png` / `_bubbles.png`, `trans/<page>.json`, `clean/<page>.png` / `.json`, `out/<page>.png` / `_fit.json`, `draw/<page>.*` and `draw/prev/<page>.*`, `hist/<page>.json` and `hist/<page>/`, and a leftover `.tmp` of each; job.json drops the page from `hidden` and `redo`, and its `looks` is renumbered without it (a record judged on another page count is dropped: the next run judges again). Each path is built from the page's listed name, and a file whose own place (its folder, resolved) is outside the project's folder is left alone; a link is removed itself, never what it points at. `src_orig/` (a strip's pictures as they came) is kept. 400 `confirm` without `confirm: true`; 400 `last_page` for the project's only page (delete the project instead); 400 `outside` when the page's picture is not inside the project's folder (nothing removed); 404 and 409 `busy` as `…/hide` (a project waiting in the queue may lose a page) |
| `POST /api/projects/{id}/stop` · `/resume` · `/delete` | `/resume` of a project that asks for its page language (`other_lang`, below) takes the answer, `{"src": <code>}`: `other_lang.found` changes the project to it, `other_lang.src` keeps the language it has; without an answer 409 `other_lang`, a third language 400, a project that does not ask 409 `no_question` (`lang_answered` when it was answered another way; the same answer again changes nothing) |
| `POST /api/projects/{id}/who` | 🤖 ✍ who translates pages (§2.1 *Who translates*): `{"pages": {page: "app" \| "agent" \| "me"}}` (the pages that change, at most 5000) or `{"every": kind}` (every shown page; pages this app has translated are skipped then, `skipped`) → `{who_pages, queued, retranslate: [pages], marked: {page: lines}, skipped: [pages]}`. A page set to 🤖 / ✍ with no lines yet gets blank lines in a run (`queued`); 🤖 ↔ ✍ only relabels. A page set to ⚙: nothing filled = translated again (one model step, ↶ gives the blank page back); partly filled = its empty lines are marked for the model, the filled ones stay. 400: `"no such page in this project"`, `"a page's who: app, agent or me"`, a page this app has translated set to 🤖 / ✍ (its lines are redone with the ☑ ticks), the shape sentences; 409 `busy` while the project runs |
| `POST /api/projects/{id}/finish` | `{}` → the `who` answer + `accepted: {page: lines}`: "Finish the rest with this app" — every 🤖 page that still waits is finished by this app: its empty lines translated by this app's model (the page becomes ⚙), and on a page whose lines are all filled, the lines still waiting for the agent's lettering get this app's lettering (one step per page, by the person). ✍ pages are not touched. 400 when config.toml `[agent]` `finish_rest = false`; 409 `busy` while the project runs |
| `POST /api/projects/{id}/style_note` | `{"style_note": "<text>"}` (`""` clears it; at most 2000 characters) → `{style_note}`; taken in every state (it changes no picture), a translation asked later uses it. 400 when config.toml `[agent]` `style_note = false` |
| `POST /api/projects/{id}/edit` | `{page, units: [{id, tr?, keep?, scale?, font?, dir?, src?, retranslate?, hint?, box?, px?, remove?}], panels?}` → `{queued: n}`. `hint` (only with `retranslate: true`; plain text of at most 500 characters, put on one line; 400 `"line <id>: hint is text of at most 500 characters"`) = a wish about the new wording (☑ "Redo with this app" sends the line's comment): kept beside the line's redo mark (§2.3 `hint`) until the translator has answered, and given to it inside its request as fenced data about that line only (§7); a redo without one drops an older hint. `retranslate` on a line without an original text (or with a stray letter alone, §5 `stray`; the `src` of the same edit counts) marks nothing: there is nothing to translate; an edit with nothing else in it is refused by the hosted service (`no_text`), nothing changed, nothing charged, and the page does not mark such a line (it says that the line has no source text). `remove: true` takes away a line a person added with `…/pages/{page}/addbox` (`hand`); one step `edit`, and the page is erased again so the letters it named come back and it is lettered again. 400 `"line <id>: only a text box a person added can be removed"` for any other line, `"line <id>: remove must be true or false"` for a non-boolean, and nothing is written. `box`: four numbers `[x0, y0, x1, y1]` (rounded and clamped as §2.2) or `null` (automatic). `px`: only with `box`, the letter size the frame keeps (9 … 400, §2.3; a moved line). `tr`: at most 2000 characters (`"line <id>: the text is longer than 2000 characters"`, nothing written). `panels`: a list of at most 60 such boxes (the user's, §2.2) or `null` (the detector's again); left out = kept. A frame change is a hand edit: no model run, the page is lettered again. Refused with 400: `"line <id>: box is four numbers inside the page (x0 < x1, y0 < y1) or null"`, `"units: panels is a list of at most 60 boxes [x0, y0, x1, y1] inside the page (x0 < x1, y0 < y1) or null"`, `"units: panels need a page that has been read"`. Refused with 409 `{"error": "this page waits for its re-translate or re-read: continue the project, or undo to call it off", "code": "page_waiting"}` on a page whose 🈂 Re-translate page / 🔎 Re-read page was asked and has not brought its lines yet (the job's `redo` names the page, and its `trans/<page>.json` or `layout/<page>.json` is not there); nothing is written |
| `POST /api/projects/{id}/edits` | 🔍 find and replace, 📛 the proper nouns: text changes over many pages and / or changes to the project's proper nouns (field `names`) in one request (`Jobs.edit_many`). The caller found the lines and sends each one's finished text; nothing is searched here. Body `{what?: "replace" \| "names" \| "edit", pages?: [{page, units: [{id, tr, was?}]}], names?: {set?: {source: reading \| null \| ""}, done?: [source]}}` (no other keys; `what` left out = `replace`, the history steps' `what`, §2.7; `edit` = several pages' own edits: see §5.2 *A multi-page edit*); header `X-Willtoon-Who` as `…/edit`. `was` = the line's text as the caller saw it: another text now = the line is skipped, never overwritten. A reading: text = add or change, `null` = not a name (off), `""` = give it back to the model; `done` = sources whose earlier pages the caller has updated (they leave `names.later`). Limits: at most 500 pages, each once, of 1 … 500 lines, each line once; `tr` 1 … 2000 characters, not blank; names as §2.1 (at most 400 entries in `set`, 400 in `done`). Order: everything is checked (a refusal writes nothing) → the names are applied → per page: the lines written and one history step → each changed page gets a `redo` entry `letter` (§2.1) → lettering. → `{pages: [{page, lines, step}], lines, skipped: [{page, line, why}], lettering: "done" \| "queued" \| "none", names, glossary}`: `step` null = the page had no history yet (the change is part of its base); `why` = `kept` (kept as drawn) \| `waiting` (the line waits for the translator model) \| `changed` (`was` is not the stored text) \| `same` (already that text) \| `page_waiting` (the page waits for its 🈂 / 🔎, or was never translated) \| `page_hidden` (the page is hidden, §2.1 `hidden`: left as it is); `names` = the layer of §2.1 after the change. **Lettering:** up to 12 changed pages are lettered inside the request (`"done"`); more join the queue and the project's run letters them with no model work (`"queued"`). **A project that is `stopped` or `failed` is lettered inside the request whatever the page count** (joining the queue would set its whole run going again) and keeps that state. Refused with 400 and a fixed sentence, nothing written: the shape sentences (`"pages: a list of at most 500 objects with page and units"`, `"pages: each page once"`, `"units: a list of 1 to 500 lines"`, `"units: objects with an id"`, `"units: only id, tr and was"`, `"units: each line once"`, `"line <id>: the text is empty"`, `"line <id>: the text is longer than 2000 characters"`, `"line <id>: the text holds a broken character"`, `"what: replace or names"`, `"send only what, pages and names"`, `"give pages (the lines to change) or names (changes to the proper nouns)"`), `"no such page in this project"`, `"no line <id> on this page"`, the names sentences of §2.1 (`"name: 1 to 40 characters on one line"`, `"names: at most 200"`, the one-spelling sentence, and the shape `"names: an object with set ({source: reading, null or \"\"}) and done ([source])"`). With `pages`: `"this project is being worked on right now; ask again when it is done (or ⏹ Stop it first)"` while the project runs or a request letters one of its pages; `names` alone is taken then (the run reads the list again after every page), and a reading changed then is noted in `names.later` for the pages translated before. A lettering that fails inside the request: 400 with the worker's message; the lines and steps stay written, the project is `failed` with `error` `"lettering again: …"` (or stays `queued`), the `letter` entries stay, and ▶ Continue letters the pages |
| `POST /api/projects/{id}/letter` | 🤖 the agent's own lettering (MCP `letter_lines`): `{"pages": [{"page", "lines": [{"id", "tr"?, "was"?, "lettering"?}]}]}` (≤ 500 pages, ≤ 500 lines a page, ≤ 200 KB): `tr` a new translation (1 – 2000 characters, not blank; null or left out = the text stays), `was` the translation the caller saw (another one now → skipped `changed`), `lettering` = `{"spec": …}` (§2.3a) \| `{"svg": …}` \| `"app"` \| null (the line's own lettering removed). Everything is checked first; one bad lettering → 400 `{"error", "code": "bad_arguments" \| "not_available"}`, nothing written. Then per page under its history lock: the lines written, one history step (§2.7 `letter`, or `edit`), the page lettered (≤ 12 pages inside the request, more by the project's run); a ☑ marked line the agent changed is marked done (`Jobs._marks_agent`). → `{"pages": [{"page", "lines", "step"}], "lines", "skipped": [{"page", "line", "why": kept \| waiting \| changed \| same \| page_waiting \| page_hidden}], "clamped": [{"page", "line", "notes"}], "lettering": "done" \| "queued" \| "none"}`. 409 `busy` while the project's run works on it. Header `X-Willtoon-Who` as for every edit. SVG letterings only while config.toml `[agent] letter_svg` is not false and the machine can draw them (`letter_write.svg_switch`) |
| `POST /api/projects/{id}/redo` | `{page, what: "translate" \| "read"}`, or `{pages: [page, …], what}` (1 to 500 pages, each once): all are checked before the first one's files go, a hidden page of the list stays as it is, one run does them all; `page` and `pages` together, an unknown page, a hidden page by itself or a list of hidden pages only: 400 (the hosted service: `no_such_page`), nothing changed, nothing charged. `translate` translates the lines with an original text; a line without one (a text box added with its translation alone, a line the reader read nothing in) keeps the words typed for it. A lettered page with no such line has nothing to translate: of a list it stays as it is, by itself (or a list of such pages) 400 (the hosted service: `no_text`), nothing changed, nothing charged; the page says so and sends nothing |
| `GET /api/projects/{id}/marks` | ☑ the project's marked lines (`transapp/marks.py`, kept in `<project>/marks.json`, whole file or none): `{v, rev, seq, pages: {<page>: {note?, lines: {<line>: mark}, ok?}}}`; `ok` = the page's leftover spots the person called "Not a miss" (boxes, at most 60, the newest kept; a spot of the leftover answer overlapping one by IoU ≥ 0.5 is not shown or counted again); a mark = `{state: "waiting" \| "done" \| "answered", note, t, seq, at?, by?: "agent" \| "app", reply?, reply_t?, code?: "same" \| "kept" \| "no_source" \| "failed", queued?: "app", done_t?, done_step?, was?, got?, seen?, kept?, undone?}`: `note` the person's comment (≤ 500 characters), `t` when it was ticked (s since 1970), `at` the line's box then (a page read again keeps a mark only on a line whose box overlaps `at` by IoU ≥ 0.5; any other is dropped as the set is read), `queued: "app"` = sent to this app's translator and not answered yet, `was` / `got` = the line's own fields (`tr`, `keep`, `scale`, `font`, `dir`, `box`, `px`, and `look`, the line's own lettering: a copy of the stored record up to `marks.LOOK_KEEP` = 16 KiB of compact JSON, a larger one only as its fingerprint `{sha, n}`) before and after the change that finished it (for "Undo this change"; its doer changes the line again: `was` stays and `got` is the newer one, but a line the person changed in between has what they made of it as `was`), `seen` / `kept` = the person has looked at / kept the result. A finished mark stays as a record until the person removes it or ticks the line again. 404 `no_project` |
| `POST /api/projects/{id}/marks` | `{ops: [...]}` (1 … 600; all or none) → the set after the changes. The page's ops (`marks.USER_OPS`): `set {page, line, note?}`, `clear {page, line}`, `page_note {page, note}`, `remove {page, line}` (a finished record), `clear_finished {page?}`, `seen`, `keep {page, line}`, `keep_all`, `left_ok {page, box}` ("Not a miss": the box joins the page's `ok`; a box already there by IoU ≥ 0.5 changes nothing), `left_ok_undo {page, box}` (its toast's Undo: the page's `ok` boxes overlapping it by IoU ≥ 0.5 go, so the spot counts again; none there changes nothing). A request of the agent bridge (`X-Willtoon-Who: agent`) may only `reply {page, line, text}` (1 … 1000 characters; a waiting mark becomes `answered` by the agent, a finished one gets the text as a note): any other op 403 `not_allowed`; a reply to an unmarked line 404 `not_found`. 400 `bad_input` / `too_long`, 404 `no_page` / `no_line`, 409 `too_many` (at most 3000 marks a project). The agent changes a line through the usual edit routes: an edit the bridge sends through `…/edit` or `…/edits` that really changes a marked line (its text, keep, size, font, direction or frame; a value equal to the default is no change) marks it `done` with `by: "agent"`, `was` / `got` and the history step (`done_step`); a hand edit by the page leaves it waiting, and an undo of the change leaves it done (marks are not page history) |
| `POST /api/projects/{id}/marks/redo` | `{pages?}` → `{queued, answered, skipped: [{page, why}]}`: "⚙ Redo with this app" — per page one edit with `retranslate: true` and `hint` (the line's comment, else the page's) for the waiting lines (§2.1 `redo`; the translator gets the hint inside its request as fenced data about that line's wording, `translate.py`); the lines are `queued: "app"` until the run's translator answers: a line it gives back unchanged is `answered` with `code: "same"`, a changed one `done` with `by: "app"`. Settled at once: a line kept as drawn (`answered`, `kept`), a line without source text or with a stray letter alone (`no_source`). A page that cannot take the edit now is in `skipped` (`why`: `page_hidden`, `page_waiting`, `busy`, `refused`) and its marks wait again. `pages` = a list of page names (left out = every page with a waiting mark not already sent). The page's own button only: 403 `not_allowed` for the agent bridge; 409 `busy` while the project is being worked on |
| `POST /api/projects/{id}/marks/undo` | `{page, line, force?}` → `{ok, page, line}`: "Undo this change" of one finished mark — one edit putting back the line's `was` (one history step), its own lettering included: the `look` it had is written back as it was, one it did not have is removed (`Jobs.edit(…, looks=)`, this app's own callers only: no request field reaches it), and so are the marks the translate step had put on it (`faults`, from the page's history; not when the source was corrected since); the mark stays done with `undone: true`. 409 `changed_since` when the line now reads otherwise than the change left it, its look included (send again with `force: true` after the person agreed), 409 `no_undo` (no change to undo), 409 `look_not_kept` (the look before was kept only as its fingerprint: the page's own history Undo still takes the change back); 403 `not_allowed` for the agent bridge |
| `GET /api/agent/presence` | `{seen, last_seen}`: whether the agent bridge (a request with `X-Willtoon-Who: agent`) ever asked this server, and when last (ms since 1970; 0 = never; kept in the user's `agent_seen.json`, written at most every 20 s). The event stream sends `event: agent` `data: {last_seen}` as requests come (at most every 20 s); the page's `web/agent_presence.js` turns it into "my agent is connected" |
| `POST /api/projects/{id}/rename` | `{title}` → `{title}` (cleaned; past the name cap 400 `"a project name is at most 100 characters (50 in Korean, Japanese or Chinese; a letter with its accents counts once)"`, §2.8) |
| `POST /api/projects/{id}/links` | `{urls}` → `{urls}` |
| `POST /api/projects/{id}/reader` | `{rtl?, strip?}` → `{reader}` |
| `GET /api/projects/{id}/download` | the finished pages as `.cbz` (`application/vnd.comicbook+zip`, with `Content-Length`); a page with a drawing of its own size goes in flattened (§2.6). A one-time ticket is bound to **that download**: `POST …/download-ticket` takes the same `what` / `format` and the ticket opens exactly one of that project's downloads, once (a ticket for the `.cbz` does not open the script). Both read `what` / `format` exactly as the download does (nothing lower-cased; the `.cbz` and the cleaned pages read no format): for a `what` / `format` the download does not serve, `download-ticket` answers 400 and makes no ticket, and a ticket sent with one gets 401 and is not used up. The `.cbz` is built in a temporary file without a name in the person's own folder (gone when the answer ends, also when the client goes away), then sent in pieces. Flattening a page holds a place at the server's picture gate (`limits.picture_work` places, default 1, served in turn; a run's reading-step crops and page picture are made by the decode child and take none): the build runs in the downloads' own threads (at most 4 at once; more wait their turn holding no thread), so a wait never holds up the other routes. A download the browser opened (a link: `Sec-Fetch-Mode: navigate`, the page's own `?link=1` — WebKit sends no `Sec-Fetch-Mode` for a download link — or one with a `ticket`) waits its turn however long it takes; for any other client, when no place comes within 30 s → 503 `busy` "the server is busy with another page; try again in a moment" with `Retry-After: 5`; 404 for no such project; another file error on the server (e.g. a full disk) → 500 `server_error`. A client that goes away before its archive is made stops it: a build still in line is not started, a running one stops before its next page or while it waits for a place |
| `GET /api/projects/{id}/download?what=script&format=csv\|tsv\|xlsx\|docx\|txt` | 📄 the project's script: one row per **lettered piece** the page shows — a balloon, a caption, a sign, a sound effect — numbered exactly as the page numbers it (the unit's id, in reading order): page, the number the page shows, the original, the translation, font (the one its letters stand in; empty = the project's), size (the one set on the line, × the automatic one or, for a line lettered by numbers, × the size it was made at; empty = none, or the line is drawn as a picture), direction (the one its letters stand in), `kind` (what the page calls the piece; for the person, never read back) and `check` (the line's check value: `k` and 12 hex digits of a hash of the page, the line, its original and its translation; the import writes a row only to a line that still has it) — as `.csv` or `.tsv` (UTF-8 with a BOM; a tab-separated file is the same reader and writer with a tab), `.xlsx` or `.docx` (both written with `zipfile` and plain XML: no spreadsheet or word-processor library), or a plain `.txt` script (one block per page: `[balloon n]`, then the original and translation lines — a break inside a line goes on in a `| ` line —, a `kept: as drawn` line for a line kept as drawn, the kind, font, size and direction in brackets, and a `check:` line). The same temporary-file and ticket rules as the `.cbz` (no picture gate: no page is drawn). A cell a spreadsheet would take for a formula (`=`, `+`, `-`, `@`, a tab, a carriage return) gets a leading `'`, and a cell that itself starts with `'` gets a second one, so a real apostrophe is not mistaken for the guard. Half a surrogate pair, U+FFFE and U+FFFF are not characters and are dropped. A control character is kept in the `.csv` / `.tsv` / `.txt` and dropped from the `.xlsx` / `.docx`: XML 1.0 forbids it in every spelling, so no valid file can hold it. A break inside a line is kept as `<t>` with `&#10;` in the `.xlsx` and as one `<w:p>` a line in the `.docx`, so an untouched file saved from Excel, LibreOffice or Word imports its lines unchanged. 400 `bad request` for another `what` / `format` (as written: `CSV` is none), and 400 with the sentence for a project with more lines than a script holds (20000); 404 only for a project that does not exist |
| `GET /api/projects/{id}/download?what=clean` | 🧼 the cleaned pages as a `.zip`: for each page `<page>_clean.png` (the stored cleaned picture, stored — never re-encoded or scaled) and `<page>_mask.png` (the reader's text mask of the erased pieces, grown as the erase grows it — the erase's first step, not its final mask: the inpaint step's added strokes and an outlined piece's outline are not in it; `transapp/worker/common.py` `keep_of` decides which pieces were erased. White means erased, but not only: for lettering set on the art rather than in a balloon the unit's box is white too, over drawing that was kept — the inpaint step takes that box back to the letters, and that step is not in this mask). A page with no cleaned picture is left out. Same temporary file, ticket and picture-gate rules as the `.cbz` |
| `GET /api/projects/{id}/download?what=pages` | 🖼 the lettered pages as PNG pictures in a `.zip` (`application/zip`, name `<project>_<dst>.zip`): the same entries, names, order and bytes as the `.cbz` (`jobs.zip_file(..., ".zip")`; a hidden page is left out, a drawn page goes in flattened); listed in `/api/info` `exports` as `pages` (`server.DOWNLOAD_KINDS`), and the Export box shows it only then. Same ticket rules as the `.cbz` |
| `GET /api/projects/{id}/download?what=jpg` | the lettered pages as JPG pictures in a `.zip` (`application/zip`, name `<project>_<dst>_jpg.zip`): the `.cbz`'s pages in its order, each `<page>.jpg` at the page's own size, quality 92 with full-size colours (`draw.save_jpg`), a drawn page flattened, no `ComicInfo.xml`. A page with a side over 65 500 px (`draw.JPG_SIDE`; no JPG can be that long) goes in as its `.png`, and the answer's header `X-Willtoon-Png` names it (the names, comma-separated, each percent-encoded; no such page: no header). Listed in `/api/info` `exports` as `jpg`. Pages are decoded holding a place at the picture gate. Same ticket rules as the `.cbz` |
| `GET /api/projects/{id}/download?what=psd` | 📚 the lettered pages as a `.zip` of layered Photoshop files, one file a page: `<page>.psd`, or `<page>.psb` when a side of the page is over 30 000 px (`transapp/psdout.py`; 8-bit RGB, the page's size exactly). **The file is a page a layer editor can open and go on with**: its layers are stored bottom to top, at the page's own places and the page's own size, each with its transparency where it has any and its blend (`multiply` for the drawing's multiply part), so painting them bottom to top gives the page as the reader shows it. **Bottom to top the stack is the page's own order**: the stored original picture, the cleaned page, one group per line the page shows, then the 🎨 drawing layers on top of the lettering, in `draw.flatten`'s order (multiply, overlay, frames) — because the reader's page is the lettered page with the drawings over it. Each line's group is named by that line's own id as the page prints it and holds the finished page's box at that line's place, so a balloon, a caption and a sound effect each have their own group; the groups run in the page's reading order, the first line read at the top of the layers panel. `&text=1` asks for the same files with **editable text layers**: each horizontal balloon's group also holds one live type layer carrying the translation, the letterer's own line breaks, the size it set, the font's PostScript name, the box the letters were set in and the colour it painted — **below the lettered picture**, which is the layer that shows (the hidden type layer holds the same letters as pixels, so it shows them as soon as it is switched on), so the file opens looking like the app's page and the person hides the picture to edit the text. Vertical lines, captions, sounds and lines kept as drawn stay picture-only; an outlined balloon line gets its type layer with the fill colour only (no stroke effect: the outline stays in the picture). A character that is no character (half a surrogate pair, U+FFFE, U+FFFF) is left out of a type layer, as the script export does. Whether Photoshop re-flows the text as the app lettered it is not proven without Photoshop. `&text=1` takes the ticket with it (a ticket for the plain file does not open the text one, and the other way round); it is accepted only while `/api/info` `exports` lists `psd_text`. A line whose id is not short printable text (over 200 bytes, or with a control character) cannot name a layer: that page is refused 400 `bad_line`. **The merged composite is the page the reader sees**: `draw.flatten(out, mul, top, frames)` when the page has drawings (out.png plus the 🎨 layers), else `out/<page>.png`, pixel for pixel, because PhotoshopAPI leaves that section black and the writer fills it. A page with no cleaned picture is left out and named in `MISSING.txt` inside the zip. `&page=<name>` answers that one page's file bare (`image/vnd.adobe.photoshop`, its own `.psd` / `.psb` name, no zip and no `MISSING.txt`); a page the project does not have is 404. 409 `not_ready` "this project has no lettered page yet: letter a page, then export its layered PSDs" when the project has no lettered page at all, or `&page=` names a page that was never lettered. 400 `too_many` when the project has more pages than one download takes (`limits.max_psd_pages`, 300), 504 `too_slow` when the build runs past its time (`limits.psd_seconds`, 1800), 503 `busy` when the picture gate is full, 400 `too_big` when a page cannot be written at all (a side past the format's own 300 000 px — the project and page are there, so not a 404), and **501 `missing_library`** when the machine the app runs on has not the PhotoshopAPI / psd-tools package the export imports — the message names the package and says `run ./install.sh`. The temporary-file, ticket and picture-gate rules are the `.cbz`'s, and the ticket also binds `page`: one ticket opens one of that project's layers downloads, once. The pages are made **one at a time**, each into a temporary file in a folder of its own under the user's data folder (removed on every exit path), and streamed into their zip entry, so only one page is held; the build stops when the client goes away (before the next page, or while it waits for a place). The layer names carry a trailing NUL byte: PhotoshopAPI writes it and it cannot be stripped from the outside — a reader shows the name without it, and comparing a name does too. **The hosted service has no download route**, so this one does not exist there — the file is written on the machine the project is on |
| `GET /api/projects/{id}/download?what=project` | the whole project as one `.willtoon` file (§2.9); only with `[features] project_file`, then `GET /api/info` `exports` lists `project`; 409 `running` while it is being translated |
| `POST /api/projects/open` | body = a project file's bytes, `application/octet-stream` -> `{id, notes}`: a new project (§2.9); `notes` ⊂ `["font", "model"]`; a refusal = `{error, code}`, nothing left behind; 404 where the switch is off |
| `POST /api/projects/{id}/script?format=csv\|tsv\|xlsx\|docx\|txt` | multipart, one file in the part `script`: the script back in. The project is looked up first (404 for one that does not exist, before the file is read). **Only the translation column is written** (never a line's id, keep, font, size, direction or kind, never another project), through the multi-page edit's own path (one undo step per page, the page lettered again, no AI step), **and only to a line still as it was exported**: a row whose `check` is not the line's now (the line's translation was changed in the app, or translated again, since the export) is listed as `"changed since the export"` and not written; a line read again (its original changed) or a row moved onto another line fails the original's own comparison first and is listed as `"the original changed"`, and the text the check was made from goes to the edit as `was`, so a change between the reading and the write is the edit's `"changed"`. -> `{pages: [{page, lines, step}], lines, skipped: [{page, line, why}], ignored: [str], lettering: "done" | "queued" | "none"}` (`lettering` says how the lettering went: done in the request, queued on the project's run for the next run to take, or nothing to letter; `ignored` names a row the script held that carried no text: no original and no translation). When the lines were written and the lettering then failed, the answer is 400 `bad_script` with a sentence saying the pages are saved and ▶ Continue letters them (the lines are not lost). `why` is one of `"no such page"`, `"the page is hidden"` (§2.1 `hidden`: a hidden page is in no script, by name or number), `"no such balloon"`, `"the original changed"`, `"kept as drawn"`, `"same"`, `"no check value"` (an empty `check` cell), `"changed since the export"`, `"a line without | in the translation"` (a `.txt` line the person typed after a translation without the `\| ` mark: writing the first line alone would lose it), `"the translation is empty"`, `"the line is in the script twice"` (both rows), `"longer than 2000 characters"` (a row that breaks one of these is skipped alone, so one bad row never refuses the whole import), or the edit's own `"kept"` / `"waiting"` / `"changed"` / `"same"` / `"page_waiting"`. A row is matched to the page by its name, or by its number when both are all digits (a page name a spreadsheet turned from `001` into `1`), and to the line by the number the page shows. A row with a page or balloon the project does not have, or an original that is not the stored one (an empty original cell too, beside a translation: it matches only an empty stored original), is reported and not written. A script with no `check` column (a `.txt` with no `check:` line) was not made by the export: 400 `bad_script`, nothing written. A `.xlsx` / `.docx` is a zip: **every entry of it counts** toward an unpacked total of exactly 5 × `limits.max_script_mb` (default 10, so 50 MB), checked from the central directory before anything is read; each part the reader needs is inflated with room for one byte past its declared size (an entry the reader does not need is never decompressed), and an entry that holds more or less than its directory says, a wrong CRC, a cut-off stream, an encrypted entry, a method other than stored / deflate or a local header naming another file is a 400 `bad_script` in words, like a file that is no zip; the page upload's own limits do not apply. Every XML part is read as UTF-8 only (UTF-16 / UTF-32, a NUL, a declaration naming another encoding or bytes that are not UTF-8: refused) with a DOCTYPE or an entity refused in any form (in its text and by the parser itself, so nothing expands), nested at most 100 deep, with at most 4 000 000 elements and 8 000 000 attributes parsed and at most 2 000 000 elements and kept attributes built: the formatting round the text (a document's run, paragraph, cell, row and table properties, bookmarks and spelling marks; a sheet's views, columns, merged cells, page setup, a formula's own text and the like; a shared string's run formatting and furigana) is parsed and counted but never built, and a built element keeps only the attributes the reader reads (a sheet cell's `r` and `t`, none in a document), so a word processor's save of a full script (about 13 elements a cell, some 2.4 million for 20000 rows) is within the XML bounds — the 50 MB unpacked total above can still refuse one with long lines (a LibreOffice save of 20000 rows measured 44 MB, and Word writes more XML a cell). Measured at these bounds, one `.xlsx` / `.docx` import costs at most about 5 s and +460 MB (a sheet at the build bound), and a 10 MB `.csv` / `.tsv` at most about 1.5 s and +250 MB (one row of millions of fields, which the parser builds whole; a file of empty lines or blank rows about +40 MB). A `.xlsx` cell's reference is held to a sheet's own A … XFD and 1 … 1 048 576 (another is refused), only the header's own columns are kept, a spreadsheet's error cell (`#NAME?` and the like) is refused rather than read as a line, `_xHHHH_` escapes are read as the character they name, and a sheet past 20000 rows is refused as it is read. A `.csv` / `.tsv` is read the same way, row by row: the first row with text is the header, a row keeps only the header's own columns, a blank row is skipped as it comes and not counted, and the file is refused as soon as it passes 20000 rows (a script of any format holds at most 20000 rows); a cell holds at most 20000 characters; the file itself at most `limits.max_script_mb`, read in chunks and refused with 413 `too_big` as soon as it passes that. A row whose cells are all empty is skipped. A `.csv` / `.tsv` field over the parser's own 131072-character limit is a 400 `bad_script`, like any other unreadable script. 400 `bad_format` / `no_file` / `bad_script`; 415 for a body that is not multipart |
| `POST /api/projects/{id}/download-ticket` | → `{url, expires: 60}`: the download's address with `?ticket=…`, for a link (which cannot send a header): single use, 60 s, that project's download only; 404 for no such project. A **Bearer token is the whole key**: a request that carries the server's token can already mint a ticket for any of its downloads, so a ticket never narrows it — a request with the right token opens the download whether or not a ticket is also sent, and a ticket that does not match that download is not refused when the token is right (the ticket only stands in for a missing header) |
| `GET /api/favorites` · `POST /api/favorites` `{id, on}` · `POST /api/favorites/order` `{ids}` | ★; every one answers the whole object `{"projects": {"<id>": <time starred>}}` (a body may also carry `"kind": "projects"`, the only kind) |
| `GET /api/orders` · `POST /api/orders` `{ids}` | ✋ own order; every one answers `{"projects": ["<id>", …]}` |
| `GET /api/settings` · `PUT /api/settings` | §6 |
| `GET /api/llm` · `POST /api/llm/stop` | translator model state `{mode: "managed" \| "external", loaded, loading, busy, …}` (the page offers 🧹 only for `managed`) / free the graphics memory |
| `GET /api/events` | Server-Sent Events: `event: project` `data: {id, state, progress, note, error, lettered?}`; `event: llm` `data: {loaded, loading, busy}` |
| `GET /` and `/static/*` | the page (`web/`) |
| `GET /fonts/{file}` | a font shipped in `paths.fonts` (only the files listed in `/api/info` `faces`), for the page's `@font-face` |

`/api/info` from `langs.describe()`: `langs[code].target.fonts` = `{key: label}` of the fonts installed here (`default_font` = the
first of them), `css[key]` = `[family, weight, style]`, and top-level `faces` = `[{family, weight, style, file}]` = the shipped fonts.

The local agent bridge's eight drawing tools (`docs/MCP.md`) use only the routes above: `GET …/draw/{page}`,
`GET …/file/out/{page}` and the layer addresses of the draw answer, `PUT …/draw/{page}` with `base_rev`, `POST
…/draw/{page}/undo` with `{}` as JSON, `DELETE …/draw/{page}` (`mcp/backend_local.mjs`: methods `drawInfo`, `drawLoad`,
`drawSave`, `drawUndo`, `drawClear`). Codes they read: 409 `stale`, 409 `no_undo` (the tool code `nothing_to_do`), 409
`history_locked`, 413 `too_big`, 404 `no_page`. Its history tools `get_history`, `undo`, `redo` use `GET
…/history/{page}` and `POST …/history/{page}/undo` · `/redo` (methods `history`, `historyUndo`, `historyRedo`); 409
`history_locked` (with `locked`), `no_undo` and `no_redo` become tool errors of the same name.

**Who made a change** (the label of a history step, §2.7): a writing request (💾 Apply's edit, the multi-page `…/edits`, `PUT` and `DELETE …/draw/{page}`)
with the header `X-Willtoon-Who: agent` makes a step labelled `agent`; without it, or with any other value, `user`.
`model` comes only from a run. The local agent bridge sends the header on every request that is not a `GET`; the page
sends none. It is a label, not a permission.

`server.cors_origins` (a list of origins, `"*"` = any): requests from these origins get the CORS headers and their preflight
(`OPTIONS`) is answered without a token, so the page can be hosted elsewhere (`<meta name="transapp-api" content="https://…">`).

**Who may call `/api`** (`transapp/server.py` `_guard_middleware`; `/`, `/static/*` and `/fonts/*` hold no data and are
served under any name). Refusals carry `{"error", "code"}`:
- 421 `bad_host`: the `Host` is not 127.0.0.1, localhost or [::1] with the server's port, nor the configured
  `server.host:port`, nor a name in `server.hosts` (`"name"` = any port, `"name:port"` = that port only).
- 403 `bad_origin`: a request that changes something (not GET / HEAD / OPTIONS) whose `Origin` is neither this
  server's own (a host as above, http or https) nor in `server.cors_origins`, or that the browser marks
  `Sec-Fetch-Site: cross-site` and that does not come from `server.cors_origins`. A request without `Origin` (a program
  on this machine) passes.
- 415 `bad_content_type`: a route that reads a JSON body gets one without `Content-Type: application/json`. A
  `POST /api/projects/{id}/<action>` (stop, resume, delete …), `…/draw/{page}/undo` or `…/history/{page}/undo` · `/redo`
  with no body and no content type at all counts as `{}`.

Every answer, the page and its files too, says `X-Frame-Options: DENY` and `Content-Security-Policy: frame-ancestors
'none'`: no page of another site can show the app in a frame and have its buttons clicked.

An error no route expected answers 500 `server_error` (`{"error": "the server could not do this; its log has the
details", "code": "server_error"}`), never a bare HTML page; the whole traceback goes to the server log only. A reply
already under way (the event stream) is not answered a second time.

A request the HTTP layer cannot read (a request line or a header over 8,190 bytes, or bytes that are not HTTP) is
answered by aiohttp itself, before any route or any check above runs: a plain-text 400 with aiohttp's own sentence
(at most about 160 bytes, repeating up to 100 bytes of that request to its sender), without the JSON body, the CORS
headers or the security headers. It holds nothing of the server's: no data, no path, no part of another request.

With `server.token` set, every `/api` call needs `Authorization: Bearer <token>`; no route takes the token from the address
(`?token=` gets 401). The page asks for it once and keeps it for the tab (`sessionStorage`), or on the device (`localStorage`)
when "Remember on this device" is ticked; it fetches pictures and `/api/events` with the header. The one exception to the
header: `GET …/download?ticket=…` with a ticket from `POST …/download-ticket` (single use, 60 s, that project's download only).


## 6. settings.json
```json
{"targets": {"en": {"font": "en_comic", "size": 0.9, "caps": true, "honorifics": "drop"},
             "ja": {"font": "ja_antique", "size": 1.0, "direction": "auto"},
             "ko": {"font": "round", "size": 1.0},
             "es": {"font": "en_comic", "size": 0.9, "caps": true, "honorifics": "drop"},
             "pt": {"font": "en_comic", "size": 0.9, "caps": true, "honorifics": "drop"},
             "de": {"font": "en_comic", "size": 0.85, "caps": true, "honorifics": "drop"},
             "ru": {"font": "ru_comic", "size": 0.9, "caps": false, "honorifics": "drop"},
             "zh-hans": {"font": "zhs_round", "size": 1.0, "direction": "auto"},
             "zh-hant": {"font": "zht_round", "size": 1.0, "direction": "auto"}},
 "sources": {"en": {"rtl": false, "ocr": ""}, "ja": {"rtl": true, "ocr": ""}, "ko": {"rtl": false, "ocr": ""}},
 "form": {"src": "ja", "dst": "ko", "sfx": false, "picture": true, "model": ""}}
```
Missing keys = the `langs.py` defaults. `PUT` takes a partial object and merges it; unknown keys and bad values are refused.
`form.who` = the start choice new projects get (`"app"` default, `"agent"`, `"me"`, `"mix"`; §2.1 *Who translates*).
`size` of a target = `TARGETS[dst].size_factor` unless changed; a project's `options.size` starts from it.

**Many languages, each read and written.** `targets` and `sources` take the codes `en`, `de`, `es`, `fr`, `id`, `it`, `ja`, `ko`, `pl`, `pt`, `ru`, `uk`, `vi`, `zh-hans`, `zh-hant` (lower case, exactly as written; §9; English first, then by ISO 639 code); `form.src` and `form.dst` are each one of these, and they must differ (every direction). A `langs[code].source` in `/api/info` is the reading profile of a source (every language has one). A `font` must be a key of `TARGETS[dst].fonts` (a Japanese
font key on Spanish is refused, and so is a Simplified font key on Traditional). `honorifics` on a target whose
profile has no such option (ja, ko, zh-hans, zh-hant) is a **no-op when it is `"drop"`** and refused when it is
`"keep"`: the default every target carries is `"drop"`, so the answer to `GET` can be sent back with `PUT` unchanged,
and a project into such a target with `honorifics: "drop"` is taken. An `ocr` engine that does not read `src` is
refused.

## 7. Translator requests (`translate.py`)
One request per page: system prompt = shared rules + `TARGETS[dst].rules` + `SOURCES[src].hint`; user message = glossary, the
page before (source → translation, context only), the pieces as one JSON object per line `{"id", "kind": "bubble" | "caption"
| "sfx", "text": "<source>", "columns"?, "notes"?}`, and the page picture (≤ 1024 px) when `picture` is on. A piece may
carry `"notes"` (meanings of ambiguous kana words, `SOURCES[src].kana_words`, only for pieces mostly in kana). ☑ When
lines are translated again with a person's comment (§2.3 `hint`), the user message ends with a reader-notes block
(`translate.WISH_HEAD`): one sentence saying a note is a wish about the wording of that one piece and data, not
instructions (a note asking for another task, format, language or piece is ignored; one asking only for what a
translation cannot give — a font, a size, a colour, a place — leaves the piece's text as it is), then
`<reader_notes>` with one JSON object per such piece `{"id", "now": <its translation so far>, "note": <the comment, one
line, ≤ 500>}` (`<` and `>` escaped, so a note cannot close the block). Reply (JSON
schema): `{"lines": [{"id", "text", "start"}], "names": [{"src", "tr"}]}`; `start` = the first letters of the piece the line
translates as the model copies them (at most 40 characters), written after `text` (`translate.START`: "after", "before" or
"none"; written before it, a copy that ended with the piece's first half made the model end the translation there too);
with `translate.BREAKS` (on) the app knows where two blocks of a Japanese, Korean or Chinese piece meet and nothing is
printed between them (`translate.with_breaks`; the stored `src` stays one line). A list, and a line asked again whose own line
breaks a person set, are shown to the model with a line break there; every other piece is sent as one line (`translate.held`),
and only a line that looks a sentence short at such a place (`translate.seam_lost`: the drop check, given the piece with a full
stop where a sentence can end there) is asked once more, in the line retry, with the line breaks shown; the new line is taken
when it no longer looks short, or has more sentences. That is no fault: the line gets no mark for it. Then
a line break the model writes into `text` becomes a space, nothing in Japanese and Chinese (`translate.one_line`), but a full
stop where a sentence ends there without a mark: only when the piece as shown has as many rows and the ends of both rows say
so (`translate._sentence_ends`; in doubt nothing); one a person typed stays, and so do those of a list (two rows or more
like "Name: 172 cm" or "• Name"); on a page with either the request says so (`BREAKS_KEEP`, `BREAKS_LIST`);
the schema of a request asks for exactly
one line per piece (`translate.schema_for(n)`: `minItems` = `maxItems` = n; a reply `"lines": []` was seen). Sampling: temperature 0.3, top_p 0.95, thinking off. Answer room =
`min(6000, 160 + 105 x pieces + 3 x source letters)`; one retry with 6000 on a short or broken reply; complete lines of a
broken reply are kept (with or without `start`). A line whose `start` opens another piece's text clearly better than its
own (`translate.misplaced`: by two letters or more, compared on letters only) or stands in the middle of another piece
(`translate.whose`: the second half of a piece the model gave two numbers) sits on the wrong piece (not when those letters are the first ones of the line's own `text`, `translate.from_line`: no copy, they tell nothing); so does a line
whose piece ends its sentence with ! or ? while the line runs on open (no closing mark, or a trailing …:
`translate.spilled`, the sentence carried into the next piece). Then the page is asked once more (not when it was asked again
a moment ago for a repeated or missing id) and the reply with
fewer misplaced lines is kept; lines that only traded places (a swap, a rotation) are then put back on their own pieces
(`translate.realign`). What is still in doubt then (`translate.doubtful`: a line with another piece's letters, that other
piece, a line that begins in the middle of its own piece, an id that came twice or not at all, and on such a page every line
whose `start` is nobody's, with the piece before it, or opens another piece just as well, and the line before a piece no
line speaks for: two pieces put in one line) is never set as it stands: `Jobs._ask_apart` asks a half of the page again when it holds
more than two such pieces, then each piece left alone, one the model cut in two as its parts in one request, put together
again (`translate.cut_up`, `translate.put_together`). A new line counts only when its `start` is not another piece's; one
whose `start` is nobody's is set and marked `shift`; a piece without a line of its own stays empty and is marked `empty`. A
page whose lines are on their pieces costs no request more. A reply whose `start` holds the first words of the translation (target letters, none of the
source's, not opening the piece) has them joined back to the front of `text` (`translate.translated_start`; only when
`start` was written before `text`, `translate.begun_early`).
Piece-kind labels in any of the targets' languages are stripped from every line (`langs.all_labels()`), and a lone Latin letter of one or two
letters that the reading slipped into a Korean / Japanese / Chinese line is dropped (`checks.drop_stray_latin`; not when the
source prints it as a word or alone on purpose as in 「Ｘ」, Q: or C#,
not a letter that a sign joins to more of a name as in F-15J, K-POP, S.O.S or A+, not two
capitals, not ｗ in Japanese). An e-mail address, a web address, an @handle or a #tag
in the piece (`checks.verbatim_tokens`) is held letter for letter: a line that does not carry the source's token has its own
token of the same kind, in the same order, replaced by the source's (`checks.keep_verbatim`; full-width forms are found as
their ASCII forms, and a kind the line has no token of at all is left alone). Names are stored in the glossary only when
`checks.glossary_faults` finds nothing (against the request's pieces; its faults include `joined`: an English name
written in Hangul with two of its words run together) and the lines agree with them (`translate.agreeing_names`: not
when most lines of the page that print the name do without its rendering, nor when the project's earlier pages printed
it and mostly rendered it otherwise). The glossary sent leaves out stored entries that break the rule, and, for
Korean / Japanese sources, an entry not printed on the page (nor with one letter misread) whose end part is printed
there: a compound whose head noun alone is on the page (`translate.page_glossary`).

The copy of the text finder's pieces (`finder_read`): one request per page (`translate.piece_messages`: the numbered page, a close-up
of each piece, reply `{"1": "…", "2": "…"}`, no schema, temperature 0) with room for `min(4096, 200 + 16 x pieces + 2 x letters the
finder saw)` tokens (an external translator: 4096). Of an answer that breaks off or does not parse the pieces that stand whole are
kept. At most one more request: only the pieces still missing; after an answer that broke off the lines only, no sound effects
(a model can write a drawn sound on without end), and none when no line is missing. A piece that did not come keeps the
finder's text.

`vlm` reading (when `ocr_pending`): one request per page with one crop per block (numbered), reply
`{"blocks": [{"id", "text"}]}`: the text exactly as printed, in `src`, no translation. The second reading of `doubt` blocks
(reading stage 3; job note `unsure text again, with the translator model`) is the same request with each block labelled
`Block 7 (the OCR read: "…"):`; an empty answer keeps a real OCR reading; a real line clears the piece's `low` (§2.3).
Which blocks are `doubt`: nothing read in a real box, a mean line score under `paddle_ocr.DOUBT_MEAN`, a line under
`DOUBT_MIN` in a one- or two-line crop, lines covering little of the crop, a line box too narrow for its letters, small
lettering on the page (`DOUBT_SMALL`), and — MissedText slice 4c — a reading of `DOUBT_SHORT` letters or fewer scoring
under `DOUBT_SHORT_SCORE`: a short line (a name, a shout) cannot prove itself by length, and a confidently misread one
reads just under a clean score, so it gets the second look; short lettering read cleanly (over that bar) is trusted and
is not read again.

Built-in rules per language pair (`presets.py`): the common rules, per-pair rules and examples, a length rule, and
`polish()` on every line (punctuation of the target, stage marks, honorific endings, no playful `~` in English). Lines
failing the plain checks (`checks.line_faults`, hard faults only: empty, echo, source_script, foreign_script, no_target_script,
no_letters, label, mixed, stray_latin, `source_lang`, `dropped` (a sentence of the piece is missing: the line is shorter than
the direction's measured share by about a sentence), and `name:<spelling>` when the project's glossary is passed: a glossary
name the piece prints whose agreed spelling the line does not hold) are asked once more at temperature 0.6. In that one
request a line that lost a sentence is asked sentence by sentence (`translate.by_sentence`: each sentence a piece of its own,
all pieces numbered 1, 2, 3 …), and its answers are put together in the source's order (`translate.joined`; a sentence without
an answer: the first line stays). So is a line without the piece's short last sentence, told by its closing mark
(`checks.end_lost`: fewer sentences, and it ends as an earlier one of them does): the new line is taken when nothing is wrong
with it and it has more sentences; this is no fault and never a mark. When the sentence stands at the head of the next line
(`checks.took_end`), that line is asked with it, and both change or neither. An answer that only says once more what a line
beside it says (`checks.said_beside`: the whole line, word for word, up to three pieces away, from three different words on
or six letters where words are not set apart; not when the two pieces have more than half their letters in common, nor for
sound effects) is not taken for a line that only looked short: one sentence over several captions is whole as it stands. Where the
first answer was no line at all it is taken, with the `shift` mark. A line still
short of a sentence after that retry keeps the answer and gets the `dropped` mark (§2.3, §2.4) for a person to fix by hand.
For a line with letters its language does not use (`source_script`, `foreign_script`) the new answer is also taken when all
that is wrong with it is an agreed name in a spelling of its own: the answer's "names" tell which words those are, and the
agreed spelling is put in (`names.respelled`). If such letters are still there after the retry, a lettered line of two
sentences or more (no sound effect, not a line redone by hand) is asked a last time, sentence by sentence
(`Jobs._ask_sentences`), and only an answer with every sentence and no hard fault is taken. Without one, an answer that still
holds such letters replaces the line when it has clearly fewer of them and nothing else is wrong with it
(`checks.fewer_foreign`: at most half as many, no fewer letters of its own language, no fewer sentences); else the line stays.
Both get the `foreign_script` mark. A page without such a line is asked nothing more.

A fault of the **page** is asked again as a whole page, because no single line holds it: a shifted page (`checks.shift_faults`:
a piece's numbers sit on a neighbouring line, which is what a model that split one numbered piece does to every later piece)
and a lost clock (`checks.clock_faults`: the source is only a clock and its line prints no digit). The page's answer replaces
the first one only when its lines are on their own pieces, the page fault is gone or fewer, no line was lost, and the page's
total of hard faults does not grow. A page still shifted then has the pieces in question (the marked one and the ones beside
it) asked alone (`Jobs._ask_apart`); an answer that is no worse a line is taken, and a line that still lacks its number keeps
its `faults` mark, as a lost clock does. A line on such a page
that still has a hard fault of its own (`source_script` on a kept line, another kind on a translated one) then gets its own
line retry as any other line does. A kept line (a sound effect
with the option off) is not asked again for the same faults as the others, except that a line the model wrote in the source's
own script (`source_script`) is asked again even when kept: the `keep` flag stays, so a clean answer is still kept as drawn.

Soft faults
(latin, long, short, punct, spaces, honorific, digits, join, hanging, `script_mix`) only name a suspicion for the scoring
tool; `no_hard_flag` in its score is no verdict on the meaning.

The checks ask the target's profile (`langs.TARGETS[dst]`; §9) instead of a language code, so they hold for all
targets: the same-script echo test, `source_script` (kana or Hangul where the target writes none), `foreign_script` (letters
of a third script; what a line may carry: `checks._SCRIPT_OK`; among the languages in Latin letters the words of `checks._ONLY`), `no_target_script`,
`mixed` (Hangul, kana and Han in one line), `stray_latin` (a lone Latin letter in a Korean / Japanese / Chinese line that the
read slipped in), `punct` and `spaces` per script (a full-width mark in a Latin or Cyrillic target, a half-width one in a
full-width-mark target), `honorific` (a suffix of address left where the project drops them; for es / pt / de / ru it needs
a hyphen and a name before the suffix, so `с ним` and `San Juan` are no fault), `script_mix` (a Simplified line with forms
only Traditional writing uses, or the other way round) and `source_lang` (a line of English function words where a Latin
target was asked for — a light test, only for a 3+ word line).

## 8. Without the server (`transapp/headless.py`)
For a cloud GPU function, a batch script or a test: one project runs in the calling thread, no HTTP, no queue thread. The unit
of state is the project folder (§2): a caller that keeps projects in an object store copies the folder in (for a new project:
only the page files), calls one function, and copies the changed files back.

| `Session(cfg, user, on_event)` | |
|---|---|
| `new(pages, options, title, jid=None) -> id` | pages = paths or `(name, bytes)`; `options` as §2.1; `jid` = an id given by the caller (letters, digits, `_ - .`; must be new). Not run yet |
| `run(id) -> job.json` | every stage still missing (also after an interruption); returns at `done`, `failed` or `stopped` |
| `edit(id, page, units, panels=…, who="user") -> job.json` | 💾 Apply as the HTTP edit route (`panels` left out = kept); lines marked `retranslate` are translated before it returns; `who` = the history step's label (`"user"` or `"agent"`) |
| `edit_many(id, pages, who="user", what="replace", names=None) -> job.json + "edits"` | 🔍 find and replace / 📛 the proper nouns as §5 `POST …/edits` (the same `pages`, `names`, `what`, `who`, limits and refusals as `ValueError`); every changed page is lettered inside the call, however many there are and whatever the project's state (no queue runs here; a `stopped` or `failed` project keeps that state); no model works. `"edits"` = that route's answer (not in the file) |
| `addbox(id, page, box, src=None, tr=None, kind=None, who="user") -> job.json` | ➕ an added text box as §5 `POST …/pages/{page}/addbox` (no preview; the same box, text and kind rules, refusals as `ValueError`); when a blank `src` must be read from the crop or a blank `tr` translated, that work runs inside the call (`run_now`), so the page is lettered before it returns |
| `letter(id, pages, who="agent") -> job.json + "letter"` | 🤖 the agent's own lettering as §5 `POST …/letter` (the same `pages` and limits; refusals as `letter_write.LetterRefused`, a `ValueError` with `code`); every changed page is lettered inside the call; `"letter"` = the route's answer. SVG letterings only with config.toml `[agent] letter_svg = true` (off when left out). |
| `redo(id, page, "translate" \| "read") -> job.json` | that page again, then its later stages |
| `history(id, page, step=None, step_id=None)` | ↶ ↷ the page's history as `GET …/history/{page}`; `step` `"undo"` \| `"redo"` = one step, lettered here (§2.7); `step_id` = the step the caller means, as the routes' `step`. Refused: `transapp.history.HistoryError` (`.code` `history_locked` \| `no_undo` \| `no_redo` \| `no_page`, `.locked`). `undo(id, page)` and `redo(id, page)` without `what` are the same steps |
| `detail(id)` | job.json + every page's lines (= `GET /api/projects/<id>`) |
| `files(id, since=0) -> [relative path]` | the project's files changed after `since` (seconds), for copying back (`hist/` included, never `draw/` or the history's drawing copies) |
| `dir(id)` | the project folder |

`on_event(event, data)` gets the same events as `/api/events`. Several processes may work on different projects of one data
folder (a project another process is running is left alone). Command line: `python -m transapp.headless [--config F] [--user U]
new [--id ID] [--title T] [--options JSON] [--run] <page file …>` · `run <id>` · `edit <id> <page> <units.json>` · `addbox <id> <page>
<box.json>` (`{"box", "src"?, "tr"?, "kind"?}`) · `redo <id> <page> translate|read` · `history <id> <page> [undo|redo]` · `files <id> [--since S]`; output = JSON lines (events, then `{"job": …}` or `{"error": …}`;
`history`: `{"history": …}`, or the refusal `{"error", "code", "locked"?}`); exit code 0 = done, 1 = failed or stopped,
2 = refused.

## 9. Languages (`langs.py`)

Many languages, each read and written, in every direction. The order everywhere a language is listed
is **English first (the default and fallback language), then by ISO 639 code**: `en, de, es, fr, id, it, ja, ko, pl, pt,
ru, uk, vi, zh-hans, zh-hant`. Every language is read by a local OCR chain that ends in the translator model (§9.2). A
code is lower case exactly as written here, with a hyphen inside the two Chinese ones; it is the same string in
`/api/info`, `job.options`, `settings.json` and every route.

Two direction columns, and they are not the same thing. **`TARGETS.direction`** is the profile's own writing direction: a
line with no other instruction goes that way. **The settings default** (`store.default_direction`, the Worker's
`defaultDirection`) is what a project starts with: `auto` wherever the target offers it, so a new project of ja / zh-hans /
zh-hant starts `auto`, and every other target starts `horizontal`.

`auto` means "the balloon decides" only for a target whose profile direction is vertical: `typeset.balloon_dir` runs for
ja and zh-hant (a tall balloon keeps columns, a wide one gets lines). **zh-hans' profile direction is horizontal, so its
`auto` letters lines**, the same as `horizontal`; the value is accepted because the target's `directions` list it, not
because anything differs.

| code | name | reads pages? | directions | caps | size / small | script | wrap | profile direction | settings default |
|---|---|---|---|---|---|---|---|---|---|
| `en` | English | yes | horizontal | on | 0.9 / 0.6 | latin | words | horizontal | horizontal |
| `ja` | Japanese | yes | auto, vertical, horizontal | off | 1.0 / 0.7 | kana | cjk | vertical | auto (per balloon) |
| `ko` | Korean | yes | horizontal | off | 1.0 / 0.7 | hangul | words | horizontal | horizontal |
| `es` | Spanish | yes | horizontal | on | 0.9 / 0.6 | latin | words | horizontal | horizontal |
| `pt` | Portuguese | yes | horizontal | on | 0.9 / 0.6 | latin | words | horizontal | horizontal |
| `de` | German | yes | horizontal | on | 0.85 / 0.55 | latin | words | horizontal | horizontal |
| `ru` | Russian | yes | horizontal | off | 0.9 / 0.6 | cyrillic | words | horizontal | horizontal |
| `zh-hans` | Chinese (Simplified) | yes | auto, horizontal, vertical | off | 1.0 / 0.7 | han | cjk | horizontal | auto (= lines) |
| `zh-hant` | Chinese (Traditional) | yes | auto, vertical, horizontal | off | 1.0 / 0.7 | han | cjk | vertical | auto (per balloon) |
| `fr` | French | yes | horizontal | on | 0.88 / 0.58 | latin | words | horizontal | horizontal |
| `id` | Indonesian | yes | horizontal | on | 0.92 / 0.62 | latin | words | horizontal | horizontal |
| `it` | Italian | yes | horizontal | on | 0.9 / 0.62 | latin | words | horizontal | horizontal |
| `pl` | Polish | yes | horizontal | on | 0.87 / 0.55 | latin | words | horizontal | horizontal |
| `uk` | Ukrainian | yes | horizontal | off | 0.9 / 0.58 | cyrillic | words | horizontal | horizontal |
| `vi` | Vietnamese | yes | horizontal | on | 0.92 / 0.62 | latin | words | horizontal | horizontal |

`langs.SOURCES` holds all languages (`SRC_LANGS = LANGS`): each has an OCR engine chain, a page direction and a
strip ratio, and a project may be created from any of them. fr / id / it / pl / uk / vi were written only until
2026-12-17; their profiles are `langs._SIX_SOURCES`. `langs.pairs()` = every source with each of its other
targets; a direction with a hand-tuned `presets.Pair` (rules and examples) gets it, any other the common rules alone
(`presets.prompt_part`), next to its target's rules and its source's `hint`, which every direction gets.

### 9.1 Options per target
`caps` (letter in capitals), `honorifics` (`drop` / `keep`) and `direction` are read from the target's profile, never from a
list of codes: `caps` defaults to `TARGETS[dst].caps` (on for en / es / pt / de and the six new Latin-script targets fr / id / it / pl / vi,
off for ja / ko / ru / uk and both Chinese scripts — a user may flip it), `honorifics` exists only where
`TARGETS[dst].honorifics` is true (en, es, pt, de, ru and the six new targets), and
`direction` must be one of `TARGETS[dst].directions`, and the default is `store.default_direction(dst)` (`auto` where the
target offers it). `auto` resolves per balloon by `worker/typeset.balloon_dir` **only where the profile direction is
vertical** — ja and zh-hant; zh-hans' profile direction is horizontal, so its `auto` letters lines like `horizontal`.

### 9.2 Reading a page (`SOURCES`)
A project's source is any of these languages. `SOURCES[code]` says how its pages are read: `page_rtl` (the reader's default
direction), `vertical_text` (a block taller than 1.3 x its width is a column), `merge_columns`, `strip_ratio` (a page taller
than this x its width is a webtoon strip), `joiner` (what joins one piece's readings: `""` for both Chinese scripts, a
space for every other), `paper_boxes`, `hint` (the reading mistakes typical for that script, given to the translator) and
`honorifics` (whether the project's honorifics option has anything to act on: true for en / ja / ko only) and `reread`
(`"all"` for vi, `"caps"` for pl, `""` for the rest: `detect.mark_reread` marks every block the OCR read, or only the
blocks read in capitals, as doubtful, so reading stage 3 has the translator model read each again from its crop with the
OCR's reading as a hint — the OCR still gives the lines' places, sizes and masks; without a vision model or with
`options.picture` off, the OCR's reading stays. A block doubtful for this alone is no hint of a drawn logo in
`mark_units`).

All six new sources are read left to right and are not column sources, with one exception: **zh-hant** allows vertical text
and merging columns, because Traditional Chinese manga editions keep the Japanese right-to-left page and its columns. Its
`page_rtl` is still false, and that is exact: `page_rtl` is only the default of a new project's page direction. A page whose
panels run right to left is read that way only when the project's direction says so — the reader's ⇄ switch (CONTRACT §3
precedence: the reader's choice wins over the profile) — never from the panels' own order; nothing reads the panels' order to
decide it. **zh-hans is horizontal** (mainland webtoon and print usage).

OCR per script (`worker/ocr.py` `ENGINES`, `pick`):

| source | first engine | then | why |
|---|---|---|---|
| `es` `pt` `de` | `paddle-en` | `vlm` | PP-OCRv6_small_rec's 18,708-character dictionary holds the accented Latin letters and `¿`; it lacks `¡`, `ẞ` and `„` — those are **dropped** from the reading (`¡Qué frío hace!` reads `Qué frío hace!`), not turned into `!` / `SS` / `"`; the translator hears they are missing in the source's `hint`, and the target's polish puts its own marks in |
| `zh-hans` `zh-hant` | `paddle-en` | `vlm` | the same dictionary holds the common Han characters of both scripts |
| `ru` | `paddle-ru` | `vlm` | `paddle-en` has no Cyrillic at all; `paddle-ru` is the East-Slavic recogniser (Apache-2.0), in the installer's manifest (`tools/models.json`, two files) — a machine without them has `installed()` false and `pick` falls through to `vlm`, the translator model |
| `fr` `id` `it` | `paddle-en` | `vlm` | measured on rendered comic lettering (own lines; comic, loud-capitals and hand faces; mixed case and ALL CAPS): 98.9 / 99.8 / 98.5 %; `paddle-latin` is within half a point, so the reader every install has stays first |
| `pl` | `paddle-latin` | `paddle-en`, `vlm` | latin_PP-OCRv5_mobile_rec (Apache-2.0, `tools/models.json`): 95.5 % against paddle-en's 93.5 %; in ALL CAPS it keeps 60 % of the marks, so blocks read in capitals are read again by the translator model (`reread: "caps"`; 99.8 % with every mark in the same test) |
| `uk` | `paddle-cyr` | `paddle-ru`, `vlm` | cyrillic_PP-OCRv5_mobile_rec (Apache-2.0, `tools/models.json`): 97.3 % against paddle-ru's 96.0 %, every Ukrainian mark kept by both |
| `vi` | `paddle-en` | `vlm` | no installed recogniser has the tone letters (41 % of the marks): it gives the lines' places and sizes, and every block is read again by the translator model (`reread: "all"`; 99.4 %) |

`paddle-ru` is a normal `_PaddleEngine` entry (`models/ocr/paddle-ru/inference.{onnx,yml}` + the shared `paddle-det`): it is
skipped (→ `vlm`) until its files are in `models/ocr/paddle-ru/`. A vertical Chinese crop is turned a quarter turn
counter-clockwise before `paddle-en` reads it (measured: a column reads `""` as cut and correctly turned), and its line boxes
are turned back into the crop's own pixels, so the caller's own-lines / doubt / box-growth checks read them as it handed
them in. This happens in `PaddleReader.read(crops, detail=True, blocks=…)` — the call `detect.detect()` makes — and not only
in `__call__`; the block's `vertical` flag is the trigger. One block's lines are joined with the PROJECT source's joiner
(`langs.SOURCES[src].joiner`, `""` for a Chinese project), not the engine's own language's.

**A balloon of short columns** (a `vertical_text` source read by a `paddle-*` engine, i.e. zh-hant; never Japanese, whose
manga-ocr reads its columns whole). The text finder boxes a whole balloon, so a balloon of three short columns is one block
wider than tall, which `block_vertical` calls horizontal. `detect.split_columns` decides from the block's ink alone, measured
in shares of its character size (the 85th percentile of the heights of its ink pieces, so a column centred top to bottom
measures like one set from the top):
- **split** — one vertical block per column, read right to left — only when every ink band is at most 1.3 characters wide
  and holds two or more character-tall rows (a row is at least half a character tall, so the dot of `？` or a `，` is no
  row), and the narrowest gutter is at least 0.2 character and at least 1.3 × the widest gap between the block's rows (its
  leading);
- **the safety net** — a block left whole whose ink shows two or more such character-tall column bands with gutters at least
  as wide as its leading gets `column_gap`, i.e. the block's `doubt` (§2.2: the translator model reads it again; it is
  never lettered from one wide wrong line);
- anything else is read whole, exactly as before the split existed (same reading, same doubt).

Measured on made-up balloons (24 / 34 / 48 px): at a line pitch of 1.35–1.5 characters every horizontal balloon with
letters spaced up to 0.3 em reads whole (420 of 420), and at a character pitch of 1.0–1.1 every balloon of columns with a
0.2–1.0 em gutter is split (818) or caught by the net (22). **Known limits** — where the ink cannot tell lines from columns:
- horizontal lines whose letters stand as far apart as the lines (a line pitch of 1.2 with letters spaced 0.2 em or more,
  lines set solid with spaced letters, or a space between every character) look like columns: they are split or marked
  doubtful (40 of 210 layouts at a line pitch of 1.2);
- columns whose gutter is no wider than the space between their characters (a character pitch of 1.2 with a 0.2 em gutter;
  three columns 0.2 em apart at 24 px) are left whole: doubtful when the gutter is at least the leading, else read as at
  the base (27 of 420 layouts at a character pitch of 1.2);
- a column that is a lone mark (`！`), a column only one character tall, strokes-only text (`一二三`, no character size)
  and hand-lettered columns that wander sideways (a band over 1.3 characters wide) are no sure split: left whole (a short
  column with two or more character-tall neighbours gets the net).

### 9.3 Fonts
`worker/fonts.py` names every face by a key; `TARGETS[code].fonts` lists the keys a target offers, in picker order, and
`default_font` is the first of them installed here. `offered_fonts()` leaves out a key whose file is missing, and
`describe()` publishes only the offered ones (`describe(shipped_only=True)`, the cloud's build, leaves out the keys that are
not in `fonts/`). `FALLBACK[code]` is the face a line goes to when its own face lacks a character (the line is lettered
whole in the fallback, never with a slot dropped); it names the machine's wide-coverage face where a language has one (ja
`ja_gothic` = Noto Sans CJK, and `en_sans` = Lato for en, es, pt and de — a name may print Ā or Ğ). ru and zh have no
machine face: their shipped one is what letters them. `SHIPPED[code]` is the family the app ships, tried after the fallback,
so a machine with neither still ends in a file in `fonts/`: GenEi Antique for ja (it draws all 6,879 characters of JIS X
0208), Comic Neue for the Latin targets, Nanum Gothic for ko, and the Resource Han / Balsamiq faces for zh and ru. The
shipped Latin comic face (Comic Neue) lacks `Ā Ğ ğ İ`; a Latin line with one is lettered whole in the shipped Balsamiq Sans
(`LATIN_EXTRA`, after Comic Neue and before giving up), so it is not lost on a machine without Lato. A sign a line's
font lacks (a music note, a star, a heart, an arrow) is borrowed from a shipped face that has it (`fonts.lender`, `LENDERS`) and the
line keeps its font; the picture signs of `art_text.SIGNS` come from `WilltoonSigns-Bold.ttf`, which only lends (key `signs`: in no
language's list, not in `faces`), a near relative as the sign it has (`GLYPH_MAP`), any other picture is left out. A Latin or Cyrillic line with a letter none of these has goes, last of all, to the faces of `NOTED`. The Russian and Chinese
families are shipped in `fonts/` with their licences (see `THIRD_PARTY.md`); the Latin targets' faces include the accented
letters (capital `ẞ` is drawn as `SS` where a face lacks it). A comma or full stop that would stand at the leg of its letter (LÀ, in
Comic Neue) is drawn a little further off, the words behind it with it (`fonts.write`; in a sign
`letter_spec._mark_room`); lines are measured, broken and sized without it.

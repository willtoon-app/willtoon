# Using Willtoon

Back to the [README](../README.md).

This page describes the app on your own PC.
The speech bubbles and captions are found and read, translated by the translator model, the original lettering is erased
and the translation is lettered into the same bubble, the way that language is written (Japanese and Traditional Chinese in vertical columns
from right to left; the other languages in horizontal lines, and Simplified Chinese can be set to vertical). The artwork, panels and page size stay as they were. Each page is
lettered and shown as soon as its translation is in; projects run one after another, and the server keeps going when you
close the page.

In the app on your own PC, text on the art (signs, screens, sound effects) is lettered in two rounds. The first gives it
plain letters, so that every page can be read. Then the translator model plans better ones, page by page: font, size, colour
and angle. The project is finished meanwhile: you can read, edit and export it, and a sign you changed yourself stays as you
left it. A sign whose plan does not pass the app's checks keeps its plain letters. `art_plan = false` under `[features]` in
`config.toml` turns the second round off.

## Settings of a project

Each has a help text in the page.

- **From / Into**: the language on the pages and the one you want to read. It decides how a page is read and lettered.
  When the speech balloons of the first pages are clearly in another language than **From**, the project stops before
  anything is erased or translated and asks once: change to that language and continue, or keep yours. It goes by the
  letters, so languages that share an alphabet, such as English and Spanish, are not told apart, and when it is not sure it
  does not ask.
- **Pages**: drop pictures, a .zip / .cbz, .rar / .cbr, .7z / .cb7, .epub, a .pdf, a .tif / .tiff or a .psd / .psb (used in name order), or give direct links to a picture or a
  .zip / .cbz / .rar / .cbr / .7z / .cb7 / .epub / .pdf / .tif / .tiff / .psd / .psb (not to a web page: save its pages as files first).
- **Lettering**: the font of the new words; single lines can get another one later.
- **Page layout**: separate pages or a vertical scroll webtoon (joined, then cut again at the gaps between panels).
- **Reading direction**: the order of panels and bubbles (right to left for manga).
- **Letter size of the project**, **Direction of the lettering** (Japanese, Simplified and Traditional Chinese), **ALL CAPS** (the languages in the Latin alphabet)
  and **Honorifics** (-san, 씨, 선배: stay or go; every language but Japanese, Korean and Chinese).
- **Show the translator each page picture** (on: better pronouns and tone) and **Also translate sound effects** (off by
  default).
- **Find text outside balloons too (signs, clothes, sound effects)** (on by default; slower — a second model looks at
  every page. Off: the older, faster path that reads speech balloons and captions): [TEXT_FINDER.md](TEXT_FINDER.md).
- **Leave blank and text-only pages out of the reading** (off by default; the app on your own PC only): with it on, every
  page is checked before the reading, a blank page is left out, and a page of plain text only when most of the project is
  text, so a comic's narration stays in. A page left out keeps its place in the project and the download exactly as it
  came, is marked in the project and in Reader mode, and has **Translate it anyway**, which translates that page like the
  others. A project that does not look like a comic says so in a calm note and is translated all the same.

## Links

A link must be a file: a direct link to a page picture, or to a .zip / .cbz / .rar / .cbr / .7z / .cb7 / .epub / .pdf / .tif /
.tiff / .psd / .psb.
A link to a web page (a reader site, a gallery) is refused: the app does not fetch reader pages. Save those pages on your
device and add them as files instead.

## Reading and editing

Afterwards: a library of projects with stars and your own order, **Now** in the top bar (what runs and what waits), and
each project opens as a reader: turn pages with the arrows, the arrow keys, a tap on either side or a swipe; show the
**Translated** page, the **Original** or both **Side by side**; **Reader mode** fills the window. **✎ Edit mode**
(Alt+E) opens the page for editing at the same size, the tools at its left and the page's lines at its right: choose a
text box on the page or a line in the list, fix the translation or the source text and change the letter size, font and
direction; **Apply** letters the page again
(only a line whose source text you corrected, or that you want re-translated, is translated again).
By hand you can also move or resize a line's text box (drag it on the page).

**One Apply for several pages:** you can turn the page without applying first. Your changes stay in the open tab, and
**Apply** letters every page with changes.
Until then they are nowhere else: reloading or closing the tab, or opening another project, loses them (you are asked first).
A line that somebody else, or your agent, changed meanwhile is not overwritten without a word: its page is named, and you decide.

**Check:** a line is marked **Check** when something about it may be wrong, with the reason in a short sentence beside it:
the app is not sure that it read the line correctly, the translation may be incomplete, a time in digits is missing, or the
letters do not fit their place. **Next to check** goes to the next one on the page. A mark is a hint, not a verdict: a line without
one can be wrong too.

## Find, replace and proper nouns

**Find** (Ctrl / ⌘ + F, in ✎ Edit mode) opens a bar over the lines and searches every line of the project at once, in the translations or
the original texts (match case, whole word, a pattern); the hits drop down under the bar, and a click opens the page with
the spot outlined. **Replace** changes one line, one page or all hits; the new texts join your other changes and are lettered with the next
**Apply** (nothing is translated again). Type a proper noun and its card comes first: change how it is written and every line that
prints it is changed too, ready for **Apply**; mark a word as not a proper noun, and the translator keeps your spelling on the pages still to
come; **Proper nouns** in the bar's ⋯ menu lists them all. In
**✎ Edit mode**, drag a text on the translated page to **move** it; **Apply** letters it in its new place at the same letter
size. To repair an edge the erasing took away, **Draw** → **From the page** takes the edge's colour and shows its
thickness, and **Straight line** draws it back.

## Drawing on a page

**Draw** (in ✎ Edit mode) on a lettered page: **Fill** an area with a colour (it follows colour edges; the gap tolerance treats small
openings in a line as closed), **Brush**, **Eraser** (to paper, or your own edits only), and **Frame shapes**: a panel's
border becomes a shape whose corners, thickness and colour you can change, and new shapes can be added. The drawing lies
on layers above the page: the lettered page itself never changes, and the .cbz download and the reader show the page
with the drawing. No AI model runs.
Your own AI agent can use the same drawing tools, through the local app's bridge
([MCP.md](MCP.md)).

## Hiding and deleting pages

**Hide this page** / **Delete this page for good** (a page's **⋯** menu): hide a page such as a credit, an ad, a notice or a blank one and it leaves the reader, the .cbz, every export and what the translator agent reads, while its files stay in the project — the project lists it under **Hidden pages**, where **Show again** brings it back, and that page's history can undo the hide. **Delete this page for good** asks first and then removes the page's own files (its original, translation, lines, drawing and history); it cannot be undone, and a project keeps at least one page, so to remove them all delete the project. Both wait while the project is at work. They work in the app on your own PC, and through the MCP tool `page_action`.

## Saving a project to continue later

**Save to continue later** (a project's **⋯** menu) saves the whole project as one `.willtoon` file. To open it, drop it
where you add pages, or choose it there: it becomes a new project and goes on where you stopped, on any PC with
Willtoon. Every other download holds only the finished pages or parts of them.

- **In the file:** the original, the cleaned and the finished pages, all lines, your drawings and marked lines, hidden pages,
  proper nouns, the project's settings, and each page's undo steps.
- **Not in it:** keys,links, the names of the files you added, and pages you deleted for good.
- **It is not encrypted.** The file is a plain ZIP, so whoever has it can see your pages.
- **When it cannot be saved yet**, the app says what to do first: while the project is being translated, while it waits for
  your answer about its language, and while changes are not applied.
- **When it is opened**, every part is checked against the file's own list. A damaged or incomplete file is refused and leaves
  nothing behind, and so is one saved by a newer version of Willtoon. A font or a translator that is missing there is replaced
  by the standard one for new work; finished pages stay as they are.

`project_file = false` under `[features]` in `config.toml` turns saving and opening off.

## Exports

**The finished pages:** **Download** beside Reader mode (or a project's **⋯** menu) → **Download .cbz**; as PNG or JPG pictures in a `.zip`, or as one PDF, they
are in **Export**. The PNG pictures are the
pages exactly; the JPG file is much smaller (quality 92), for places that take only JPG or small files.
**Script and cleaned pages** (a project's **⋯** menu → **Export**; on your own PC also through the API, the script also
through the MCP tools): a project's script as .csv, .tsv, .xlsx, .docx or .txt, one row per lettered piece; read back in,
only the translation column is written, and a line changed since the export keeps its text and is listed. The cleaned pages
with their text masks come as a .zip.
**Export box and layered PSD** (the app on your own PC): **Export** opens one box for all of these files. The script, the
cleaned pages and the layered PSDs are there; each file is made by the app on your computer and saved by your browser. The
layered PSD export gives the lettered pages as a `.zip` of one Photoshop file a page
(`<page>.psd`, or `<page>.psb` when a page is over 30 000 px a side), or one page alone. Each file opens at the page's own
size, with its layers visible, stored bottom to top and in their places: the stored original picture, the cleaned page, one group
per line the page shows — a balloon, a caption, a sound effect — each named by the line's own number and holding the
finished page there, and the drawing layers when the page has them, on top of the lines with their transparency and blend.
Painting the layers bottom to top gives the finished page, and the file's composite is that page exactly. A page with no
cleaned picture is left out and named in `MISSING.txt` inside the zip. It needs the PhotoshopAPI and psd-tools packages
where the app runs; without them the box says which to install. One download takes at
most `limits.max_psd_pages` pages and may run for `limits.psd_seconds`; past that it stops and says so, and exporting a few
pages at a time is the way on. The MCP tool is `export_psd`.

**Layered PSD export** (local app): `GET /api/projects/{id}/download?what=psd` gives a project's lettered pages as a
`.zip` of layered Photoshop files, one file a page (`<page>.psd`, or `<page>.psb` when a page is over 30 000 px a side).
Each file opens at the page's own size, with its layers visible, stored bottom to top and in their places: the stored original
picture, the cleaned page, one group per line the page shows — a balloon, a caption, a sound effect — each named by the
line's own number and holding the finished page there, and the drawing layers when the page has them on top of the lines
(transparent where nothing was drawn, with their blend modes), the way the finished page is made. Painting the layers
bottom to top gives the finished page, and the file's composite is the finished page exactly, so a page can be opened,
edited and handed back. A page with no cleaned picture is
left out and named in `MISSING.txt` inside the zip. `&page=<name>` gives one page's file on its own; a machine without the
PhotoshopAPI / psd-tools package answers 501 saying which package to install.
`&text=1` (the Export box's "Layered PSD with editable text", MCP `export_psd` with `text`) adds to each
horizontal balloon's group a live type layer with the translation, its line breaks, size, font and box, hidden under the
lettered picture (to edit the text, show its layer and hide the picture); vertical lines, captions, sounds and lines kept as drawn stay
pictures, and whether Photoshop re-flows the text as the app lettered it is not proven here. In the page it is the
project's ⋯ menu → Export → the layered PSD (the whole project or this page); the MCP tool is `export_psd`.

## Undo and redo

**Undo** / **Redo** (Ctrl+Z / Ctrl+Shift+Z or Ctrl+Y, ⌘ on a Mac): each page has one history of its saved changes,
whoever made them: your **Apply**, replaces, name changes and drawings, your AI agent's changes, and the translator model's **Re-translate
page**, **Re-read page** and **Re-translate this line**. The page's history (the clock button next to Redo) lists who
changed what and when. Undoing a change of the lines
puts the page back as it was, or letters it again when that state is no longer kept (the translator model does not run). After one **Apply** over several pages the local app has one step on each of them. It keeps the last 30 changes of each page;
your agent can use the same history (`get_history`, `undo`, `redo`).

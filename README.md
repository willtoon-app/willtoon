# <picture><source media="(prefers-color-scheme: dark)" srcset="web/logo-dark.svg"><img src="web/logo.svg" width="141" height="44" alt="Willtoon"></picture>

**Translate your own comic pages and fix any line. Your files stay on your PC, and the code is open.**

Willtoon finds the text on a page, removes it, translates it, and writes the translation in its place. That last step is
*re-lettering* (also called typesetting): the words sit in the speech bubble again, in a comic font, in the right size.
Then every page opens in an editor, where you can change anything.

- **Open source** (AGPL-3.0) and free. No account.
- **Runs locally on your own PC:** Windows or Linux with an NVIDIA graphics card (tested with 12 GB).
- **Vertical Japanese** is read and written. [Many languages](#languages), each into every other.

It is a local web page on your computer.
The hosted site is https://willtoon.com.
The code of the hosted Willtoon service (the pages its site serves, its API and its GPU job) is in its own repository, one tag per live release: https://github.com/willtoon-app/willtoon-service

<p align="center"><img src="docs/img/half-ko-en.jpg" width="560" alt="One comic page in two halves: on the left the Korean original, on the right the same page in English, with the words in the same speech balloons"></p>

## Install in one line

Linux:

```
curl -fsSL https://raw.githubusercontent.com/willtoon-app/willtoon/main/bootstrap.sh | bash
```

Windows: download `bootstrap.ps1` from this repository and run it in its folder:

```
powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1
```

Then open **http://127.0.0.1:8190/**. Steps, needs and options: [Quick start](#quick-start).

**Already have an AI agent?** Just ask it to connect to Willtoon, or to install it first. It follows
[AGENTS.md](AGENTS.md); the lines for each app are in [docs/MCP.md](docs/MCP.md).

## Why choose Willtoon as your comic translator?

### 1. Translates speech bubbles, captions and sound effects

The original text is removed and the translation written in its place.

- **Speech bubbles and captions** are found and read first. A second search then goes over the whole page for text drawn
  on the art: signs, labels, writing on clothes, screens. It is on by default; without it a project is faster
  ([how it works, what it costs in time](docs/TEXT_FINDER.md)).
- **Sound effects** are found too. They stay as drawn until you turn on **Also translate sound effects** for the project,
  or untick *keep original* on a single one. Very stylised ones can still be missed.
- **Each language is written its own way:** Japanese and Traditional Chinese in vertical columns from right to left, the
  others in horizontal lines; Simplified Chinese can be set to vertical. The art, the panels and the page size stay.
- **The translator sees the page.** It gets each page's picture with the lines, for pronouns and tone (you can turn that
  off). Honorifics (-san, 씨, 선배) stay or go, as you choose.
- **Wrong language chosen?** When the first pages are clearly in another language than the one you chose, Willtoon asks
  before it erases or translates anything: change to that language, or keep yours.
- **Read while it works:** each page is shown as soon as its translation is in. On your own PC, signs and sound effects first
  get plain letters. Once every page is there, they get better ones, page by page, while you already read, edit or download.
- **Your files, in and out.** In: pictures, .zip / .cbz, .rar / .cbr, .7z / .cb7, .epub, .pdf, .tif, .psd / .psb, or a direct
  link to such a file, up to 500 pages a project on your own PC.
  Out: .cbz, a PDF, PNG or JPG pictures, the script as a table, the pages without text, and layered
  Photoshop files (the original, the cleaned page and every line in layers of its own).
- **Go on later:** save the whole project as one `.willtoon` file and open it again on any PC with Willtoon, with
  its lines, drawings and undo steps.

![One comic page before and after: the Korean original, and the page in English with its captions, its speech balloon and its sound effects translated and lettered in place](docs/img/before-after.jpg)

<sub>Translated from Korean with Willtoon on a PC, then corrected in its editor by an AI agent ([point 3](#3-works-with-your-own-ai-agent-mcp)).</sub>

### 2. Full editor

Change any line, font or position. Add missed text, repair the art with a brush, and replace a name across the whole project.

![The Edit mode: the page with its numbered text boxes, and beside it the list of lines, each with its original text and its translation; the chosen line shows its letter size, its font and Re-translate this line](docs/img/edit-mode.jpg)

- **Any line:** the translation, the original text, size, font, direction. Drag a text on the page to move it, or move and
  resize its box.
- **One Apply for all pages:** change lines on as many pages as you like, then press **Apply** once. It writes those pages
  again with your lines. Only a line whose original text you corrected, or that you want re-translated, is translated again.
- **Lines to check:** a line says **Check** when Willtoon is not sure that it read it correctly, when its translation may be
  incomplete, or when its letters do not fit. **Next to check** takes you to the next one on the page.
- **Missed text:** draw a box around it with **+ Text box**, and it is read, translated and written like the others.
- **The art:** brush, eraser, fill, straight line and panel frames, on layers above the page. The page below never changes.
- **The whole project:** find and replace in all lines, and a list of proper nouns: change a name once, and every line that
  prints it is changed; the translator keeps your spelling on the pages still to come. These changes go out with the same
  **Apply**.
- **Undo and redo:** the last 30 changes of each page, with who made them: you, your agent or the translator.

Every setting and tool: [docs/GUIDE.md](docs/GUIDE.md).

### 3. Works with your own AI agent (MCP)

Let Claude or another frontier model add the finishing touches.

- Any agent app that supports the Model Context Protocol (MCP) can work on your projects: read the lines, look at the
  pages, change words, fonts and positions, draw, search and undo. There are 62 tools.
- **Set-up:** your agent starts `mcp/willtoon_mcp.mjs` on your PC (Node.js 18 or newer). Nothing of ours stands in between.
- **Good to know:** the agent, and whoever runs its model, sees what it asks for.

Set-up for each app, the tools and the limits: [docs/MCP.md](docs/MCP.md).

### 4. Private

Your pages are read and translated on your own PC. No account needed.

- The app answers only at 127.0.0.1, your PC's own address, unless you open it to other devices yourself. The models run on
  your PC.
- It goes online only for what you ask: the installer's downloads, a file link you paste, or a translator elsewhere if you
  set one (then the lines, and the page pictures unless you turn them off, go there).

### 5. Open source

Check the code that runs this app yourself.

- Willtoon's own code is under the GNU AGPL, version 3 only ([Licence](#licence)).
- The first reading is done by [manga-ocr](https://huggingface.co/kha-white/manga-ocr-base) for Japanese and by PaddleOCR for the
  other languages; by default the text finder and the translator model then read the page again.
- Every model, font and program the installer fetches is listed with its source, size and licence
  ([docs/MODELS.md](docs/MODELS.md), [THIRD_PARTY.md](THIRD_PARTY.md)), and each file is checked against its SHA-256
  ([tools/models.json](tools/models.json)).
- The code of the hosted service is public too, in the repository named at the top.

### 6. Free to use

No credits and no monthly limit.

- You need the graphics card and the disk space ([what your PC needs](#what-your-pc-needs)); the app itself costs nothing.

## Languages

Read and written, each into every other: English, German, Spanish, French, Indonesian, Italian, Japanese,
Korean, Polish, Portuguese, Russian, Ukrainian, Vietnamese, Simplified Chinese and Traditional Chinese. The app's own pages
come in the same languages.

## Quick start

The one line above checks for git and Python 3.12, 3.13 or 3.14 (for anything missing it prints the command that adds it and
changes nothing), gets the app into a `willtoon` folder, runs the installer and starts the app. It needs no administrator
rights and installs nothing system-wide. Step by step instead:

1. **Get the code:** `git clone https://github.com/willtoon-app/willtoon.git` (or download the ZIP and unpack it).
2. **Install:** Windows: double-click **`install.bat`**. Linux: run **`./install.sh`**. PowerShell: **`.\install.ps1`**. It
   makes a Python environment in `.venv`, downloads the models (about 55 GB) and fonts, checks each file's SHA-256 and
   writes `config.toml`. If it stops (network, power), run it again: downloads continue where they stopped.
3. **Start:** Windows: **`start.bat`**. Linux: **`./start.sh`**. Then open **http://127.0.0.1:8190/**.

The installer's options, a manual set-up, and the app on another device or behind a proxy: [docs/INSTALL.md](docs/INSTALL.md).

### What your PC needs

| Part | What Willtoon needs |
|---|---|
| Graphics card | NVIDIA, with its driver. Tested with 12 GB, where one model at a time is on the card; with 24–48 GB all models can stay loaded. |
| Memory (RAM) | 10 GB free before the translator model is loaded. On the 12 GB test PC the translator used about 15 GB. |
| Disk | About 55 GB for the models (17.5 GB, and 37.1 GB for the search outside balloons), plus the programs that run them and the Python packages. |
| Software | Python 3.12, 3.13 or 3.14; git for the one line. Linux: Ubuntu 22.04 or newer (glibc 2.34), the Vulkan loader (`sudo apt install libvulkan1`). |

All of it in detail: [docs/INSTALL.md](docs/INSTALL.md#what-your-pc-needs).

### Settings and translators

Settings of a project stand in the page, each with a help text ([docs/GUIDE.md](docs/GUIDE.md#settings-of-a-project)). Settings
of the machine stand in `config.toml` ([config.example.toml](config.example.toml) explains each):

- `[paths]`: the folder of the models (`models/`), the projects' data, and the Python that has torch.
- `[llm]`: the translator. `mode = "managed"`: the app starts a local model itself (Gemma 4 26B by default, or another
  vision model as a GGUF file). `mode = "external"`: any OpenAI-style endpoint.
- `[gpu]`: `exclusive = true` for one model at a time on the card. `[finder]`: the search outside balloons.

A link you add must be a file: a direct link to a page picture or to one of the file types above. Web pages (a reader site, a
gallery) are refused; save those pages on your device and add them as files.

## Privacy, and how to check it

The local app (this repository on your PC) needs no account; its models run
on your PC. With `[llm] mode = "external"` the lines (and, with "Show the translator each page picture" on, the page pictures) go to the translator endpoint you set. A page whose language has no reader installed is read by the translator model, which needs a picture of each text block: with the page pictures off, such a project stops and asks for the reader (`python tools/install.py` fetches the readers).
- Report a weakness: [SECURITY.md](SECURITY.md); models and fonts: [THIRD_PARTY.md](THIRD_PARTY.md)

## Documentation

| File | What it covers |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | the installer, what the PC needs, a manual set-up, keys, other devices |
| [docs/GUIDE.md](docs/GUIDE.md) | every setting of a project, the reader, the editor, exports, the project file, undo |
| [docs/TEXT_FINDER.md](docs/TEXT_FINDER.md) | the search for text outside balloons: what it finds, its cost, how to turn it off |
| [docs/MODELS.md](docs/MODELS.md) | every model and font: use, size, licence, source |
| [docs/MCP.md](docs/MCP.md), [AGENTS.md](AGENTS.md) | your own AI agent |
| [docs/CONTRACT.md](docs/CONTRACT.md) | the app's API |

Guides on our site, about the translating itself:

- [How to translate Japanese manga into English](https://willtoon.com/en/guides/how-manga-is-translated): the reading
  order, names, sound words, and real lines in both languages.
- [Translate a Korean webtoon or manhwa into English](https://willtoon.com/en/guides/translate-webtoon-to-english): bubbles
  that are cut in two, what to check in the English, and Korean sound words.
- [Translate a manga PDF, CBZ or ZIP](https://willtoon.com/en/guides/translate-manga-pdf-cbz-zip): what the difference is, and
  which files do not work. Its steps are shown on the hosted site.

## Tests

```
python tests/test_install.py
node tests/ui_smoke.js
```
Every `tests/test_*.py` is a plain script that prints n/n passed (no GPU, no model). `ui_smoke.js` tests the page in a
browser and needs Playwright. `tests/e2e/` runs whole projects with the real models.

## Licence

Willtoon's own code is free software under the GNU Affero General Public License, version 3 only (AGPL-3.0-only): full
text in [LICENSE](LICENSE), the short notice in [NOTICE](NOTICE).
- **Using it:** the licence affirms your unlimited permission to run the unchanged program (§2).
- **Changing the code:** you may change it and pass it on; a copy you pass on, changed or not, goes with its source code
  under this same licence (§4–§6).
- **Running a changed copy as a service for others:** it must prominently offer everyone who uses it over a network its
  source code, at no charge (§13).
- The fonts in `fonts/` and the models, fonts and programs the installer fetches keep their own licences:
  [THIRD_PARTY.md](THIRD_PARTY.md). There is no contributor agreement: a contribution is taken under the same licence.

<sub>The comic in the pictures is our own work, translated from Korean with this app. All rights reserved: its pages are not under the AGPL ([`docs/img/meta.json`](docs/img/meta.json)).</sub>

Security: [SECURITY.md](SECURITY.md) · Third-party models, fonts and programs: [THIRD_PARTY.md](THIRD_PARTY.md)

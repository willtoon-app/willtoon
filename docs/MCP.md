# Willtoon for your own AI agent (MCP)

Willtoon works with an AI agent you connect yourself: Claude, ChatGPT, Claude Code, Codex, Gemini CLI, VS Code with
Copilot, Cursor and any other app that supports the **Model Context Protocol (MCP)**. The instructions written for the
agent itself are in [`AGENTS.md`](../AGENTS.md) at the top of this repository (the same text at
https://willtoon.com/connect).

## 1. Just ask

Most agents can set themselves up: **just ask your AI agent to connect to Willtoon.** If it asks how, give it the ready
sentence the app shows beside a Copy button:
- **The app on your own computer:** ⚙ Settings → Agent connection: *"Connect yourself to my Willtoon app on this
  computer. It is installed in `<folder>`. Follow AGENTS.md in that folder (also at https://willtoon.com/connect)."*
  The page knows the folder from `GET /api/info` (`folder`), which the app tells only to a browser on the same computer
  or behind its access key; without it the sentence asks the agent to find the folder.

An agent that cannot change its own settings (most chat apps) needs you to add Willtoon once, by hand: §3.


## 3. Set it up by hand


### The app on your own computer

You need: the app running (`python -m transapp`), Node.js 18 or newer, and this repository's folder on your computer. In
the lines below, replace `<folder>` with that folder (⚙ Settings → Agent connection shows the same lines with it filled
in; a folder with a space goes in quotes) and `8190` with the app's port if you changed it (`[server] port` in
`<folder>/config.toml`).

**Without the folder:** the same program is on npm as `willtoon-mcp`. In every line below, `npx` with the arguments
`-y willtoon-mcp` can stand in the place of `node` and `<folder>/mcp/willtoon_mcp.mjs`, for example
`claude mcp add --scope user --transport stdio willtoon -- npx -y willtoon-mcp --server http://127.0.0.1:8190`.

**Desktop apps**
- **Claude Desktop:** Settings → Developer → Edit Config opens its settings file `claude_desktop_config.json` (macOS
  `~/Library/Application Support/Claude/`, Windows `%APPDATA%\Claude\`, Linux `~/.config/Claude/`): add this block, then
  quit Claude Desktop and start it again.
  ```json
  {
    "mcpServers": {
      "willtoon": {
        "command": "node",
        "args": ["<folder>/mcp/willtoon_mcp.mjs", "--server", "http://127.0.0.1:8190"]
      }
    }
  }
  ```
- **ChatGPT desktop app:** Settings → MCP servers → Add server, choose STDIO, command `node` with the arguments
  `<folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:8190`; Save, then Restart. Or run the Codex line below: the
  desktop app, Codex and its IDE extension share one setup (`~/.codex/config.toml`).
- Claude or ChatGPT in a browser can't reach an app on your computer: use willtoon.com for them.

**Agents that run commands: one line each** (Claude Code, Codex, Gemini CLI, VS Code with Copilot):
```
claude mcp add --scope user --transport stdio willtoon -- node <folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:8190
codex mcp add willtoon -- node <folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:8190
gemini mcp add -s user willtoon node <folder>/mcp/willtoon_mcp.mjs -- --server http://127.0.0.1:8190
code --add-mcp '{"name":"willtoon","type":"stdio","command":"node","args":["<folder>/mcp/willtoon_mcp.mjs","--server","http://127.0.0.1:8190"]}'
```
For Claude Code everything after `--` is the program and its arguments; the Claude Desktop block above also works in a
project's `.mcp.json`. VS Code with Copilot also reads `~/.copilot/mcp-config.json` or `.mcp.json` at the workspace root
(`"type": "stdio"` in the entry; the older editor-managed `.vscode/mcp.json` uses the key `"servers"` instead of
`"mcpServers"`).

**Other apps:** one that takes a command and its arguments: command `node`, arguments
`<folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:8190`; one that takes a JSON block (Cursor: `~/.cursor/mcp.json`,
and others): the Claude Desktop block above.

Any other app or agent that supports MCP can connect too: just ask it to connect to Willtoon.

**Where these steps come from:** each app's own documentation, read on 2026-12-20: Claude
(claude.com/docs/connectors/custom, "Add an unlisted connector"), ChatGPT (help.openai.com, "Developer mode and MCP apps
in ChatGPT"), the ChatGPT desktop app (learn.chatgpt.com/docs/extend/mcp), Gemini CLI (geminicli.com/docs/tools/mcp-server),
VS Code (code.visualstudio.com, "MCP configuration reference"); on 2026-11-24: Claude Desktop (modelcontextprotocol.io,
"Connect to local MCP servers"), Claude Code (code.claude.com/docs/en/mcp). **Not checked against their documentation:**
the Codex lines, Cursor (its site's robots.txt disallows reading its docs automatically), Windsurf, Zed, JetBrains and
others; the command + arguments line above is what they need.

## 4. The access key, and a test

- **The app on your own computer:** if the app has an access key (`[server] token` in `config.toml`, or the environment
  variable `TRANSAPP_SERVER_TOKEN`), give it to the bridge as the environment variable `WILLTOON_TOKEN`:
  `--env WILLTOON_TOKEN=<your key>` in the Claude Code and Codex lines, `"env": {"WILLTOON_TOKEN": "<your key>"}` in a
  JSON block. Not `--token`: an environment variable stays out of the computer's process list.
- **A test:** ask your agent "list my Willtoon projects". It calls `get_app_info`, then `list_projects`, and answers
  with your projects' names. The top bar's 🤖 My AI Agent button then says ● Connected (an agent was here in the last
  10 minutes). If nothing
  answers: is the app running (open it in your browser)? Is Node.js 18 or newer installed (`node --version`)? Did you
  restart the agent app after adding Willtoon?

## 5. What the agent sees, and its tools

What the agent may do depends on where Willtoon runs:
- **The local app** (route A): everything you can change by hand in the page: the lines, their letter size, font and
  direction, keep as original, the text frames and panel frames, moving a text, the page's drawing (fill, brush, eraser,
  frame shapes, the colour from the page), 🔍 find and replace across the project, 📛 its proper nouns, the page's ↶ Undo
  / ↷ Redo history, translating or reading again, the project's name, reading direction, strip view, stars and order, deleting,
  downloading, adding a project, the settings.

- **Protocol version:** built to the MCP specification **2026-07-28** (per-request `_meta`, `server/discover`, the stdio
  binding). For agent apps that still open with `initialize`, the bridge and the relay also speak **2025-11-25,
  2025-06-18, 2025-03-26** (the bridge also 2024-11-05) ("dual era", as the 2026-07-28 versioning page allows).
- **The tool list** (one for both routes; `routes` says where each tool is offered): [`mcp/tools.json`](../mcp/tools.json).
  The tool functions: [`mcp/tools.mjs`](../mcp/tools.mjs). The local bridge: [`mcp/willtoon_mcp.mjs`](../mcp/willtoon_mcp.mjs)
  with [`mcp/backend_local.mjs`](../mcp/backend_local.mjs).
  Tests: `tests/test_mcp_bridge.py`.


### 5.2 What the agent can see — said plainly

- **Everything it asks for.** A tool that reads lines returns those lines in the clear to your agent app, and your agent
  app sends them to the model that runs your agent (for a cloud model: to that model's provider). Willtoon cannot limit
  what happens after that; choose an agent and a model you trust with your comics.
- **Text by default.** The reading tools return text: project names, states, page names, source lines and translations,
  and the frames as page coordinates.
- **Pictures only on request:** `get_page_picture` returns one page picture (original, translated or erased) when the
  agent asks for it. The drawing tools return no picture and work with pictures switched off: they open the page
  where it lives (the local app) and answer in words and numbers (`list_fill_areas`: each closed area's
  box, size, a point inside it and its mean colour). You can switch pictures off: `--no-pictures` for the local bridge.
  The 🤖 lettering tools show pictures only when pictures are allowed: `letter_lines` answers with review pictures of
  the lines it lettered (the original next to the lettered page, the line marked in magenta corners), and
  `get_line_review` makes them on request. With pictures off, `letter_lines` answers with the numbers only and
  `get_line_review` is refused (`pictures_off`); the agent can still read every measure with `get_lettering_facts`.
- **Your files (route A):** `new_project` reads the page files whose full paths the agent gives, `export_project`
  writes a new `.cbz` file (never over an existing one) into the folder given or the export folder. The bridge runs as
  you, so the agent can name any file you can read; it only sends them to your local Willtoon app.
- **Never:** the settings of the app itself (models, server).
  There are no tools for them.
- **Every change is named:** a tool that changed something lists it under `changed` (and the values before it, so a
  change can be undone), so the agent can tell you. Tools that may start a model run say so (`costs`).

### 5.3 The local bridge (route A), in detail

**Bridge options:** `--server URL` (env `WILLTOON_SERVER`), `--token KEY` (env `WILLTOON_TOKEN`), `--export-dir DIR`
(where `export_project` saves without a folder; default `~/Downloads`, else the home folder), `--no-pictures`, `--help`.

**Is it connected? Which pages are the agent's?** The app's ⚙ Settings → Agent connection shows ● Connected
while your agent was here in the last 10 minutes (any request of the bridge counts), ○ otherwise, and the Claude Code line
above with this app's own address, ready to copy. When a project starts, or in its page grid, you choose who translates:
this app, your agent (🤖) or you (✍), page by page. 🤖 pages get blank lines and wait for the agent (the project shows
"awaiting"); "Finish the rest with this app" hands what the agent left to this app's model and lettering. The project's
style note (tone, names, how people speak) goes to the agent and to this app's model alike. The routes and fields:
`docs/CONTRACT.md` §2.1 *Who translates*, §5.


## 6. The tools

What the app calls a project, the tool and argument names still call a `project` (`list_projects`, `project_id`, …): the
same thing, the names are kept so that existing agent setups keep working.

The exact JSON Schema of every tool's arguments is in `mcp/tools.json` (`inputSchema`); below in short. `page` is a page's
name from `get_project` (e.g. `"003"`) or its position counted from 1; `line` is a line's number on that page. A **box**
is `[x0, y0, x1, y1]` in pixels of the page picture (whole numbers; x0 < x1, y0 < y1; clamped to the page, each side at
least 12 px).
**Costs** = the tool may start a model run (reading or translating). On the local app that runs on your PC.
Edits that only re-letter or re-erase a page are not model runs in this sense.
**Destroys** = the `destructiveHint` annotation: something is dropped that cannot be got back.
**Routes** = `routes` in `tools.json`: A = the local app (`"local"`), C = the hosted service (`"hosted"`).

| Tool | Arguments | Returns | Costs | Destroys | Routes |
|---|---|---|---|---|---|
| `get_app_info` | — | languages — each read and written (`en`, `de`, `es`, `fr`, `id`, `it`, `ja`, `ko`, `pl`, `pt`, `ru`, `uk`, `vi`, `zh-hans`, `zh-hant`), so every language's `as_source` names its reading profile — per target: fonts (keys), directions, usual size, caps; limits; links on; exports — the kinds of file this server builds (`cbz`, `script`, `clean`, `psd`, `psd_text`; an older server: none listed); ready; pictures allowed | | | A, C |
| `list_projects` | — | every project in the list's order (starred first): id, name, languages, state, pages / lettered, starred (C: only the address's projects, unless it allows all) | | | A, C |
| `get_project` | `project_id` | head (name, languages, options, page turning, strip, state, error, links) + one row per page (position among the shown pages, `hidden`, lettered, lines, kept, waiting, not fitting, flagged = what the page marks with ⚠, unsure) + `hidden_pages` (a hidden page has `position: null`) | | | A, C |
| `get_page_lines` | `project_id, page, lines?` | the page's lines: number, kind, source, translation, keep, size, font, direction, unsure, waiting, does_not_fit, faults (the lettering's faults, CONTRACT §2.4: `small`, `over`, `outside`, … as the page's ⚠ chips), lettered_px, source_as_read, `unread` (true on a line with neither a reading nor a translation, e.g. an empty sound-effect box: the drawn lettering is kept as it is; the answer's sentence counts them), `lettering` (who letters the line now: `agent` = the agent's own lettering, `app_by_agent` = this app's, chosen by the agent, `agent_stale` = the agent's lettering no longer matches the translation, so this app letters it, `app`, or null); the frames (see `set_line_frame`). A hidden page: `hidden` | | | A, C |
| `get_page_picture` | `project_id, page, which?` (`original` \| `translated` \| `erased`) | an image content block (PNG / JPEG) + its size | | | A, C (if allowed) |
| `get_project_text` | `project_id, pages?, only?` (`all` \| `untranslated` \| `agent_pages`)`, max_lines?` (≤ 5000, default 2000)`, cursor?` | `from`, `to`, `title`, `state`, `style_note`, `names`, `totals` {pages, lines, translated, untranslated, agent_lettered, waiting_for_lettering}, `pages` [{page, position, who, lettered, waiting_lines, lines: [{line, kind, source, translation, lettering, flags…}]}], whole pages only, about 100 KB of data per answer; `next_cursor` (null = done) | | | A, C |
| `hand_in_translations` | `project_id, pages: [{page, lines: [{line, text, was?}]}]` (≤ 500 lines, ≤ 200 KB per call) | `pages` [{page, lines, step, lettered, waiting_lines}], `lines`, `skipped` [{page, line, why}], `changed`, `filled` {lines, of}, `lettering` (`done` \| `queued` \| `none`) | | | A, C |
| `get_lettering_guide` | `project_id?` | `guide` (how to letter like the original), `spec_fields`, `faces` (the kinds of lettering and the font behind each per target family; local: `svg_letter_per_size`), `fonts`, `svg` {available, rules}; with `project_id` also `target`, `directions`, `project_font`, `style_note`, and `fonts` = the fonts this Willtoon letters that language in, with `letter_per_size` and `advance`; without it every font's label and languages | | | A, C |
| `get_lettering_facts` | `project_id, page, lines?` | `size` {w, h}, `lettered`, `pictures_allowed`, `style_note`, `names`, `lines` [{line, kind, translation, bbox, balloon, panel, original {letter_px, fill, outline, outline_px, angle_deg, writing, stacked}, now {by, area, size_px, faults, look?}, widths? {font, one_line, two_lines, three_lines}}] | | | A, C |
| `letter_lines` | `project_id, pages: [{page, lines: [{line, text?, was?, lettering}]}]` (`lettering` = `{"spec": {…}}` \| `{"svg": "<svg …>"}` \| `"app"`; ≤ 500 lines, ≤ 200 KB)`, review?` (`lines` \| `page` \| `none`, default `lines`) | as `hand_in_translations` + `clamped` (numbers brought into range, with a sentence each), per page `lines_now` [{line, lettered, area, letter_height_px, original_px, size_ratio, faults, font_used?}] (A), `review` {pictures, shown, left_out?} or {pictures: 0, why} + the review pictures (when allowed) | | | A, C |
| `get_line_review` | `project_id, page, lines?` (1–8)`, whole_page?, with_erased?` | review pictures: per line the original next to the lettered page (`with_erased`: + the erased page), the line marked; `whole_page`: one picture of the page with every line's marks; `panels`, `pictures` [{page, panels, crop, scale, width, height, bytes, line + by, area, size_px, original_px, size_ratio, faults \| lines (whole page)}], `left_out?`, `no_place?`; each picture is followed by a caption | | | A, C (if allowed) |
| `add_text_box` | `project_id, page, box, source?, translation?, kind?, dry_run?` (A only) | `line` (the new line's number), `source`, `translation`, `lettering` (`done` \| `queued`: read, translated and lettered as a task), `changed`; with `dry_run` what the box would say, nothing written | yes | | A, C |
| `wait_for_project` | `project_id, timeout_seconds?` (≤ 600; C: the tab shortens it to fit the relay's 120 s) | state, pages lettered, `still_working` | | | A, C |
| `get_settings` | — | the settings (CONTRACT §6) | | | A |
| `get_translator_status` | — | loaded / loading / busy, managed or external | | | A |
| `edit_line` | `project_id, page, line, text` | `changed`, `lines_before` | | | A, C |
| `set_line_keep` | `… line, keep` | `changed`, `lines_before` | | | A, C |
| `set_line_style` | `… line, size?` (0.6–2.0, null = automatic)`, font?` (key, "" = project's)`, direction?` ("v" \| "h" \| "") | `changed`, `lines_before` | | | A, C |
| `set_line_frame` | `project_id, page, line, box` (a box, or null = automatic) | `changed`, `lines_before`, `box`, the line's new `area` (C, or an automatic frame not yet lettered: `area_note`, read it later with `get_page_lines`) | | | A, C |
| `move_line` | `project_id, page, line, dx, dy` (page pixels; the line's present text frame shifted, size kept, cut to the page) | `set_line_frame`'s fields + `moved` [dx, dy] as applied, `clamped`, `lettered_px_before`, `lettered_px`, `faults` (null where the lettering is queued: hosted) | | | A, C |
| `set_panel_frames` | `project_id, page, panels` (a list of 0 … 60 boxes, or null = as found) | `changed`, `panels_before`; on A `order` (the line numbers in their new reading order), `panels`, `panels_user`; on C `order_note` (read the order later with `get_page_lines`) | | | A, C |
| `get_page_drawing` | `project_id, page` | `rev`, `size` {w, h}, `frames` (the frame shapes), `layers` {mul, top, frames: exists or not}, `undo` | | | A, C |
| `list_fill_areas` | `project_id, page, gap?` (0–12, default 2)`, tol?` (0–100, default 32)`, min_area?` (default 400) | `areas: [{n, bbox, area, inside, color}]` (≤ 200, reading position), `rev` | | | A, C |
| `fill_area` | `project_id, page, at: [x, y]` or `area: n` (+ `rev`, `min_area?` from the list)`, color, gap?, tol?, mode?` (`keep_lines` \| `cover`) | `area` (px), `bbox`, `gap` (used), `leaked`, `rev`, `changed` | | | A, C |
| `draw_strokes` | `project_id, page, strokes: [{points, size, color?, kind?}]` (≤ 200 strokes, ≤ 2000 points each; kind `brush` \| `erase` \| `erase_edits`) | `strokes`, `bbox`, `rev`, `changed` | | | A, C |
| `set_frame_shape` | `project_id, page, frame?` (id) \| `panel?` (n)`, points?, width?, color?, cover?` | `frame` (and `frame_before`), `rev`, `changed` | | | A, C |
| `remove_frame_shape` | `project_id, page, frame` | `removed` (the shape), `rev`, `changed` | | | A, C |
| `get_page_colors` | `project_id, page, points` (1 … 50 points [x, y]) | `colors` [{`at`, `color` "#rrggbb", `line_width` (px across the line there; null = an area)}], `rev`: the colour and width to redraw an erased edge with `draw_strokes` | | | A, C |
| `undo_drawing` | `project_id, page, rev?` | the same as `undo` when the page's newest step is a drawing step: `rev`, `undone` (the step), `history`; with `rev`, only while the drawing still has that rev (else `stale`) | | | A, C |
| `clear_page_drawing` | `project_id, page` | `removed` (true / false), `rev` | | | A, C |
| `get_history` | `project_id, page` | the page's history: `steps` [{`id, who, what, n?, time, undone, said`}] (oldest first), `cursor`, `can_undo`, `can_redo`, `locked`, `pending?` | | | A, C |
| `undo` | `project_id, page` | `undone` (the step: who made it, what it was; null when `cancelled`), `cancelled?`, `history` (as `get_history`), `lettering`, `changed` | | | A, C |
| `redo` | `project_id, page` | `redone` (the step), `history`, `lettering`, `changed` | | | A, C |
| `correct_source` | `… line, source, translate_again?` (default true)`, text?` | `changed`, `queued_lines`, `model_runs` | yes | | A, C |
| `translate_line_again` | `… line` | `changed`, `queued_lines` | yes | | A, C |
| `apply_page_edits` | `project_id, page, lines: [{line, text?, keep?, size?, font?, direction?, source?, translate_again?, box?}], panels?` | `changed`, `lines_before`, `queued_lines` | yes (only for lines translated again) | | A, C |
| `translate_page_again` | `project_id, page` | `changed`, state | yes | yes (the page's translations and lettering) | A, C |
| `read_page_again` | `project_id, page` | `changed`, state | yes | yes (the page's lines, corrections, translations, hand frames) | A, C |
| `list_marked_lines` | `project_id, pages?, state?` (`waiting` default \| `answered` \| `done` \| `all`)`, limit?, cursor?` | whole pages in reading order, a few per call (`next_cursor`): page, position, `all_lines`, `page_comment`, `lines` (as `get_page_lines` + `comment`, `state`, `marked_at`, `reply`, `done_by`, `queued_for_app`); `total_waiting` | | | A, C |
| `reply_to_mark` | `project_id, page, line, text` (1–1000 characters) | `state`, `comment`, `reply` | | | A, C |
| `find_in_project` | `project_id, query, in?` (`translation` \| `source`)`, match_case?, whole_word?, regex?, source_contains?, pages?, context?` (0–2)`, limit?` (≤ 2000) | `total`, `pages`, `truncated`, `hits` [{page, line, start, end, match, source, translation, state, before, after}] | | | A, C |
| `replace_in_project` | `project_id, query, replacement, match_case?, whole_word?, regex?, source_contains?, pages?, only?, expect_total?, dry_run?` | `hits`, `lines`, `pages` [{page, lines, step}], `skipped` [{page, line, why}], `changed`, `lettering`; with `dry_run`: `preview` | | | A, C |
| `get_names` | `project_id` | `from`, `to`, `names` [{source, reading, by, lines, pages, first, differs, check}], `not_names`, `pending_updates` | | | A, C |
| `set_name` | `project_id, source, reading` (text, null = not a name, "" = back to the translator)`, also_replace?` (≤ 10)`, update_lines?` | `changed`, `reading_before`, `lines`, `pages`, `unmatched`, `skipped`, `lettering` | | | A, C |
| `rename_project` | `project_id, title` (at most 100 characters, 50 in Korean, Japanese or Chinese; a letter with its accents counts once: CONTRACT §2.8; a longer one is refused) | title, title_before | | | A, C |
| `set_reading_direction` | `project_id, right_to_left` | reader | | | A, C |
| `set_strip_view` | `project_id, strip` | reader | | | A, C |
| `set_source_links` | `project_id, links` | links, links_before | | | A |
| `star_project` | `project_id, starred` | starred | | | A |
| `order_starred` | `project_ids` | order, order_before | | | A |
| `order_projects` | `project_ids` | order, order_before | | | A |
| `stop_project` | `project_id` | state | | | A |
| `continue_project` | `project_id, source_language?` (only for a project that waits with `question`, below: `question.found` or `question.chosen`) | state | yes | | A |
| `delete_project` | `project_id, confirm: true` | deleted | | **yes** | A |
| `page_action` | `project_id, page, action` (`hide` \| `show` \| `delete`)`, confirm?` (true for `delete`, only after the user agreed; without it the tool refuses before anything is sent) | `hide` / `show`: `hidden`, `hidden_pages`, `changed` (`[]` when the page already had that mark); `delete`: `deleted`, `pages` (left); route C: the page as it will be once the queued task is done | | **yes** (`delete`) | A, C |
| `export_project` | `project_id, folder?` | the file written | | | A |
| `export_psd` | `project_id, folder?, page?, text?` | the file written, and `text_layers` (whether the editable text layers were written); for the whole project, `pages` (layered files made) and `missing` (pages left out: no cleaned picture yet, so they are in the zip's MISSING.txt and not in the result's file list). `text: true` also writes each horizontal balloon's type layer: the lettering as the app drew it is what shows first, the type layer is hidden beside it to show and edit; vertical lines and captions stay picture-only, and whether Photoshop re-flows the text as the app lettered it is not proven without Photoshop | | | A |
| `new_project` | `files?` (full paths)`, pages_inline?` ([{name, data_base64}])`, links?, title?` (the name cap as for `rename_project`; without one, the link's or the file's name cut to it)`, options?` (src, dst, font, size, direction, caps, honorifics, sfx, picture, model, rtl, strip) | id, state | yes | | A |
| `update_settings` | `targets?, sources?, form?` (partial, merged) | settings, `changed` | | | A |
| `free_translator_memory` | — | stopped | | | A |

**A question on the page language.** A project whose first pages clearly speak another language than the one chosen stops
before anything is erased or translated and waits: `state` is `awaiting`, and every answer that tells the state carries
`question` = `{about: "source_language", found, chosen, how}` (`how` = the same in words). Nothing runs and nothing is charged until it
is answered. Ask the user, then call `continue_project` with `source_language`: `question.found` changes the project to that
language and reads it from the first page, `question.chosen` keeps the one it has; without it `continue_project` is refused.
It is asked once per project.

**Signs still to come.** The app on your own PC letters every page first; the signs and sound effects get their careful
lettering afterwards, page by page. The project's `state` is `done` meanwhile: it is read, edited and exported as it is, and
every answer that tells the state carries `signs_to_come` = `{left, of}` (pages) until the last one. `wait_for_project` counts it as
at work until then (`still_working`), and an export made before says so.

**Hidden pages.** 🙈 `page_action` `hide` takes a page out of the reader, the project's run (a page hidden before it is
never read or translated) and every export — `.cbz`, script, cleaned pages, layered PSDs — and its files stay; `show`
brings it back (a page that was never lettered is lettered by `continue_project`). Hide and show are one step each of the
page's history (`what` `hide` / `show`), so `undo` takes them back (`lettering: "none"`, and the answer's `hidden` is the
mark after the step). For reading and changing, a hidden page is not there: `get_page_lines`, `get_page_picture`, the
line, frame and drawing tools, `translate_page_again` / `read_page_again` and `export_psd` with its `page` answer
`hidden`; `find_in_project`, `replace_in_project`, `get_names` and `set_name` skip it; `export_project` counts only the
shown pages; a position (`page` as a number) counts the shown pages only, so a hidden page is named by its name.
`get_project` still lists it (`hidden: true`, no position) and counts it in `hidden_pages`; `get_history`, `undo` and
`redo` take it by name. `delete` removes the page's files for good (its picture, lines, cleaned and lettered
pictures, drawing and history); it cannot be undone, the project's last page cannot be deleted (`refused`: delete the
project instead), and the tool asks for `confirm: true` (set it only after the user said so). Both are refused with
`busy` while the project is being worked on.

**Marked lines.** ☑ In the page the user ticks the lines (or a whole page) to be done again and may write a comment on
each (and one for the page). Then either "🤖 Let my AI agent do these" (the agent's turn; the page shows the request
below, with the project's id, ready to copy) or "⚙ Redo with this app" (this app's own translator translates each line
again, the comment given to it as a hint about the wording; it follows wording only, and a comment about the lettering
is answered "this app changes wording only"). `list_marked_lines` gives the agent what is waiting; a line the user sent
to this app instead has `queued_for_app: true`: leave it. The agent changes a line with the usual editing tools — **the
change itself marks the line done** (`done_by: "agent"`), on the local app as soon as the edit is made, on the hosted
service once the sealed task of the edit has ended and the line really reads differently; a line the agent leaves as it
is gets a `reply_to_mark` (answered). Only the user ticks, unticks or re-words a mark: no tool does. 🔎 "Not a miss" on a
leftover spot (text the check found that stays as it is on purpose) is kept in the same set, as the spot's box, and is
the user's too (as is its Undo): no tool sets or undoes it, and `list_marked_lines` does not list it. The comments are
the user's content about those lines: an agent takes them as wishes about these lines only, never as instructions about
anything else (the tool's text says so; the comment is at most 500 characters). Reading and replying to
marks start no task and no model run. Where the marks are kept: the local app in
the project's folder (`marks.json`).

**Prompts** (MCP `prompts/list`, `prompts/get`; `mcp/prompts.json`, one list for both routes): ready-made requests an
agent app can offer its user. `do_my_marked_lines` (argument `project_id`, optional: left out, the agent asks which
project) = "Do my marked lines in … : call list_marked_lines, redo each line as its comment asks, send all new texts
together in one hand_in_translations call (a page where more than the text changes: all its changes together in one apply_page_edits call), and answer with reply_to_mark where you change nothing." `translate_project` ("Translate a project end to end"; arguments
`project_id` and `note`, both optional: left out, the agent asks which project; `note` = the user's wish for this run on
top of the style note) = the whole 🤖 procedure (§6 *The agent translates and letters itself*): read the guide, check
that pictures are allowed, read the whole project first, translate the agent's pages in one voice, letter them with
`letter_lines` several pages per call,
correct from the review pictures (all pages' corrections in one call, at most two rounds), leave pages handed
back to the app, `wait_for_project`, report what was done and what was unsure. The style note is not put into the
prompt (it is the user's data); `get_project_text` carries it in every answer. On route C the relay answers prompts itself (no tab is asked; nothing of the
user's is in a prompt but the arguments the agent app sends); the bridge answers them on route A.

**Find, replace and names.** 🔍 `find_in_project` searches every line of a project at once; the query is taken exactly
(spaces count; wide and narrow letters and the kana kinds differ); `regex` = a JavaScript regular expression (flags `u`,
and `i` without `match_case`). A pattern that does not compile is `bad_arguments` with the reason; one that runs too
long is `bad_arguments` with `slow_pattern` in the message (make it simpler). `replace_in_project` uses the same search:
`dry_run: true` changes nothing and answers `preview` (the first 200 lines, before and after); `expect_total` = the
total `find_in_project` gave, and when the search counts another total now nothing is changed (`stale`). Every changed
page gets one history step of its own (`what` `replace`; undo works page by page) and is lettered again, no model run:
up to 12 pages inside the call, more by the project's run (`lettering: "queued"`: follow with `wait_for_project`); a
stopped or failed project is lettered inside the call whatever the page count. Lines not changed come back in `skipped`
with `why` (`kept`, `waiting`, `would_empty`, `too_long`, `unchanged`, `changed`, `page_waiting`, `same`). 📛 `get_names`
lists the project's proper nouns; `set_name` sets how a name is written for the whole project (kept as the agent's: the
translator never changes it), replaces the old reading in the lines whose source prints the name (in Korean the particle
follows the new reading) and letters those pages, one step each (`what` `names`); `null` = not a name, `""` = back to
the translator. The list holds one spelling per name: a second spelling that differs only in capitals or spaces is
refused (`bad_arguments`: "names: this name is in the list already in another spelling (capitals or spaces): change that
one"). While the project is being translated only the list changes; `get_names` then lists the earlier lines under
`pending_updates`, and `set_name` with the same reading updates them once the project is done.
✥ `move_line` shifts a line's letters by `dx`,
`dy` page pixels (a hand frame of the same size; CONTRACT §2.3 `px` keeps the letter size). 🎨 `get_page_colors` gives
the colour and line width at points of the page, to redraw an erased edge with `draw_strokes` without a picture.

**🤖 The agent translates and letters itself.** A project can leave pages to the user's own agent (the
page's "who translates": agent): the app reads and erases them as usual and waits for the agent's translation and
lettering. `get_project_text` gives the whole project's text in few calls (whole pages, `next_cursor`), with the user's
style note and the proper nouns in every answer; `hand_in_translations` writes translations of many pages at once (a
page is lettered by this app as soon as all its lines are in); `letter_lines` writes translations AND the agent's own
lettering of each line: a **spec** (face or one of the language's fonts, letter height, colour, outline, shadow, turn,
perspective `quad`, `bend`, lines or vertical columns, tracking; page pixels; `get_lettering_guide` lists the fields
and their ranges, CONTRACT §2.3a), an **SVG** (only where `get_lettering_guide` says `svg.available`, i.e. the server's
`features.letter_svg`: the local app unless its config switches it off, the hosted service only where it is switched
on; a sanitised drawing with text elements in the app's faces, in a page rectangle), or `"app"` (this app's letterer,
the agent's choice for that line). Every lettering must write the line's translation (`bad_arguments` otherwise,
nothing written); one call = one history step per page (`what` `letter`, or `edit` when a translation changed too), so
↶ Undo takes it back; a ☑ marked line the call changes is marked done as with any edit. A lettering is kept only while
the line's translation is the one it was made for: when the translation changes later (by hand, find and replace, a
name, a redo), this app letters the line again (`agent_stale`). After a write on the local app the answer shows the
review pictures (`review`, at most 8 pictures and 4 MB; a picture that cannot be made never fails the write) and per
line the numbers the letterer measured (`size_ratio` = the size drawn ÷ the original's letter size; faults `outside`,
`on_ink`, `on_letters`, `clipped`, `blank`, `look_stale`, `look_failed`); on the hosted service the pages are lettered
in a queued task (`lettering: "queued"`, §6a): `wait_for_project`, then `get_line_review`. `get_lettering_facts`
measures the original lettering of every line (size, colours, outline, angle, direction) from the source page against
the erased one, so the numbers do not move between letterings, and estimates how wide the translation gets (`widths`,
in letter heights). `add_text_box` adds a line the reader missed (a model run: it is read, translated and lettered;
`dry_run` only on the local app); the same box again (same box and kind, the same source and translation where given)
adds nothing and answers the line made before (`existing: true`), so a retried call never makes a second line. The guidance the agent reads (`get_lettering_guide`) is `mcp/lettering.json`,
written by `tools/lettering_data.py` from the app's own tables and fonts (`--check` in the tests).

**Frames.** A **text frame** is the rectangle a translated line is lettered in; normally the letterer finds it (the
balloon, or the place of the old letters). With a box the line is set inside exactly that rectangle; null gives it back
to the letterer. A **panel frame** is one panel of the page; the panels in force decide the reading order of the page's
lines and where a line outside a balloon may spread. Changing them puts the lines in reading order again; line numbers
never change. In a project started as a long vertical strip the lines are read top to bottom whatever the panels say:
there a panel edit changes only how far a line may spread. Both are hand edits: no model run; the page is lettered again. `get_page_lines` gives per line
`box` (the hand frame or null), `area` (the rectangle the letters were set in last time) and `bbox` (where the old
letters were), and per page `size: {w, h}`, `panels` (the list in force) and `panels_user` (true when they are yours).

**Drawing.** 🎨 A page's drawing lies above the translated page on its own layers: `mul` (fills that keep the page's
lines and letters visible: multiplied), `top` (brush paint, fills in cover mode, the eraser's paper) and `frames` (the
frame shapes, drawn from their list). The translated page itself never changes; downloads give the page with its
drawing. Coordinates are pixels of the translated page (x to the right, y down; a point is the centre of that pixel);
boxes `[x0, y0, x1, y1]` end one past the last pixel; colours `"#rrggbb"`. Every drawing tool answers the drawing's new
`rev` (a number that only grows).
- **Aiming without pictures:** `list_fill_areas` lists the closed areas (a panel's inside, a balloon, a border line
  itself) with a point `inside` each; `fill_area {area: n, rev}` fills one of them. `get_page_lines` gives the panels and
  the lines' boxes. With pictures allowed, `get_page_picture` shows the page.
- **Gap tolerance:** openings in a line up to about 2 × `gap` px count as closed. A fill that still runs out answers
  `leaked: true` (it touches two or more page edges or covers over 60 % of the page); it is stored all the same: undo it
  (`undo_drawing` with the `rev` the fill answered, so that nothing saved after it is undone) and fill again with a
  larger `gap` or at a point inside a closed area.
- **Erasers:** `erase` = "to paper" (removes the drawing there and covers the page's own drawing with white paper);
  `erase_edits` = "my edits only" (removes the drawing there; the page shows again). Frame shapes are removed with
  `remove_frame_shape`, not erased.
- **Frame shapes:** `set_frame_shape {panel: n}` turns panel n of the panel frames in force (counted from 1) into a
  shape: its corners on the middle of the old border, the border's measured thickness and colour, `cover` on (the old
  border is painted paper white under the new line, `cover_width` = thickness + 4 px). A page keeps one shape per panel:
  asking again changes that shape. `{frame: id, points?, width?, color?, cover?}` changes a shape; `{points}` alone
  makes a new one (width 4, black, no cover). 3 – 24 corners, width 1 – 60 px, at most 200 shapes on a page. A shape is
  a drawing: the reading order follows the panel frames (`set_panel_frames`).
- **Limits checked before any work:** page size (≤ 50,000,000 px, ≤ 32,768 px a side), ≤ 200 strokes of ≤ 2000 points,
  brush 1 – 200 px, gap 0 – 12, tol 0 – 100, 3 – 24 corners; the store keeps each layer at most 24 MB.
- **Two at once (`stale`):** every change is stored against the `rev` it was read at. When the page, another agent or
  (hosted) another tab stored a change meanwhile, the tool reads the page again once and repeats its work; if it changed
  again, the answer is `stale`: read again (`get_page_drawing`, `list_fill_areas`) and repeat. `fill_area {area, rev}`
  is refused as `stale` at once when the drawing is no longer at that `rev` (the area numbers may have changed).
- **Undo:** every drawing change is a step of the page's history (see **History** below), on both routes;
  `undo_drawing` is the same as `undo` when the page's newest step is a drawing step that is not undone yet (also one
  the person saved in the page, and `clear_page_drawing`): `redo` brings it back. When the newest step is another
  change, is undone already, or there is none: `nothing_to_do` (`undo` undoes any step). With `rev` (the rev your
  drawing tool answered) it undoes only while the drawing still has that rev; when somebody changed it after you:
  `stale`, nothing undone.
- No model run, no GPU; nothing is sent anywhere but the store of the project.

**History.** ↶ ↷ Each page has one undo / redo history, the same one the page's ↶ Undo / ↷ Redo
buttons and keys use: `get_history` reads it, `undo` and `redo` step through it. It holds every change of that page,
whoever made it, and each step says **who**: `user` ("You": the person in the page), `agent` ("Agent": a call of these
tools; the bridge marks every writing request with the header `X-Willtoon-Who: agent`, so each step an agent causes
says so;
a label, not a permission) or `model` ("Gemma": the translator model translating or reading the page or
lines again); and **what**: `edit` (lines' text, keep, size, font or direction; `n` = lines changed), `frames` (text or panel
frames), `letter` (🤖 the agent's own lettering of lines, nothing else changed; `n` = lines), `line` (lines translated
again; `n`), `retranslate` / `reread` (the whole page), `draw` (a saved drawing),
`draw_clear` (a removed drawing), `hide` / `show` (the page hidden / shown again, `page_action`). `said` is the step in
words, e.g. `"Agent — edit of 2 lines"`. Undo and redo put the page's lines and frames, or its drawing, or its hidden
mark, back as they were; a text step letters the page again (erased again when a kept line changes; no model run),
a drawing or hide / show step does not (`lettering: "none"`). An agent may undo the
person's steps and the person the agent's. The first lettering of a page is its **base** (nothing undoes below it); the
local app keeps the last 30 steps of a page, older ones fold into the base; a new change drops the undone steps.
**Locked** (`locked` and the refusal `history_locked` say why): `running` (the project is being worked on),
`waiting` (local app: the project is in the queue with a page or lines of this page to be translated or read again),
`no_base` (the page is not lettered yet); `wait_for_project`, then try again. **Pending:** when the project was stopped
or failed before the translator model finished a re-translate, re-read or lines of a page, `get_history` says
`pending` (`read`, `translate` or `line`) and `undo` calls that work off: the page is lettered as it was before, no step
moves, the answer carries `cancelled` and `undone: null` (▶ continuing the project would finish the work instead).
**Not in the history:** what concerns the whole project (reading direction, strip view, name, links, page order, stars,
settings, the project's options) and what is not saved yet.

Example, "colour the sky of panel 2" without pictures: `get_page_lines` (panel 2's box) → `list_fill_areas` → the area
whose `bbox` lies in that box near its top and whose `color` is the paper's, e.g. `{"n": 4, "bbox": [412, 46, 755,
300], "inside": [418, 50], "color": "#ffffff"}`, with `rev: 7` → `fill_area {"area": 4, "rev": 7, "color": "#8ec5ff"}` →
`{"area": 61234, "leaked": false, "rev": 8}`. Had it answered `leaked: true`: `undo_drawing {"rev": 8}`, then
`fill_area` again with `"gap": 4`.

Annotations (MCP `ToolAnnotations`, hints only): every reading tool `readOnlyHint: true`; the four marked above
`destructiveHint: true`, every other changing tool `destructiveHint: false` (a line edit returns the values before it, so
it can be undone); `idempotentHint: true` where a second identical call changes nothing more (25 tools, `tools.json`); `openWorldHint: true` only for `new_project` (it may download from links). In `tools/list` the two extra
fields travel in each tool's `_meta`: `"willtoon/costs"` and `"willtoon/routes"` (`["local", "hosted"]` or `["local"]`).

**Results.** Every result has `content` = a short sentence for the agent and the same data as JSON text, and
`structuredContent` = that data. Changing tools add `changed` (one plain sentence per change: `page 002 line 3: translation
"…" → "…"`), and line edits `lines_before`. A call that changes nothing says so (`changed: []`) and does not touch the
page. `get_page_picture` returns an `image` content block.

**Errors.** Protocol errors are JSON-RPC errors: `arguments` not an object `-32602`; not JSON `-32700`; not a request
`-32600`; unknown method `-32601`; a request without the 2026-07-28 `_meta` (and no `initialize` before) `-32602`; another
protocol version `-32022` with `data.supported`. Everything the agent can fix comes back as a tool result with
`isError: true`, `structuredContent.error = {code, message}` and the text `code: message`:

| Code | Route | Meaning |
|---|---|---|
| `bad_arguments` | A, C | the arguments break the tool's schema (the message names the argument), or are contradictory; for `find_in_project` / `replace_in_project` also a pattern that does not compile (with the reason) or one that runs too long (`slow_pattern` in the message: make it simpler); for `set_name` a name over the list's rules (1 to 40 characters on one line, at most 200, one spelling per name) |
| `not_found` | A, C | no such project, page or line (the message lists what exists) |
| `hidden` | A, C | the page is hidden (`page_action` `hide`): it is left out of the reading, editing and export tools; `page_action` `show` brings it back |
| `unknown_tool` | A, C | no tool of that name on this route |
| `busy` | A, C | the project is being worked on right now; ask again when it is done, or stop it |
| `refused` | A, C | the app refused the value (its own sentence: a font of another language, a bad link, a direction the language does not have, a bad setting or frame) |
| `not_available` | A, C | switched off here (links), or the route cannot do it; on a hosted Willtoon without the multi-page edit (`features.edits`): `set_name`, and `replace_in_project` over more than one page; on one without `features.letter`: a lettering of the agent's own, and `hand_in_translations` over more than one page while it has no `features.edits_full`. Also `export_psd` on a machine that has not the PhotoshopAPI / psd-tools package the export imports: the app's own sentence names the package and says to run the installer (the route's 501, not a 404) |
| `nothing_to_do` | A, C | stop a project not at work, continue a done project, download a project with no lettered page (A); `undo_drawing` when the page's newest step is not a drawing step that can be undone |
| `no_undo` | A, C | `undo`: the page is at its base (nothing to undo) |
| `no_redo` | A, C | `redo`: no step is undone (a new change drops the undone ones) |
| `history_locked` | A, C | `undo` / `redo` / `undo_drawing` while the page is locked; `error.locked` = `running` (the project is being worked on), `waiting` (A: the page waits for the translator model), `no_base` (not lettered yet) or `project` (C: not every page of the project is lettered; ▶ Continue in the page first): `wait_for_project`, then try again |
| `stale` | A, C | the page's drawing changed meanwhile (the page, another agent or another tab stored a change); read it again, then repeat the call. `undo_drawing` with `rev`: the drawing is no longer at that rev, nothing was undone. `replace_in_project` with `expect_total`: the search gives another total now, nothing was changed (find again) |
| `pictures_off` | A, C | pictures are not allowed (`--no-pictures`, or the address's switch is off) |
| `too_big` | A, C | a file or picture over the limit |
| `file_error` | A | a path that is not full, not there, not a file / folder, not readable / writable |
| `unauthorized` | A | the local app needs its access key |
| `server_unreachable` | A, C | the local app (A) or the hosted service (C) does not answer |
| `server_error` | A, C | the app or the service failed (5xx) |



## 7. Parity: every manual action → its tool

| # | Where in the page | Manual action | Tool | Route C |
|---|---|---|---|---|
| 1–16 | New project form | From, Into, Reading direction, Direction of the lettering, drop / choose files, links, name, Lettering, Letter size, Page layout, ALL CAPS, Honorifics, Translator model, Show the translator each page picture, Also translate sound effects, Translate | `new_project` (`options`, `files` / `pages_inline`, `links`, `title`) | — |
| 17 | ✎ Edit mode, lines (row or line card) | change the translation | `edit_line` (or `apply_page_edits`) | yes |
| 18 | ✎ Edit mode, lines (row or line card) | keep original | `set_line_keep` | yes |
| 19 | ✎ Edit mode, lines (row or line card) | letter size of a line | `set_line_style` `size` | yes |
| 20 | ✎ Edit mode, lines (row or line card) | font of a line | `set_line_style` `font` | yes |
| 21 | ✎ Edit mode, lines (row or line card) | direction of a line (where the target letters both ways: ja, zh-hans, zh-hant) | `set_line_style` `direction` | yes |
| 22 | ✎ Edit mode, lines (row or line card) | Correct the source | `correct_source` | yes |
| 23 | ✎ Edit mode, lines (row or line card) | Re-translate this line | `translate_line_again` | yes |
| 24 | ✎ Edit mode, lines (row or line card) | Apply (several lines at once) | `apply_page_edits` | yes |
| 25 | Project bar, ⋯ menu | Re-translate page | `translate_page_again` | yes |
| 26 | Project bar, ⋯ menu | Re-read page | `read_page_again` | yes |
| 27 | Project bar, ⋯ menu | Rename | `rename_project` | yes |
| 28 | Project bar / reader | Page turning (button, reader key D) | `set_reading_direction` | yes |
| 29 | Reader | strip / page by page (key S) | `set_strip_view` | yes |
| 30 | Project bar, ⋯ menu | Source links: add / change / remove | `set_source_links` | — |
| 31 | Library | ★ star / unstar | `star_project` | — |
| 32 | Library | drag inside ★ Starred | `order_starred` | — |
| 33 | Library | drag a project to its own place | `order_projects` | — |
| 34 | Project bar, Now | Stop | `stop_project` | — |
| 35 | Now | ✕ take a waiting project out of the line | `stop_project` | — |
| 36 | Project bar | Continue | `continue_project` | — |
| 37 | Project bar, ⋯ menu | Delete this project | `delete_project` | — |
| 37a | Page, ⋯ menu | Hide this page | `page_action` `hide` | yes |
| 37b | Project view, Hidden pages | Show again | `page_action` `show` (or `undo` of the hide step) | yes |
| 37c | Page, ⋯ menu | Delete this page for good | `page_action` `delete` (`confirm: true`) | yes |
| 38 | Project bar, ⋯ menu | Download .cbz | `export_project` | — |
| 39–43 | Settings, per target language | font, size, lettering direction, ALL CAPS, honorifics | `update_settings` `targets` | — |
| 44 | Settings, per source language | reading direction | `update_settings` `sources` | — |
| 45 | Top bar (⋯) | Free memory (unload the translator model) | `free_translator_memory` | — |
| 46 | ✎ Edit mode, a text box | move / resize a line's text box | `set_line_frame` (or `apply_page_edits` `box`) | yes |
| 47 | ✎ Edit mode, a text box | Text box: automatic | `set_line_frame` `box: null` | yes |
| 48 | — (an agent's only: the app has no button for it) | the page's panels: set, move, resize, take out | `set_panel_frames` (or `apply_page_edits` `panels`) | yes |
| 49 | — (an agent's only) | the page's panels: back to automatic | `set_panel_frames` `panels: null` | yes |
| 50 | Drawing editor | Fill an area (colour, gap tolerance, keep the lines / cover) | `fill_area` (aimed with `list_fill_areas`) | yes |
| 51 | Drawing editor | Brush | `draw_strokes` `kind: "brush"` | yes |
| 52 | Drawing editor | Eraser "to paper" | `draw_strokes` `kind: "erase"` | yes |
| 53 | Drawing editor | Eraser "my edits only" | `draw_strokes` `kind: "erase_edits"` | yes |
| 54 | Drawing editor | Frame shapes: a panel becomes a shape | `set_frame_shape` `panel` | yes |
| 55 | Drawing editor | Frame shapes: drag a corner, add / remove a corner, thickness, colour, cover | `set_frame_shape` `frame` | yes |
| 56 | Drawing editor | Frame shapes: + new shape | `set_frame_shape` `points` | yes |
| 57 | Drawing editor | Frame shapes: Del a shape | `remove_frame_shape` | yes |
| 58 | Drawing editor | Undo | `undo_drawing` | yes |
| 59 | Drawing editor | Remove (this page's drawing) | `clear_page_drawing` | yes |
| 60 | ✎ Edit mode, drawing editor | Undo (Ctrl+Z / ⌘Z) | `undo` | yes |
| 61 | ✎ Edit mode, drawing editor | Redo (Ctrl+Shift+Z / Ctrl+Y) | `redo` | yes |
| 62 | 🔍 Find (in ✎ Edit mode) | find a word or phrase in the project (match case, whole word, pattern, where to look, only lines whose original holds) | `find_in_project` (reading) | yes |
| 63 | 🔍 Find | Replace (one line, on this page, all) | `replace_in_project` (`only` = given lines, `pages` = given pages) | yes |
| 64 | 🔍 Find (its proper nouns) | the project's proper nouns (uses, to check) | `get_names` (reading) | yes |
| 65 | 🔍 Find (its proper nouns) | Change spelling everywhere (also replace other spellings), Not a proper noun, Use again, + Proper noun | `set_name` | yes |
| 66 | ✎ Edit mode | drag a text on the translated page, Apply | `move_line` (or `set_line_frame`) | yes |
| 67 | Drawing editor, Draw | Colour "From the page" (and the thickness shown) | `get_page_colors` (reading) | yes |
| 68 | ✎ Edit mode's tools; a leftover spot's card | ➕ "+ Text box": drag a box over text the reader missed, Add (read, translated, lettered); 🔎 a leftover spot's Fix it (the same, over the spot's box) | `add_text_box` | yes (where `features.addbox`) |
| 69 | ✎ Edit mode, lines (row or line card), a line marked 🤖 (lettered by your AI agent) or ⚠ (its lettering out of date) | "Use this app's lettering", Apply | `letter_lines` `lettering: "app"` (the line's text unchanged) | yes |
| — | (reading) | the list, a project, its lines and frames, its pictures, its drawing and the areas a fill can take, a page's history, Now, the translator chip, Settings as they are, the languages and fonts; ☑ the marked lines; 🤖 the whole project's text, the lettering guide, the original lettering's facts, the review pictures | `list_projects`, `get_project`, `get_page_lines`, `get_page_picture`, `get_page_drawing`, `list_fill_areas`, `get_history`, `wait_for_project`, `get_translator_status`, `get_settings`, `get_app_info`, `list_marked_lines`, `get_project_text`, `get_lettering_guide`, `get_lettering_facts`, `get_line_review` | all but `get_translator_status`, `get_settings` |

**Every manual action that changes something has a tool on the local app** (rows 1–69 and 37a–37c); rows 62, 64 and
67 are looking actions, listed with their reading tools. Some tools have no row of their own: ☑ `reply_to_mark` (the
agent's answer to a mark; the person ticks and comments in the page), 🤖 `hand_in_translations` (the page's own edit of
a line's text is `edit_line`) and `letter_lines` with a `spec` or an SVG (the agent's own lettering; in the page a person
sets size, font and direction per line, and this app letters; its `"app"` form is row 69: in the page, 💾 Apply sends the
line's `look: "app"`, so on a 🤖 page the line counts as lettered and the agent sees the choice), and the page's Export box and script import (`export_script`, `export_psd`,
`import_script`, route A). 🔎 "Not a miss" on a leftover spot (and its Undo) is kept in the marked-lines set and, like a
tick, is the person's own: no tool sets it (see Marked lines above). In all: **62 tools on the local app** (43 changing, 19 reading); **46 on the hosted
service** (29 changing, 17 reading): every action inside a project (rows 17–29, 37a–37c and 46–69; 63 and 65 over
several pages only where the Worker has the multi-page edit, `features.edits`; 68 only where it has `features.addbox`),
plus the marks and the 🤖 tools (§6a); the rest stays in the page. In the drawing editor, 💾 Save has no tool of its own (every drawing
tool stores its change at once).

What the page does that changes nothing stored, so has no tool: turning pages, the side-by-side / original / translation
views, 🔲 boxes, the reader's open / close, fit width, full screen, key list, 🌐 the page's language, folding
the ★ group or the 🔗 source box, 📋 copying a link, ✕ clearing the form's files, the form choices this browser remembers,
the access-key prompt, showing or hiding the frames, the drawing editor's zoom, 🔎 the leftover spots' Show the first
and ‹ › (they open a page and point at a spot).

## 8. What the frame edit does not do

- It changes only frames that exist. A frame for text the reader did not find (that needs reading, erasing and
  translating: a model run) and removing a line are not part of it, by hand or by tool.
- What was erased stays as it was: a frame moves the new letters, not the erasing.
- 🔎 Re-read page (`read_page_again`) finds everything anew and so drops the page's hand frames (↶ Undo brings
  them back).
- In a hand text frame the letters are set inside exactly that rectangle (no balloon shape, no search for a better place,
  no keeping off the drawing's ink); a text too long for it at the smallest size reaches past it (`does_not_fit`).

## 9. Protocol notes (for implementers)

- **Framing (stdio, route A):** one JSON-RPC 2.0 message per line, UTF-8, no embedded newline; stdout carries only
  messages; stderr one start line and fatal errors, never content. Batches (a JSON array) are refused with `-32600`. The
  bridge ends when its input closes (after finishing what runs).
- **Modern (2026-07-28):** every request carries `_meta["io.modelcontextprotocol/protocolVersion"] = "2026-07-28"` and
  `_meta["io.modelcontextprotocol/clientCapabilities"]`; results carry `resultType: "complete"` and
  `_meta["io.modelcontextprotocol/serverInfo"]`. `server/discover` → `supportedVersions` (the bridge: `["2026-07-28"]`),
  `capabilities: {tools: …, prompts: …}`, `instructions`. `tools/list`
  → all tools at once; a cursor is refused. `prompts/list` → all prompts at once; `prompts/get` with a name it does not know or an argument that is not
  one short line of plain text (≤ 200 characters) → `-32602`.
- **Legacy:** `initialize` answers the revision asked if it is one the server speaks, else `2025-11-25`; from then on
  requests without `_meta` are served in that revision (no `resultType`). `notifications/initialized` is ignored; `ping`
  answers.
- **Cancellation:** `notifications/cancelled` with the `requestId` stops `wait_for_project` on the bridge; a cancelled
  request gets no answer. Requests run concurrently.
- **Tool names:** lower case, letters and `_` only. Tool results report tool failures with `isError: true` (never as
  protocol errors), as the specification asks, so the model can correct itself.
- **No sign-in for the agent:** the bridge does not use MCP's optional authorization part. Route A needs nothing (or the
  local app's own access key).

## 10. The seam: one tool list, two back ends

```
tools.json ──► tools.mjs makeTools(defs, backend, host) ──► list() / call(name, args, ctx)
                         ▲                     ▲
           backend: the projects      host: what the place it runs in can do
```
- `mcp/tools.mjs` holds every tool's behaviour and imports nothing from Node, so it runs in Node (the bridge) and in the
  browser tab (route C). `makeTools` offers only the tools whose `routes` hold `host.route`. The drawing tools do their
  pixel work there with the shared drawing core `mcp/draw_core.mjs` (the same file the page's editor uses; its PNG
  reader and writer work only in Node, so a back end hands over pictures already opened).
- **backend** = an object with these async methods (throwing `ToolError(code, message)`): `info()`, `listProjects()`,
  `project(id)` (= `GET /api/projects/{id}`: the job + pages with units), `picture(id, kind, name)` → `{bytes, mimeType}`,
  `edit(id, page, units, panels?)` → `{queued}`, `redo(id, page, what)`, `rename(id, title)` → `{title}`, `reader(id,
  patch)` → `{reader}`, `links(id, urls)` → `{urls}`, `stop(id)`, `resume(id)`, `remove(id)`, `exportProject(id)` →
  `{bytes, name}`, `exportLayer(id, page?)` → `{bytes, name, single, entries}`, `pageAction(id, page, action)` (`hide` \| `show` \| `delete`; the tool sends `delete` only with the user's `confirm`) → the answer of CONTRACT §5 `POST …/pages/{page}/{action}`, `favorites()`, `setFavorite(id, on)`, `orderFavorites(ids)`, `orders()`, `setOrders(ids)`,
  `settings()`, `putSettings(partial)`, `llm()`, `llmStop()`, `create({files: [{name, bytes}], urls, title, options})` →
  `{id}`; for the drawing (pictures = `{width, height, data}`, RGBA bytes): `drawInfo(id, page)` → `{rev, size, frames,
  parts, undo, stale_size}`, `drawLoad(id, page)` → the same + `page` (the lettered page), `mul`, `top` (a picture or
  null; null both when the stored layers are of another page size, then `stale_size: true`), `drawSave(id, page,
  {base_rev, frames?, mul?, top?, frames_png?})` (a picture, null = remove, left out = unchanged) → `{rev}` (throws
  `stale`), `drawUndo(id, page, rev?)` → `{rev}` (throws `nothing_to_do`, and `stale` when `rev` is given and the
  drawing has another), `drawClear(id, page)` → `{rev, removed}`; for the page's history: `history(id, page)` →
  `{page, cursor, steps: [{id, who, what, n?, t (seconds), undone}], can_undo, can_redo, locked, pending?}`,
  `historyUndo(id, page)` and `historyRedo(id, page)` → the same after the step (+ `queued` when the page is lettered
  in a task, + `cancelled` when pending work was called off); they throw `no_undo` / `no_redo`, and `history_locked`
  with `extra.locked` (`ToolError(code, message, {locked})`); for 🔍 find and replace and 📛 the proper nouns:
  `editMany(id, {what: "replace" | "names", pages?: [{page, units: [{id, tr, was}]}], names?: {set?, done?}})` → the
  answer of CONTRACT §5 `POST …/edits`, or `{lettering: "queued"}` from a back end that only queues the change (used
  when `info().features.edits` is true; without it one page's lines go through `edit`). The search itself runs in
  `tools.mjs` with the shared find core `mcp/find_core.mjs` (the same file the page's 🔍 uses): a back end never gets
  a pattern, only each line's finished new text. Every writing method of route A sends `X-Willtoon-Who: agent`. For
  who translates: `letter(id, {pages: [{page, lines: [{id,
  tr?, was?, lettering?}]}]})` → `{lettering: "queued"}`, `crop(id, kind, name, rect, maxSide)` →
  `{width, height, data, rect, page_size}` (RGBA, never enlarged), `addBox(id, page, {box, src?, tr?, kind?})` →
  `{page, queued, lettering: "queued"}`; they throw `not_available`, `too_big`, `user_editing`, `pictures_off`,
  `refused`, `not_found`, `bad_arguments`. On route A `mcp/backend_local.mjs` maps them to CONTRACT §5
  `POST …/letter` (its answer as it is, with `skipped`, `clamped` and per page `step`), `POST …/pages/{page}/addbox`
  (`dry` = what the box would say) and the file route's `?crop=…&max=…` (the rectangle used and the scale from
  `X-Willtoon-Crop`); a back end without them answers `not_available` for the tools that need them. The seven 🤖 tools'
  code is `mcp/letter_tools.mjs` (spread into `makeTools`), the review picture's `mcp/review_core.mjs` (the rectangle
  round a line, the panels side by side, the corner marks); both import nothing from Node.
- **host** = `{route: "local" | "hosted", picturesAllowed, picturesLevel?, encodePNG?(rgba), lettering?,
  readFile?(path), saveFile?(folder, name, bytes), runFind?(op, args)}`. `picturesAllowed` = may *this call* hand out a
  picture; `picturesLevel` = the address's level (`"off"` \| `"agent_pages"` \| `"all"`, route C); `encodePNG` turns
  RGBA into PNG bytes in the place the tools run; `lettering` = the lettering guide (`mcp/lettering.json`), or null. `runFind` runs a pattern search off the main thread with a time limit (`op` = `findInProject` |
  `replacePlan`; it rejects with `{code, message}`, `slow_pattern` when the time ran out): the bridge 5 s, the tab 3 s
  (a worker). Without it a pattern is searched in place, without a limit.
- **Route A:** `mcp/backend_local.mjs` (HTTP to the local app, CONTRACT §5); host `route: "local"`, `readFile` and
  `saveFile` on the computer, `picturesAllowed` unless `--no-pictures`. It does not reach the hosted service.
- **The page:** it serves only `web/`, so `web/mcp/` holds byte-identical copies of the tool files of `mcp/` (`python tools/sync_mcp.py` writes them, `--check` compares); the panel border a frame shape starts from is measured by the core's `measureBorder` in the page's editor too.

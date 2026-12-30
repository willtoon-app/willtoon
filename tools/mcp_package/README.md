# Willtoon for your AI agent

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-willtoon-app-willtoon-9699b06e/badge.svg)](https://www.tensorblock.co/mcp/servers/github-willtoon-app-willtoon-9699b06e)

[Willtoon](https://willtoon.com) translates comics from and into many languages and letters the translation back into
the page. With this connector your own AI agent works in the Willtoon app on your computer. It fits Claude Desktop,
Claude Code, the ChatGPT desktop app, Codex, Gemini CLI, VS Code, Cursor and any other app that can start a local MCP
server:

- read a project's lines, fix a translation, or write the translation itself;
- find and replace over a whole project, keep a name the same on every page;
- change font, size, colour and place of the lettering;
- fill, draw and erase on the art, move the frames;
- undo and redo, step by step;
- start, continue and export projects.

Just ask, for example: *"List my Willtoon projects"* or *"The hero's name is Mina, not Mena. Fix it on every page."*

## What you need

1. **The Willtoon app, running on the same computer.** It is free and open source: REPO-ADDRESS. It needs Windows or
   Linux and an NVIDIA graphics card.
2. **Node.js 18 or newer** (https://nodejs.org).

No such computer, or your agent runs in a browser (claude.ai, chatgpt.com)? Then use Willtoon at https://willtoon.com:
your agent connects there without this package. Open Willtoon, press **🤖 My AI Agent**, then **Connect an agent**.

## Add it to your app

**Claude Desktop, Cursor and other apps with a settings file:**

```json
{
  "mcpServers": {
    "willtoon": {
      "command": "npx",
      "args": ["-y", "NPM-NAME"]
    }
  }
}
```

**ChatGPT desktop app:** Settings → MCP servers → Add server, choose STDIO, command `npx` with the arguments
`-y NPM-NAME`; Save, then Restart.

**Claude Code, Codex, Gemini CLI, VS Code**, one line each:

```
claude mcp add --scope user --transport stdio willtoon -- npx -y NPM-NAME
codex mcp add willtoon -- npx -y NPM-NAME
gemini mcp add -s user willtoon npx -- -y NPM-NAME
code --add-mcp '{"name":"willtoon","type":"stdio","command":"npx","args":["-y","NPM-NAME"]}'
```

Then start your app again and ask it: *"List my Willtoon projects."*

If it says that Willtoon does not answer, start the Willtoon app (its page opens in your browser) and ask again.

## Settings, only if you need them

| Setting | What it does |
|---|---|
| `WILLTOON_SERVER` (environment) or `--server` | The app's address, if you changed its port. Without it: `http://127.0.0.1:8190` |
| `WILLTOON_TOKEN` (environment) | The app's access key, if you gave it one |
| `--no-pictures` | Your agent gets text only, never a picture of a page |
| `--export-dir <folder>` | Where exported projects are saved. Without it: your Downloads folder |

## Good to know

- This connector talks to your Willtoon app and to nothing else. What your agent reads also goes to the AI service that
  runs your agent, under its terms.
- It opens a file on your computer only when your agent names that file (pictures for a new project, a script to bring
  in). What it saves is always a new file; it never writes over one.
- Edits on a page can be undone. Deleting a project or a page cannot; agents are told to ask you first.
- Every tool and its limits: REPO-ADDRESS/blob/main/docs/MCP.md

## Licence

AGPL-3.0-only. The source is in the `mcp` folder of REPO-ADDRESS.

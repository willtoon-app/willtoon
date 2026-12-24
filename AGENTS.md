# AGENTS.md: connect yourself to Willtoon

You are an AI agent, and your user asked you to connect to Willtoon, a comic translation app that speaks MCP (the Model
Context Protocol). Ask your user before you install anything or change a setting they did not ask for. Never print, log
or commit a key or a connection address.

## A. Your user gave you a willtoon.com address

It looks like `https://<relay host>/mcp/wtl1.…` (81 characters after `/mcp/`). It is a remote MCP server (Streamable
HTTP). The address itself is the key, so there is nothing else to log in to. Keep it out of shared files
(project-scoped settings, a repository) and out of logs. It works while your user's Willtoon tab is open.

Add it to yourself, user scope:

- Claude Code: `claude mcp add --scope user --transport http willtoon <address>`
- Codex: `codex mcp add willtoon --url <address>`
- Gemini CLI: `gemini mcp add -s user --transport http willtoon <address>`
- VS Code: `code --add-mcp '{"name":"willtoon","type":"http","url":"<address>"}'`
- Other apps: a remote MCP server with that URL, or the URL up to `/mcp` plus the header
  `Authorization: Bearer <the part after /mcp/>`.

Cannot change your own settings (a chat app)? Tell your user where to paste the address:

- Claude (claude.ai and the desktop app): Customize → Connectors → Add → Add custom connector, paste the address, then Add.
- ChatGPT (Business, Enterprise and Edu, on the web): Plugins → + → Add custom MCP server, paste the address as its URL.
- ChatGPT desktop app: Settings → MCP servers → Add server, paste the address as its URL, Save, then Restart.

## B. Willtoon on this computer

1. Find it: the folder that holds `mcp/willtoon_mcp.mjs` and `transapp/` (the one-line install names it `willtoon`).
   If your user told you the folder, use it. Not installed? Ask your user first, then follow "Quick start" in
   Willtoon's README.md (one line: `bootstrap.sh` on Linux, `bootstrap.ps1` on Windows).
2. Its port: `port` under `[server]` in `<folder>/config.toml` (8190 when it is not set). Check:
   `GET http://127.0.0.1:<port>/api/info` answers JSON with `"version"`; a 401 means the app has an access key (step 5).
   Nothing answers: start it with `<folder>/start.sh` (Windows: `start.bat`).
3. Node.js 18 or newer on the PATH (`node --version`). The bridge needs nothing else.
4. Add the bridge to yourself (stdio), with absolute paths (a path with a space goes in quotes):
   - Claude Code: `claude mcp add --scope user --transport stdio willtoon -- node <folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:<port>`
   - Codex (the ChatGPT desktop app shares its setup): `codex mcp add willtoon -- node <folder>/mcp/willtoon_mcp.mjs --server http://127.0.0.1:<port>`
   - Gemini CLI: `gemini mcp add -s user willtoon node <folder>/mcp/willtoon_mcp.mjs -- --server http://127.0.0.1:<port>`
   - VS Code: `code --add-mcp '{"name":"willtoon","type":"stdio","command":"node","args":["<folder>/mcp/willtoon_mcp.mjs","--server","http://127.0.0.1:<port>"]}'`
   - Apps that take a JSON block (Claude Desktop: Settings → Developer → Edit Config; Cursor: `~/.cursor/mcp.json`):
     `{"mcpServers":{"willtoon":{"command":"node","args":["<folder>/mcp/willtoon_mcp.mjs","--server","http://127.0.0.1:<port>"]}}}`
5. Access key: if the app has one (`token` or `token_file` under `[server]` in `config.toml`, or the environment
   variable `TRANSAPP_SERVER_TOKEN`), give it to the bridge as the environment variable `WILLTOON_TOKEN` (Claude Code
   and Codex: `--env WILLTOON_TOKEN=<key>`; a JSON block: `"env": {"WILLTOON_TOKEN": "<key>"}`). Read it where it is;
   never echo it.
6. Test: once your app has loaded the server (a new session, or its MCP reload), call `get_app_info`, then
   `list_projects`. Tell your user it worked; Willtoon's 🤖 My AI Agent button then shows Connected.

## What you can do there

Read and edit a project the way your user does (lines, names, lettering, frames, fill and brush, undo and redo); on
this computer also start, stop and export projects. Everything you read also goes to the AI service that runs you,
under its terms. The tools and their limits: `docs/MCP.md` in Willtoon's repository.

# Local Cowork

A local agentic workspace that runs entirely on your machine against Ollama. No cloud, no keys, no cost.

- **Chat + tools** on `qwen2.5-coder:7b` (any Ollama model can be picked in the UI), default context 8192 tokens.
- **Persistent memory**: facts and preferences are extracted from what you say, embedded, stored in SQLite, and injected into every prompt, across sessions.
- **Cowork tools**: list / read / search / write / edit files in a workspace folder and run PowerShell commands, with permission modes.
- **Modify App**: ask for a UI or feature change; the model reads this app's own source, you review a diff and a live preview, then apply. The page live-reloads. Every applied change is backed up and can be undone.

## Run

```
pip install -r requirements.txt
ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text
python run.py
```

Or double-click `start.bat`. The app opens on http://localhost:8000. If that port is busy it uses 8010, 8020 or 8030 and prints the address. Force one with `python run.py --port 8010`.

## Using it

The composer row mirrors Claude Code:

| Control | What it does |
| --- | --- |
| Cowork / Chat / Modify App | Tools on, tools off, or edit this app's own source |
| Permission | **Ask**: confirm writes and commands. **Accept edits**: writes run, commands ask. **Auto**: everything runs except blocked commands |
| Model | Any chat model installed in Ollama |
| Effort | Low / Medium / High = 4 / 8 / 16 tool steps and a bigger output budget; High also plans first |
| Context ring | Tokens used by the last request out of `num_ctx`; click to change the window (4k to 32k) |

Left sidebar: sessions, and the memory store with its saved/recalled log. Right panel: workspace files (view, edit, preview HTML), a preview pane, and the Changes tab for self-edits. Click the folder chip in the top bar to point the workspace at any folder.

## Safety

- The server binds to `127.0.0.1` only.
- File tools cannot leave the workspace folder.
- Read-only commands (`ls`, `cat`, `git status`, ...) run without asking. A blocklist of destructive commands (recursive deletes outside the workspace, format, shutdown, registry edits, ...) is refused in every mode. This is a best-effort filter, not a sandbox: keep the permission mode on **Ask** unless you trust the task.
- Self-edits are syntax-checked (Python via `ast`, JS via `node --check` when Node is installed), shown as a diff first, and backed up to `data/backups/` before writing.

## Layout

```
run.py              launcher (uvicorn with reload on app/)
app/main.py         HTTP routes
app/agent.py        chat loop, context trimming, tool calls, approvals
app/tools.py        workspace tools and command permission rules
app/memory.py       extraction, embeddings, recall
app/selfedit.py     Modify App: plan, edit, diff, apply, undo
app/ollama.py       Ollama client
static/             frontend (plain HTML/CSS/JS, no build step)
static/custom.js    where Modify App puts new UI features
data/               SQLite database and backups (git-ignored)
workspace/          default workspace folder
DESIGN.md           design tokens and UI rules for the frontend
```

## Limits worth knowing

- A 7B model is the ceiling. Small, additive changes ("add a dark mode toggle", "add a button that clears the chat") work well in Modify App; large refactors usually do not. Larger files are edited with search/replace blocks and the context window is raised automatically for that one request.
- Memory extraction costs one short extra model call after each reply.
- If `nomic-embed-text` is not installed, memory falls back to a built-in hashed embedding (works, less accurate) and re-embeds automatically once the model is available.

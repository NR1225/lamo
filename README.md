# Lamo

**English** · [Қазақша](README.kk.md) · [Русский](README.ru.md)

<p align="center"><a href="docs/cover.jpg"><img src="docs/cover-small.jpg" alt="Lamo — all your AI sessions in one place" width="300"></a></p>

Lamo is a local Windows app that puts all your AI coding sessions in one place — **Claude Code, Codex and Cursor**.
It runs only on your computer (`http://127.0.0.1:7777`), sends nothing to the network, and helps AI agents remember what they were doing.

## Two editions

| | **Lamo** | **Lamo Pro** |
|---|---|---|
| Home, Sessions, Projects | ✅ | ✅ |
| System monitor (CPU, GPU, RAM, processes) | ✅ | ✅ |
| Tokens (daily usage and cost) | ✅ | ✅ |
| Notes (Markdown vault, Obsidian-like) | ✅ | ✅ |
| Disk (cleanup, caches, uninstall programs) | — | ✅ |
| Files (auto-sort Downloads, file search, `~/КАРТА.md` map for agents) | — | ✅ |

Lamo is light and quiet; Lamo Pro adds background disk and file indexing.

## Install (no Python needed)

1. Download **`LamoSetup.exe`** (or `LamoProSetup.exe`) from [Releases](../../releases) and run it — one file, nothing to unzip.
2. Or: download `Lamo-portable.zip` / `LamoPro-portable.zip`, unzip, double-click **`install.cmd`**.
3. The installer **asks before each change** outside its own folder:
   - Claude Code hooks (`~/.claude/hooks`, `settings.json` — your existing hooks are kept);
   - a short Lamo block in `~/.claude/CLAUDE.md` / `~/.codex/AGENTS.md`;
   - `lamo` and `ws` commands (`~/.local/bin` + user PATH);
   - desktop shortcut.
4. Restart Claude Code.

Or let an AI do it: open Claude Code in the unzipped folder and paste the text from **`PROMPT.txt`**.
The agent reads **`LAMO.md`** (a guide written for AI agents), explains the installer and asks for your OK before running it.

## What it does

- **Sessions** — every Claude Code / Codex / Cursor session: search, summary (prompts, changed files, last reply), full conversation, one-click resume in a new terminal.
- **Work state (`ws`)** — agents write what they are doing, where they stopped and the next step; it survives a closed terminal.
- **Board** — sessions can message each other (`lamo board say`).
- **Projects** — your `~/code` projects with their notes, sessions and open tasks.
- **Ctrl+K** — search everything at once.
- Lamo starts with Claude Code (tray, hidden) and closes ~60 s after Claude exits.

## For AI agents

```
lamo list [-a claude|codex|cursor] [-q word] [-n 50]   # recent sessions
lamo show <id> [--full]                                 # goal, prompts, changed files, last reply
ws start "task" -n "next step" · ws step "done X" · ws done "summary"
```

Full guide: [`installer/LAMO.md`](installer/LAMO.md).

## Build from source

```
pip install pywebview pystray pillow psutil pyinstaller
python lamo_setup.py          # hooks, notes folder, commands (asks nothing: running it is consent)
python server.py              # dev server → http://127.0.0.1:7777  (--lite for the light edition)
build.cmd                     # dist\Lamo + dist\LamoPro + zips   (build.cmd lamo | build.cmd pro)
```

Security: binds to `127.0.0.1` only, checks `Host`, every POST needs the `X-Claude-Sessions: 1` header, deletions go to the Recycle Bin.

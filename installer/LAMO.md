# Lamo — guide for AI agents

You are Claude Code, Codex or Cursor and someone gave you Lamo. Everything you need is here.
(The user may speak Kazakh, Russian or English — answer in their language.)

## What it is
A local Windows app (pywebview window + tray icon) with an HTTP server on **http://127.0.0.1:7777** (localhost only, nothing goes to the network).
It collects Claude Code, Codex and Cursor sessions, projects, notes and token usage in one place.

Two editions, same code, told apart by the exe name:
- **Lamo** (`Lamo.exe`) — Home, Sessions, Projects, System, Tokens, Notes.
- **Lamo Pro** (`LamoPro.exe`) — plus Disk (cleanup, uninstall programs) and Files (sort Downloads, file search, `~/КАРТА.md`).
Only one runs at a time (both use port 7777).

## Installing (no Python needed)
1. Read `install.ps1` first and tell the user in 1–2 sentences what it does. **Do not run it without the user's OK.**
2. It is interactive (asks Y/n questions), so ask the user to run it themselves:
   double-click `install.cmd`, or in Claude Code type `! powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1`.
3. What the installer does:
   - copies this folder to `%LOCALAPPDATA%\Programs\Lamo` (or `LamoPro`), Start-menu shortcut, optional desktop shortcut;
   - asks permission for each outside change and saves the answers to `~/.claude/lamo_consent.json`
     (`hooks`, `agents_md`, `commands` — true/false);
   - starts Lamo. On start Lamo applies only what was allowed:
     - `hooks`: `session_memory.py`, `notes_sync.py`, `work_state.py`, `lamo_board.py` → `~/.claude/hooks/` (existing files are not overwritten)
       and SessionStart / UserPromptSubmit / PostToolUse / Stop entries in `~/.claude/settings.json` (existing hooks are kept);
     - `agents_md`: a `<!-- lamo:start -->…<!-- lamo:end -->` block in `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`;
     - `commands`: `lamo` and `ws` in `~/.local/bin`, added to the user PATH.
   - The notes folder `~/Lamo/Жазбалар` is always created (`LAMO_VAULT` env overrides it).
   - If Lamo.exe is started without the installer, it asks once with a Yes/No dialog.
4. Check: `curl -s -o NUL -w "%{http_code}" http://127.0.0.1:7777/` → `200`; `lamo list -n 5` works (new terminal, PATH).
5. Tell the user to restart Claude Code — hooks load at session start.

Lamo runs only while Claude Code is open: the SessionStart hook starts it hidden in the tray (path from `~/.claude/lamo_app.json`), it exits ~60 s after Claude closes.

## Using it as an agent
- `lamo list [-a claude|codex|cursor] [-q word] [-n 50]` — recent sessions; `lamo show <id> [--full]` — goal, prompts, changed files, last reply.
- Work state that survives a closed terminal: `ws start "task" -n "next step"`, `ws step "…"`, `ws next "a" "b"`, `ws block "waiting for …"`, `ws done "…"`, `ws log "…"`.
  The SessionStart context shows unfinished tasks — mention them to the user first.
- `lamo board say "text" --sid <your session_id>` — message other sessions.
- Pro only: `lamo find <words>`, `lamo map`, `lamo tidy`.

## HTTP API (127.0.0.1:7777)
GET: `/api/sessions`, `/api/session/<id>`, `/api/projects`, `/api/tasks`, `/api/tokens`, `/api/stats`, `/api/search?q=`, `/api/notes/{tree,read,search}`.
Every POST needs the header `X-Claude-Sessions: 1`. Pro adds `/api/disk/*`, `/api/files/*`.

## Troubleshooting
- Page does not open → something else uses port 7777: `netstat -ano | findstr 7777`.
- Hooks do nothing → check `~/.claude/lamo_consent.json` (`hooks: true`), start Lamo once, restart Claude Code.
- Change answers → edit or delete `~/.claude/lamo_consent.json` and start Lamo again (deleting it shows the dialog).
- Quit: tray icon → «Шығу» (Exit). Closing the window only hides it to the tray.
- Uninstall: quit from tray, delete `%LOCALAPPDATA%\Programs\Lamo`, the shortcuts, the Lamo entries in `~/.claude/settings.json`
  and the `lamo:start` blocks; optionally `~/.claude/hooks/{session_memory,notes_sync,work_state,lamo_board}.py`.

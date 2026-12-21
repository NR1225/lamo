"""Lamo-ны осы компьютерге орнату/жөндеу — әр іске қосылғанда тексеріледі (идемпотентті).

1. ~/.claude/hooks/ — жоқ hook-тарды Lamo ішіндегі көшірмеден қояды (барын өзгертпейді; --force — жаңартады)
2. Жазбалар папкасы (LAMO_VAULT немесе ~/Lamo/Жазбалар; ескі ~/Obsidian/Projects бір рет көшіріледі)
3. ~/.claude/settings.json — Lamo hook-тары тіркелмесе, қосады (бар баптауға тимейді)
4. ~/.local/bin/ws.cmd, lamo.cmd + PATH
5. AI-ларға нұсқау: ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md (белгіленген блок ғана жаңартылады)
Ешқайда желіге шықпайды.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

HOME = Path.home()
CLAUDE = HOME / ".claude"
HOOKS = CLAUDE / "hooks"
BIN = HOME / ".local" / "bin"
FROZEN = getattr(sys, "frozen", False)
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
HOOK_NAMES = ("session_memory", "notes_sync", "work_state", "lamo_board")

# (оқиға, hook, режим, timeout)
HOOK_PLAN = [
    ("SessionStart", "notes_sync", None, 30),
    ("SessionStart", "session_memory", "start", 30),
    ("SessionStart", "lamo_board", "start", 10),
    ("UserPromptSubmit", "lamo_board", "prompt", 10),
    ("PostToolUse", "lamo_board", "tool", 10),
    ("Stop", "session_memory", "save", 30),
    ("Stop", "lamo_board", "stop", 10),
    ("SessionEnd", "session_memory", "save", 30),
]

MARK_A, MARK_B = "<!-- lamo:start -->", "<!-- lamo:end -->"

CLAUDE_BLOCK = """# Lamo — басқа AI сессиялары
Бұл компьютердегі Claude Code, Codex және Cursor сессиялары Lamo-да бір жерде (тек осы компьютерде, http://127.0.0.1:7777).
Басқа AI (немесе басқа Claude сессиясы) не істегенін білу керек болса — Bash арқылы:
- `lamo list` — соңғы сессиялар (`-a codex|cursor|claude`, `-q сөз`, `-n 50`)
- `lamo show <id>` — мақсаты, соңғы сұраулар, өзгерген файлдар, соңғы жауап; `--full` — толық әңгіме
Пайдаланушы «Codex/Cursor не істеді», «ана жақта не болды» десе — алдымен осыны қара.
Жұмыс жағдайы: `ws start|step|next|block|done|log` (толығы SessionStart контекстінде).

## Файл іздеу — алдымен карта
Файл/папка/жоба керек болса, `find`/Glob/`ls` жүгіртпей тұрып:
1. `~/КАРТА.md` оқы (Lamo өзі жаңартады): жобалар топпен, құжаттар, Downloads санаттары, медиа.
2. Картада жоқ болса: `lamo find <сөз...>` (индекс бойынша, 1 с). Жаңа ғана жасалған болса: `--fresh`.
3. Downloads-қа файл сақтасаң — түбіне емес, сай санат папкасына (`01 Оқу`, `05 Фото мен сурет`…); `lamo tidy` — жоспар."""

CODEX_BLOCK = """# Lamo — other AI sessions on this computer
Claude Code, Codex and Cursor sessions on this machine are indexed by Lamo (local only).
To see what another AI (or an earlier session) did, run in the shell:
- `lamo list` — recent sessions (`-a claude|cursor|codex`, `-q words`, `-n 50`)
- `lamo show <id>` — goal, recent prompts, changed files, last reply; add `--full` for the whole conversation
When the user asks what Claude/Cursor did, or to continue someone else's work, check this first.
To find a file or project, first read `~/КАРТА.md` (auto-updated map), then `lamo find <words>`; avoid broad `find`/`dir /s` scans.
The user writes in Kazakh/Karakalpak; reply in Kazakh."""

HOME_MD = """# Жобалар

Lamo осы vault-қа сессияларды (`Сессиялар/`), жобаларды (`Жобалар/`) және жұмыс жағдайын жазады.

---
## Қалай қолдану
- Жоба жазбасы: `Жобалар/<атауы>.md`, frontmatter `path:` — жоба папкасы.
"""


def vault():
    return Path(os.environ.get("LAMO_VAULT") or _default_vault())


def runner():
    """Hook/ws/lamo командасын іске қосатын бағдарлама: жиналған нұсқада lamoc.exe, әйтпесе python + lamo_cli.py."""
    if FROZEN:
        return [str(APP_DIR / "lamoc.exe")]
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe":
        py = py.with_name("python.exe")
    return [str(py), "-I", str(Path(__file__).resolve().parent / "lamo_cli.py")]


def _read_json(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def install_hooks(log, force=False):
    src = HERE / "hooks"
    if not src.is_dir():
        return
    HOOKS.mkdir(parents=True, exist_ok=True)
    for name in HOOK_NAMES:
        s, d = src / f"{name}.py", HOOKS / f"{name}.py"
        if s.exists() and (not d.exists() or (force and s.read_bytes() != d.read_bytes())):
            if d.exists():
                shutil.copy2(d, d.with_suffix(".py.bak"))
            shutil.copy2(s, d)
            log.append(f"hook орнатылды: {d}")


def ensure_vault(log):
    old, new = HOME / "Obsidian" / "Projects", HOME / "Lamo" / "Жазбалар"
    if not os.environ.get("LAMO_VAULT") and old.is_dir() and not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(new))
        try:
            old.parent.rmdir()  # ~/Obsidian бос қалса
        except OSError:
            pass
        log.append(f"жазбалар көшірілді: {old} → {new}")
    v = vault()
    for sub in ("", "Сессиялар", "Жобалар"):
        (v / sub).mkdir(parents=True, exist_ok=True)
    home = v / "Home.md"
    if not home.exists():
        home.write_text(HOME_MD, encoding="utf-8", newline="\n")
        log.append(f"vault жасалды: {v}")


def register_hooks(log):
    path = CLAUDE / "settings.json"
    settings = _read_json(path) if path.exists() else {}
    if settings is None:
        log.append("settings.json оқылмады (JSON қате) — hook-тар тіркелмеді")
        return
    hooks = settings.setdefault("hooks", {})
    run = runner()
    changed = False
    # Lamo папкасы көшірілсе — ескі lamoc.exe жолын жаңасына ауыстыру
    for groups in hooks.values():
        for g in groups if isinstance(groups, list) else []:
            for h in g.get("hooks", []):
                c = h.get("command", "")
                if "obsidian_sync" in c or "obsidian_sync" in (h.get("args") or []):  # ескі hook атауы
                    h["command"] = c.replace("obsidian_sync", "notes_sync")
                    if h.get("args"):
                        h["args"] = ["notes_sync" if a == "obsidian_sync" else a for a in h["args"]]
                    h.pop("statusMessage", None)
                    changed = True
                    c = h["command"]
                if c.lower().endswith("lamoc.exe") and not Path(c).exists() and FROZEN:
                    h["command"] = run[0].replace("\\", "/")
                    changed = True
    for event, name, mode, timeout in HOOK_PLAN:
        groups = hooks.setdefault(event, [])
        def text(h):
            return " ".join([h.get("command", "")] + [str(x) for x in h.get("args") or []]).replace("\\", "/")
        has = any((f"{name}.py" in text(h) or f"hook {name}" in text(h)) and (mode is None or f" {mode}" in text(h))
                  for g in groups for h in g.get("hooks", []))
        if has:
            continue
        args = [*run[1:], "hook", name] + ([mode] if mode else [])
        entry = {"type": "command", "command": run[0].replace("\\", "/"), "args": args, "timeout": timeout}
        if groups:
            groups[0].setdefault("hooks", []).append(entry)
        else:
            groups.append({"hooks": [entry]})
        changed = True
        log.append(f"hook тіркелді: {event} → {name} {mode or ''}".rstrip())
    if changed:
        CLAUDE.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_suffix(".json.lamo-bak"))
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def _shim_target_ok(p):
    try:
        t = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    exes = re.findall(r'"([^"]+\.(?:exe|py))"', t)
    return bool(exes) and all(Path(x).exists() for x in exes)


def install_shims(log):
    BIN.mkdir(parents=True, exist_ok=True)
    run = " ".join(f'"{x}"' if i != 1 or x != "-I" else x for i, x in enumerate(runner()))
    for name, sub in (("lamo", ""), ("ws", " ws")):
        p = BIN / f"{name}.cmd"
        if p.exists() and _shim_target_ok(p):
            continue
        p.write_text(f"@{run}{sub} %*\r\n", encoding="utf-8")
        log.append(f"команда жасалды: {p}")
    # Git Bash / sh (Claude Code-тың Bash құралы) .cmd-ті атсыз таппайды — кеңейтімсіз sh shim
    sh = " ".join(x if x == "-I" else '"' + x.replace("\\", "/") + '"' for x in runner())
    for name, sub in (("lamo", ""), ("ws", " ws")):
        p = BIN / name
        if p.exists():
            continue
        p.write_text(f'#!/bin/sh\nexec {sh}{sub} "$@"\n', encoding="utf-8", newline="\n")
        log.append(f"команда жасалды: {p}")
    add_to_path(str(BIN), log)


def add_to_path(folder, log):
    if os.name != "nt" or os.environ.get("LAMO_NO_PATH"):
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            try:
                cur, typ = winreg.QueryValueEx(k, "Path")
            except FileNotFoundError:
                cur, typ = "", winreg.REG_EXPAND_SZ
            parts = [x for x in cur.split(";") if x]
            norm = {os.path.normcase(os.path.expandvars(x)).rstrip("\\") for x in parts}
            if os.path.normcase(folder).rstrip("\\") in norm:
                return
            winreg.SetValueEx(k, "Path", 0, typ if typ in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ,
                              ";".join(parts + [folder]))
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 3000, None)
        log.append(f"PATH-қа қосылды: {folder} (жаңа терминалда күшіне енеді)")
    except OSError as ex:
        log.append(f"PATH өзгертілмеді: {ex}")


def put_block(path, block, log, create=True):
    if not path.exists() and not create:
        return
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = f"{MARK_A}\n{block}\n{MARK_B}"
    if MARK_A in text and MARK_B in text:
        out = re.sub(re.escape(MARK_A) + r".*?" + re.escape(MARK_B), lambda m: new, text, flags=re.S)
    else:
        out = (text.rstrip() + "\n\n" if text.strip() else "") + new + "\n"
    if out != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out, encoding="utf-8")
        log.append(f"нұсқау жаңартылды: {path}")


CONSENT = CLAUDE / "lamo_consent.json"   # орнатуда сұралған рұқсаттар: hooks, agents_md, commands
CONSENT_KEYS = ("hooks", "agents_md", "commands")
ASK_TEXT = ("Lamo will set itself up on this computer:\n\n"
            "1. Claude Code hooks: ~/.claude/hooks + ~/.claude/settings.json (existing hooks are kept)\n"
            "2. A short Lamo block in ~/.claude/CLAUDE.md and ~/.codex/AGENTS.md\n"
            "3. 'lamo' and 'ws' commands in ~/.local/bin (+ user PATH)\n\n"
            "Nothing is sent over the network. Allow?\n"
            "(Lamo өзін баптайды: Claude hook-тары, CLAUDE.md блогы, lamo/ws командалары. Рұқсат па?)")


def consent(ask=True):
    """Рұқсат: install.ps1 жазады; жоқ болса жиналған нұсқа бір рет терезе арқылы сұрайды."""
    c = _read_json(CONSENT)
    if isinstance(c, dict):
        return {k: bool(c.get(k)) for k in CONSENT_KEYS}
    if not (ask and FROZEN):
        return {k: True for k in CONSENT_KEYS}   # көзден қолмен іске қосу (python lamo_setup.py) — келісім ретінде
    try:
        import ctypes
        yes = ctypes.windll.user32.MessageBoxW(None, ASK_TEXT, "Lamo", 0x4 | 0x20 | 0x40000) == 6   # Yes/No, ?, topmost
    except Exception:
        yes = False
    c = {k: yes for k in CONSENT_KEYS}
    CLAUDE.mkdir(parents=True, exist_ok=True)
    CONSENT.write_text(json.dumps(c, indent=1), encoding="utf-8")
    return c


def ensure(force=False):
    log = []
    ok = consent()
    steps = [
        lambda: ok["hooks"] and install_hooks(log, force),
        lambda: ensure_vault(log),
        lambda: ok["hooks"] and register_hooks(log),
        lambda: ok["commands"] and install_shims(log),
        lambda: ok["agents_md"] and put_block(CLAUDE / "CLAUDE.md", CLAUDE_BLOCK, log),
        lambda: ok["agents_md"] and put_block(Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "AGENTS.md", CODEX_BLOCK, log,
                          create=(Path(os.environ.get("CODEX_HOME") or HOME / ".codex")).is_dir()),
    ]
    if not ok["hooks"]:
        log.append("hook-тарға рұқсат жоқ: сессиялар көрінеді, бірақ жазбалар/ws/тақта автоматты жаңармайды")
    for s in steps:
        try:
            s()
        except Exception as ex:
            log.append(f"қате: {ex!r}")
    return log or ["бәрі орнатылған"]


if __name__ == "__main__":
    for line in ensure(force="--force" in sys.argv):
        print(line)

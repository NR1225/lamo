"""SessionStart hook: keeps the Lamo notes folder (Жазбалар) in sync and tells Claude about it.

1. Fixes broken "📁 Папка" lines (uses the note's `path:` frontmatter).
2. Re-copies docs listed under "## Құжаттар" when the source file in the project changed.
3. Creates a note for new project folders in ~/code that have no note yet.
4. Prints additionalContext: vault location + the current project's note (if cwd is a project).
"""
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

VAULT = Path(os.environ.get("LAMO_VAULT") or _default_vault())
PROJECTS = VAULT / "Жобалар"
CODE = Path(os.environ.get("LAMO_CODE") or Path.home() / "code")
HOME = VAULT / "Home.md"
PROJECT_MARKERS = ("package.json", "pyproject.toml", "requirements.txt", ".git", "app.json", "main.py")

log = []


def read(p):
    return p.read_text(encoding="utf-8")


def write(p, text):
    p.write_text(text, encoding="utf-8", newline="\n")


def frontmatter_path(text):
    m = re.search(r'^path:\s*"?([^"\n]+)"?\s*$', text, re.M)
    return Path(m.group(1).strip()) if m else None


def load_notes():
    notes = []
    for p in PROJECTS.rglob("*.md"):
        if "Құжаттар" in p.parts:
            continue
        text = read(p)
        proj = frontmatter_path(text)
        if proj:
            notes.append((p, text, proj))
    return notes


def fix_folder_line(note, text, proj):
    line = f"📁 Папка: `{Path(proj)}`"
    fixed = re.sub(r"^📁 Папка: `[^`]*`", lambda _: line, text, flags=re.M)
    if fixed != text:
        write(note, fixed)
        log.append(f"fixed folder line: {note.name}")
    return fixed


def sync_docs(note, text, proj):
    docs_dir = note.parent / "Құжаттар"
    for m in re.finditer(r"^- \[\[([^\]]+)\]\] — `([^`]+)`", text, re.M):
        name, rel = m.groups()
        src, dst = proj / rel, docs_dir / f"{name}.md"
        if not src.is_file():
            continue
        if not dst.exists() or src.read_bytes() != dst.read_bytes():
            docs_dir.mkdir(exist_ok=True)
            shutil.copyfile(src, dst)
            log.append(f"synced doc: {dst.name}")


def create_missing_notes(notes):
    known = [n[2].resolve() for n in notes]
    created = []
    if not CODE.is_dir():
        return
    for d in sorted(CODE.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        r = d.resolve()
        if any(r == k or r in k.parents or k in r.parents for k in known):
            continue
        if not any((d / m).exists() for m in PROJECT_MARKERS):
            continue
        note = PROJECTS / f"{d.name}.md"
        if note.exists():
            continue
        posix = str(d).replace("\\", "/")
        write(note, f"""---
status: active
stack: []
path: "{posix}"
tags: [project]
created: {date.today().isoformat()}
---
# {d.name}

> (сипаттама жоқ — Claude толтырады)

📁 Папка: `{d}`

## Тапсырмалар
- [ ]

## Идеялар

## Ескертпелер

## Сілтемелер
- [[Home]]
""")
        created.append(d.name)
        log.append(f"created note: {note.name}")
    if created and HOME.exists():
        home = read(HOME)
        header = "## 🆕 Жаңа (автоматты қосылған)"
        if header not in home:
            home = home.replace("\n---\n## Қалай қолдану", f"\n{header}\n\n---\n## Қалай қолдану", 1)
        add = "".join(f"- [[{n}]]\n" for n in created)
        home = home.replace(header + "\n", header + "\n" + add, 1)
        write(HOME, home)


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    cwd = Path(payload.get("cwd") or ".").resolve()

    notes = load_notes()
    for note, text, proj in notes:
        text = fix_folder_line(note, text, proj)
        sync_docs(note, text, proj)
    create_missing_notes(notes)
    notes = load_notes()

    current = None
    for note, text, proj in notes:
        pr = proj.resolve()
        if cwd == pr or pr in cwd.parents:
            if current is None or len(str(pr)) > len(str(current[2])):
                current = (note, text, pr)

    ctx = [f"Lamo жазбалары (жобалар каталогы, Lamo /notes): {VAULT}. Басты бет: {HOME}."]
    if current:
        note, text, _ = current
        ctx.append(
            f"Осы сессия «{note.stem}» жобасында. Оның жазбасы: {note}\n"
            "Мағыналы жұмыс біткенде осы жазбаны жаңарт: '## Ескертпелер' бөліміне "
            "'- YYYY-MM-DD: не істелді' қос, '## Тапсырмалар' бөлімін нақтыла "
            "(орындалғанын [x] қыл, жаңасын қос), status/stack өзгерсе frontmatter-ді түзет. "
            "Ұсақ сұрақтарда жаңартпа.\n\n--- жазба мазмұны ---\n" + text
        )
    if log:
        ctx.append("Vault синхрондау: " + "; ".join(log))

    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n\n".join(ctx)}
    }))


if __name__ == "__main__":
    main()

"""Work state: чаттан бөлек жұмыс жағдайы — не істеліп жатыр, қайда тоқтады, не бітті, келесі қадам.

Claude жұмыс барысында `ws` командасымен жазады; деректер Lamo жазбаларына шығарылады:
  <vault>/Жұмыс жағдайы.md           — барлық жобалар бойынша басты тақта
  <жоба жазбасы> '## Қазір' бөлімі   — сол жобаның тапсырмалары
Сақтау: ~/.claude/work-state/state.json

Командалар (ws = python work_state.py):
  ws start "Тапсырма" [-n "келесі қадам" ...] [-p Жоба]   жаңа тапсырма (осы сессияның белсенді тапсырмасы)
  ws step "не істелді"                                    қадам қосу
  ws next "a" "b" ...                                     келесі қадамдар тізімін ауыстыру
  ws block "себеп"                                        тоқтап тұр (пайдаланушыдан/сырттан күтеді)
  ws pause ["ескертпе"]                                   уақытша тоқтатылды
  ws done ["қорытынды"]                                   бітті
  ws log "не істелді" [-p Жоба]                           кішкене бір реттік жұмыс (бірден бітті)
  ws resume <id>                                          бұрынғы тапсырманы осы сессияда жалғастыру
  ws show [--all]                                         тізім
Барлығында --id <id> арқылы нақты тапсырманы көрсетуге болады.
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

VAULT = Path(os.environ.get("LAMO_VAULT") or _default_vault())
DASHBOARD = VAULT / "Жұмыс жағдайы.md"
STORE = Path.home() / ".claude" / "work-state"
STATE = STORE / "state.json"
SECTION = "## Қазір"

STATUS = {
    "doing": ("⏳", "жүріп жатыр"),
    "blocked": ("⛔", "тоқтап тұр"),
    "paused": ("⏸", "кейінге қалды"),
    "done": ("✅", "бітті"),
}

_sm = None


def sm():
    """session_memory модулі (жобаны анықтау үшін)."""
    global _sm
    if _sm is None:
        spec = importlib.util.spec_from_file_location("session_memory", Path(__file__).with_name("session_memory.py"))
        _sm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_sm)
    return _sm


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def short_time(iso):
    try:
        d = datetime.fromisoformat(iso)
    except Exception:
        return iso or ""
    today = datetime.now().astimezone().date()
    if d.date() == today:
        return d.strftime("%H:%M")
    return d.strftime("%d.%m %H:%M")


# ---------- сақтау ----------

def load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"tasks": {}}


def save(state):
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)
    try:
        render(state)
    except Exception as ex:
        with open(STORE / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{now()} render: {ex!r}\n")


# ---------- тапсырманы табу ----------

def project_for(cwd):
    hit = sm().find_project(cwd)
    return (hit[0], str(hit[1])) if hit else (None, None)


def active_task(state, task_id=None):
    tasks = state["tasks"]
    if task_id:
        for tid, t in tasks.items():
            if tid == task_id or tid.startswith(task_id):
                return t
        sys.exit(f"ws: '{task_id}' тапсырмасы табылмады")
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    open_ = [t for t in tasks.values() if t["status"] != "done"]
    mine = [t for t in open_ if sid and sid in t.get("sessions", [])]
    if mine:
        return max(mine, key=lambda t: t["updated"])
    proj, _ = project_for(os.getcwd())
    same = [t for t in open_ if t["status"] == "doing" and proj and t.get("project") == proj]
    if same:
        return max(same, key=lambda t: t["updated"])
    sys.exit("ws: белсенді тапсырма жоқ — алдымен `ws start \"...\"` (немесе --id)")


def touch(t, text=None):
    t["updated"] = now()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if sid and sid not in t.setdefault("sessions", []):
        t["sessions"].append(sid)
    if text:
        t.setdefault("steps", []).append({"time": t["updated"], "text": text.strip()})


# ---------- командалар ----------

def cmd_start(state, a, status="doing", done_text=None):
    proj, note = (a.project, None) if a.project else project_for(os.getcwd())
    tid = uuid.uuid4().hex[:6]
    t = {
        "id": tid, "title": a.text.strip(), "status": status, "project": proj, "cwd": os.getcwd(),
        "created": now(), "updated": now(), "steps": [], "next": list(a.next or []),
        "blocker": None, "summary": None, "sessions": [],
    }
    touch(t)
    if done_text is not None:
        t["summary"] = done_text
    state["tasks"][tid] = t
    save(state)
    print(f"ws: {STATUS[status][0]} [{tid}] {t['title']}" + (f" · {proj}" if proj else ""))


def cmd_step(state, a):
    t = active_task(state, a.id)
    touch(t, a.text)
    if t["status"] in ("blocked", "paused"):
        t["status"], t["blocker"] = "doing", None
    save(state)
    print(f"ws: [{t['id']}] + {a.text.strip()}")


def cmd_next(state, a):
    t = active_task(state, a.id)
    t["next"] = [x.strip() for x in a.items if x.strip()]
    touch(t)
    save(state)
    print(f"ws: [{t['id']}] келесі: " + "; ".join(t["next"]))


def cmd_status(state, a, status):
    t = active_task(state, a.id)
    text = (a.text or "").strip() or None
    t["status"] = status
    if status == "blocked":
        t["blocker"] = text
    if status == "done":
        t["summary"], t["next"], t["blocker"] = text, [], None
    touch(t, f"{STATUS[status][1]}: {text}" if text and status != "done" else None)
    save(state)
    print(f"ws: {STATUS[status][0]} [{t['id']}] {t['title']}")


def cmd_resume(state, a):
    t = active_task(state, a.task)
    t["status"], t["blocker"] = "doing", None
    touch(t, "жалғастырылды")
    save(state)
    print(f"ws: ⏳ [{t['id']}] {t['title']} — жалғасты")


def cmd_show(state, a):
    tasks = sorted(state["tasks"].values(), key=lambda t: t["updated"], reverse=True)
    if not a.all:
        tasks = [t for t in tasks if t["status"] != "done"] + [t for t in tasks if t["status"] == "done"][:5]
    if not tasks:
        print("ws: тапсырма жоқ")
    for t in tasks:
        icon = STATUS[t["status"]][0]
        last = t["steps"][-1]["text"] if t.get("steps") else ""
        print(f"{icon} [{t['id']}] {t['title']} · {t.get('project') or '—'} · {short_time(t['updated'])}")
        if last:
            print(f"     соңғы: {last}")
        if t.get("blocker"):
            print(f"     тоқтады: {t['blocker']}")
        for n in t.get("next") or []:
            print(f"     → {n}")


# ---------- Жазбалар ----------

def task_lines(t, detailed=True):
    icon, label = STATUS[t["status"]]
    proj = f" · [[{t['project']}]]" if t.get("project") else ""
    out = [f"### {icon} {t['title']}{proj}",
           f"`{t['id']}` · {label} · жаңартылды {short_time(t['updated'])}"]
    if t.get("blocker"):
        out.append(f"- **Тоқтаған жері:** {t['blocker']}")
    if t.get("summary"):
        out.append(f"- **Қорытынды:** {t['summary']}")
    steps = t.get("steps") or []
    if steps and detailed:
        out.append("- **Соңғы қадамдар:**")
        for s in steps[-5:]:
            out.append(f"  - {short_time(s['time'])} — {s['text']}")
    if t.get("next"):
        out.append("- **Келесі:**")
        out += [f"  - [ ] {n}" for n in t["next"]]
    out.append("")
    return out


def render(state):
    tasks = sorted(state["tasks"].values(), key=lambda t: t["updated"], reverse=True)
    groups = [("⏳ Қазір істеліп жатыр", "doing"), ("⛔ Тоқтап тұр", "blocked"), ("⏸ Кейінге қалған", "paused")]
    lines = ["---", "tags: [dashboard]", "---", "# 🧭 Жұмыс жағдайы", "",
             f"_Claude автоматты жаңартады (`ws` командасы). Соңғы жаңарту: {short_time(now())}_", ""]
    for title, st in groups:
        group = [t for t in tasks if t["status"] == st]
        lines += [f"## {title} ({len(group)})", ""]
        for t in group:
            lines += task_lines(t)
        if not group:
            lines += ["_жоқ_", ""]
    done = [t for t in tasks if t["status"] == "done"][:15]
    lines += [f"## ✅ Жақында біткен", ""]
    for t in done:
        proj = f" · [[{t['project']}]]" if t.get("project") else ""
        summ = f" — {t['summary']}" if t.get("summary") else ""
        lines.append(f"- {short_time(t['updated'])} **{t['title']}**{proj}{summ}")
    if not done:
        lines.append("_жоқ_")
    lines += ["", "## 🕘 Соңғы сессиялар (автоматты)", ""]
    try:
        idx = json.loads((Path.home() / ".claude" / "session-memory" / "index.json").read_text(encoding="utf-8"))
        for e in sorted(idx.values(), key=lambda e: e.get("end") or "", reverse=True)[:8]:
            mark = "✅" if e.get("finished") else "⚠️"
            proj = f" · [[{e['project']}]]" if e.get("project") else ""
            stem = Path(e["note"]).stem
            lines.append(f"- {mark} [[{stem}|{e.get('title') or 'Атаусыз'}]]{proj}")
    except Exception:
        lines.append("_жоқ_")
    lines += ["", "[[Home]]", ""]
    DASHBOARD.write_text("\n".join(lines), encoding="utf-8", newline="\n")

    # Әр жобаның жазбасындағы '## Қазір' бөлімі
    by_proj = {}
    for t in tasks:
        if t.get("project"):
            by_proj.setdefault(t["project"], []).append(t)
    for name, note in [(n, p) for n, p, _ in sm().project_list()]:
        ts = by_proj.get(name, [])
        open_ = [t for t in ts if t["status"] != "done"]
        done_ = [t for t in ts if t["status"] == "done"][:3]
        body = []
        for t in open_:
            body += task_lines(t, detailed=True)
        for t in done_:
            summ = f" — {t['summary']}" if t.get("summary") else ""
            body.append(f"- ✅ {short_time(t['updated'])} {t['title']}{summ}")
        upsert_section(note, body if ts else None)


def upsert_section(note, body):
    """Жоба жазбасындағы '## Қазір' бөлімін жаңарту (body=None болса — бөлім жоқ болса қоспайды)."""
    text = Path(note).read_text(encoding="utf-8")
    lines = text.split("\n")
    if SECTION not in lines:
        if not body:
            return
        anchor = next((h for h in ("## Тапсырмалар", "## Идеялар", "## Ескертпелер") if h in lines), None)
        at = lines.index(anchor) if anchor else len(lines)
        lines[at:at] = [SECTION, "", ""]
    s = lines.index(SECTION) + 1
    e = s
    while e < len(lines) and not lines[e].startswith("## "):
        e += 1
    lines[s:e] = [""] + (body or ["_белсенді тапсырма жоқ_"]) + [""]
    new = "\n".join(lines)
    new = re.sub(r"\n{3,}", "\n\n", new)
    if new != text:
        Path(note).write_text(new, encoding="utf-8", newline="\n")


# ---------- hook-тар үшін ----------

def context_for(cwd, session_id=None):
    """SessionStart контексі: алдымен қарау керек жұмыс жағдайы."""
    state = load()
    tasks = sorted(state["tasks"].values(), key=lambda t: t["updated"], reverse=True)
    proj, _ = project_for(cwd)
    open_ = [t for t in tasks if t["status"] != "done"]
    here = [t for t in open_ if proj and t.get("project") == proj] or [t for t in open_ if t.get("cwd") == cwd]
    other = [t for t in open_ if t not in here]
    out = ["## Жұмыс жағдайы — ЕҢ АЛДЫМЕН ОСЫНЫ ҚАРА",
           "Пайдаланушы жаңа нәрсе сұрамаса немесе «жалғастыр» десе, осыдан баста. "
           "Бітпеген тапсырманы өзің атап өт (қай жерде тоқтағанын және келесі қадамды).", ""]
    if here:
        out.append(f"Осы жобада ({proj or cwd}):")
        for t in here:
            out += ["  " + l for l in task_lines(t) if l]
    else:
        out.append("Осы жобада бітпеген тапсырма жоқ.")
    if other:
        out += ["", "Басқа жобаларда бітпегендер:"]
        for t in other[:8]:
            last = t["steps"][-1]["text"] if t.get("steps") else ""
            out.append(f"  {STATUS[t['status']][0]} [{t['id']}] {t['title']} · {t.get('project') or '—'}"
                       + (f" — соңғы: {sm().clip(last, 120)}" if last else ""))
    out += ["", PROTOCOL]
    return "\n".join(out)


PROTOCOL = """Жұмыс жағдайы хаттамасы (ws = ws, Bash арқылы):
- Мағыналы тапсырма басталғанда: ws start "қысқа атауы" -n "келесі қадам"
- Әр маңызды кезеңнен кейін: ws step "не істелді"; жоспар өзгерсе: ws next "a" "b"
- Пайдаланушыдан/сырттан күтсең: ws block "не күтеді"; бітсе: ws done "қорытынды"
- Кішкене бір реттік жұмыс: ws log "не істелді"
- Бұрынғы тапсырманы жалғастырсаң: ws resume <id>
Қысқа жаз (қазақша), бір жолдық. Ұсақ сұрақтарға (тек жауап) ws керек емес."""


def turn_needs_update(transcript):
    """Соңғы пайдаланушы сұрауынан бергі қадамда файл өзгертіліп, бірақ ws шақырылмаса — True."""
    vault = str(VAULT).lower().replace("\\", "/")
    edited, ws_called = False, False
    try:
        with open(transcript, encoding="utf-8") as f:
            lines = f.readlines()
    except Exception:
        return False
    for line in reversed(lines):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
            continue
        content = (d.get("message") or {}).get("content")
        if d["type"] == "user":
            if isinstance(content, str) and sm().is_real_prompt(content):
                break
            if isinstance(content, list) and any(x.get("type") == "text" and sm().is_real_prompt(x.get("text", ""))
                                                 for x in content):
                break
            continue
        for x in content or []:
            if x.get("type") != "tool_use":
                continue
            inp = x.get("input") or {}
            if x.get("name") in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
                p = str(inp.get("file_path") or inp.get("notebook_path") or "").lower().replace("\\", "/")
                if vault not in p and "/.claude/projects/" not in p and "/memory/" not in p:
                    edited = True
            if x.get("name") in ("Bash", "PowerShell") and "work_state" in str(inp.get("command", "")):
                ws_called = True
            if x.get("name") in ("Bash", "PowerShell") and re.search(r"(^|[\s;&|])ws(\.cmd)?\s", str(inp.get("command", ""))):
                ws_called = True
    return edited and not ws_called


# ---------- CLI ----------

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="ws", description="Жұмыс жағдайы")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("text"); s.add_argument("-n", "--next", action="append"); s.add_argument("-p", "--project")
    s = sub.add_parser("log"); s.add_argument("text"); s.add_argument("-p", "--project")
    for name in ("step", "block"):
        s = sub.add_parser(name); s.add_argument("text"); s.add_argument("--id")
    for name in ("pause", "done"):
        s = sub.add_parser(name); s.add_argument("text", nargs="?"); s.add_argument("--id")
    s = sub.add_parser("next"); s.add_argument("items", nargs="+"); s.add_argument("--id")
    s = sub.add_parser("resume"); s.add_argument("task")
    s = sub.add_parser("show"); s.add_argument("--all", action="store_true")
    sub.add_parser("render")
    a = p.parse_args()
    state = load()
    if a.cmd == "start":
        cmd_start(state, a)
    elif a.cmd == "log":
        a.next = None
        cmd_start(state, a, status="done", done_text=a.text)
    elif a.cmd == "step":
        cmd_step(state, a)
    elif a.cmd == "next":
        cmd_next(state, a)
    elif a.cmd == "block":
        cmd_status(state, a, "blocked")
    elif a.cmd == "pause":
        cmd_status(state, a, "paused")
    elif a.cmd == "done":
        cmd_status(state, a, "done")
    elif a.cmd == "resume":
        cmd_resume(state, a)
    elif a.cmd == "show":
        cmd_show(state, a)
    elif a.cmd == "render":
        render(state)
        print("ws: жазбалар жаңартылды")


if __name__ == "__main__":
    main()

"""Session memory: Claude Code сессияларын Lamo жазбаларына автоматты сақтайды.

Режимдер (бірінші аргумент):
  save   — Stop / SessionEnd hook: ағымдағы сессияны сақтайды (әр жауаптан кейін).
  start  — SessionStart hook: кенет жабылған сессияларды сақтап, осы папкадағы
           соңғы сессиялардың қысқаша мазмұнын Claude-қа контекст ретінде береді.

Деректер:
  ~/.claude/session-memory/index.json        — барлық сессиялар индексі (болашақ қосымша үшін)
  <vault>/Сессиялар/YYYY-MM-DD HHMM <id>.md  — әр сессияның адам оқитын жазбасы
"""
import importlib.util
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

VAULT = Path(os.environ.get("LAMO_VAULT") or _default_vault())
SESSIONS_DIR = VAULT / "Сессиялар"
PROJECTS = VAULT / "Жобалар"
STORE = Path.home() / ".claude" / "session-memory"
INDEX = STORE / "index.json"

EDIT_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}


# ---------- көмекші ----------

def load_index():
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_index(idx):
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(INDEX)


def local_time(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
    except Exception:
        return None


def clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def is_real_prompt(text):
    t = text.strip()
    return bool(t) and not t.startswith("<") and not t.startswith("[Request interrupted")


_PROJECTS_CACHE = None
PATH_RE = re.compile(r"""(?:[A-Za-z]:[\\/]|~[\\/]|/[a-z]/)[^\s"'`;|&<>*?]+""")


def project_list():
    """[(жоба аты, жазба жолы, жоба папкасы)] — frontmatter path: бойынша."""
    global _PROJECTS_CACHE
    if _PROJECTS_CACHE is None:
        _PROJECTS_CACHE = []
        if PROJECTS.exists():
            for p in PROJECTS.rglob("*.md"):
                if "Құжаттар" in p.parts:
                    continue
                try:
                    m = re.search(r'^path:\s*"?([^"\n]+)"?\s*$', p.read_text(encoding="utf-8"), re.M)
                except Exception:
                    continue
                if m:
                    _PROJECTS_CACHE.append((p.stem, p, str(Path(m.group(1).strip()).resolve()).lower()))
    return _PROJECTS_CACHE


def norm_path(s):
    s = s.strip().rstrip(".,:)")
    if s.startswith("~"):
        s = str(Path.home()) + s[1:]
    m = re.match(r"^/([a-z])/(.*)", s)  # git-bash: /c/Users -> C:/Users
    if m:
        s = f"{m.group(1).upper()}:/{m.group(2)}"
    try:
        return str(Path(s).resolve()).lower()
    except Exception:
        return s.lower()


def find_project(path):
    """Жолға сәйкес ең терең жоба: (аты, жазба жолы) немесе None."""
    if not path:
        return None
    p = norm_path(path)
    best = None
    for name, note, root in project_list():
        if p == root or p.startswith(root + "\\") or p.startswith(root + "/"):
            if best is None or len(root) > len(best[2]):
                best = (name, note, root)
    return (best[0], best[1]) if best else None


def detect_project(info):
    """Алдымен бастапқы cwd, болмаса сессияда ең көп қолданылған жоба папкасы."""
    hit = find_project(info.get("cwd"))
    if hit:
        return hit
    counts = {}
    for path in info.get("touched", []):
        hit = find_project(path)
        if hit:
            counts[hit] = counts.get(hit, 0) + 1
    return max(counts, key=counts.get) if counts else None


# ---------- транскриптті талдау ----------

def parse_transcript(path):
    info = {
        "session_id": None, "cwd": None, "title": None,
        "start": None, "end": None,
        "prompts": [], "files": [], "last_reply": "",
        "finished": True, "turns": 0,
    }
    files = []
    touched = []
    last_kind = None  # 'user' | 'text' | 'tool'
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            if t == "ai-title":
                info["title"] = d.get("aiTitle") or info["title"]
                continue
            if t not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                continue
            info["session_id"] = info["session_id"] or d.get("sessionId")
            info["cwd"] = info["cwd"] or d.get("cwd")
            if d.get("cwd"):
                touched.append(d["cwd"])
            ts = d.get("timestamp")
            if ts:
                info["start"] = info["start"] or ts
                info["end"] = ts
            content = (d.get("message") or {}).get("content")
            if t == "user":
                if isinstance(content, str) and is_real_prompt(content):
                    info["prompts"].append({"time": ts, "text": content.strip()})
                    info["turns"] += 1
                    last_kind = "user"
                elif isinstance(content, list):
                    for x in content:
                        if x.get("type") == "text" and is_real_prompt(x.get("text", "")):
                            info["prompts"].append({"time": ts, "text": x["text"].strip()})
                            info["turns"] += 1
                            last_kind = "user"
                continue
            if isinstance(content, list):
                for x in content:
                    if x.get("type") == "text" and x.get("text", "").strip():
                        info["last_reply"] = x["text"].strip()
                        last_kind = "text"
                    elif x.get("type") == "tool_use":
                        last_kind = "tool"
                        for v in (x.get("input") or {}).values():
                            if isinstance(v, str):
                                touched.extend(PATH_RE.findall(v)[:20])
                        if x.get("name") in EDIT_TOOLS:
                            fp = (x.get("input") or {}).get("file_path") or (x.get("input") or {}).get("notebook_path")
                            if fp and fp not in files:
                                files.append(fp)
    info["files"] = files
    info["touched"] = touched + files
    # Соңғы әрекет мәтіндік жауап болмаса — жұмыс ортада үзілген.
    info["finished"] = last_kind == "text"
    return info


# ---------- сақтау ----------

def render_note(e):
    start = local_time(e["start"]) if e.get("start") else None
    end = local_time(e["end"]) if e.get("end") else None
    status = "✅ аяқталған" if e["finished"] else "⚠️ ортада үзілген"
    proj = f'"[[{e["project"]}]]"' if e.get("project") else '""'
    lines = [
        "---",
        f'session_id: {e["session_id"]}',
        f'title: "{(e.get("title") or "").replace(chr(34), "")}"',
        f"project: {proj}",
        f'cwd: "{(e.get("cwd") or "").replace(chr(92), "/")}"',
        f'start: {start.strftime("%Y-%m-%d %H:%M") if start else ""}',
        f'end: {end.strftime("%Y-%m-%d %H:%M") if end else ""}',
        f'finished: {"true" if e["finished"] else "false"}',
        "tags: [session]",
        "---",
        f'# {e.get("title") or "Атаусыз сессия"}',
        "",
        f"**Күйі:** {status}  ",
        f'**Папка:** `{e.get("cwd")}`  ',
    ]
    if e.get("project"):
        lines.append(f'**Жоба:** [[{e["project"]}]]  ')
    lines.append(f'**Қайта ашу:** `claude --resume {e["session_id"]}`')
    lines += ["", "## Сұраулар"]
    for p in e["prompts"]:
        lt = local_time(p["time"]) if p.get("time") else None
        stamp = lt.strftime("%H:%M") if lt else "--:--"
        lines.append(f"- **{stamp}** " + clip(p["text"], 800).replace("\n", " "))
    if e["files"]:
        lines += ["", "## Өзгерген файлдар"] + [f"- `{f}`" for f in e["files"]]
    lines += ["", "## Claude-тың соңғы жауабы", "", clip(e["last_reply"], 3000) or "_(жоқ)_", ""]
    return "\n".join(lines)


def save_session(transcript_path, idx):
    tp = Path(transcript_path)
    if not tp.is_file():
        return None
    info = parse_transcript(tp)
    sid = info["session_id"] or tp.stem
    if not info["prompts"]:
        return None  # бос сессия — сақтамаймыз
    old = idx.get(sid, {})
    start = local_time(info["start"]) or datetime.now()
    note = old.get("note") or str(SESSIONS_DIR / f'{start.strftime("%Y-%m-%d %H%M")} {sid[:8]}.md')
    proj = detect_project(info)
    info.pop("touched", None)
    entry = {
        **info,
        "session_id": sid,
        "transcript": str(tp),
        "project": proj[0] if proj else None,
        "note": note,
        "mtime": tp.stat().st_mtime,
    }
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    Path(note).write_text(render_note(entry), encoding="utf-8", newline="\n")
    if proj:
        try:
            link_in_project_note(proj[1], entry)
        except Exception:
            pass
    idx[sid] = entry
    return entry


SECTION = "## Сессиялар"
MAX_LINKS = 30


def link_in_project_note(project_note, e):
    """Жоба жазбасының '## Сессиялар' бөліміне осы сессияның жолын қосады/жаңартады (жаңасы жоғарыда)."""
    stem = Path(e["note"]).stem
    start = local_time(e["start"]) if e.get("start") else None
    when = start.strftime("%Y-%m-%d %H:%M") if start else ""
    mark = "✅" if e["finished"] else "⚠️"
    title = (e.get("title") or "Атаусыз").replace("|", "/").replace("]", ")")
    line = f"- {mark} [[{stem}|{when} — {title}]]"

    text = Path(project_note).read_text(encoding="utf-8")
    lines = text.split("\n")
    if SECTION not in lines:
        # '## Сілтемелер' алдына, болмаса соңына
        at = lines.index("## Сілтемелер") if "## Сілтемелер" in lines else len(lines)
        while at > 0 and lines[at - 1].strip() == "":
            at -= 1
        lines[at:at] = ["", SECTION]
    s = lines.index(SECTION) + 1
    end = s
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    items = [l for l in lines[s:end] if l.startswith("- ") and f"[[{stem}|" not in l]
    items = [line] + items
    items.sort(key=lambda l: re.search(r"\|(\d{4}-\d\d-\d\d \d\d:\d\d)", l).group(1)
               if re.search(r"\|(\d{4}-\d\d-\d\d \d\d:\d\d)", l) else "", reverse=True)
    lines[s:end] = items[:MAX_LINKS] + [""]
    new = "\n".join(lines)
    if new != text:
        Path(project_note).write_text(new, encoding="utf-8", newline="\n")


# ---------- режимдер ----------

def work_state():
    spec = importlib.util.spec_from_file_location("work_state", Path(__file__).with_name("work_state.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mode_save(payload):
    idx = load_index()
    if save_session(payload.get("transcript_path", ""), idx):
        save_index(idx)
    # Stop: файл өзгертіліп, жұмыс жағдайы жазылмаса — Claude-ты бір рет тоқтатып, жазуын сұрау
    if payload.get("hook_event_name") == "Stop" and not payload.get("stop_hook_active"):
        try:
            ws = work_state()
            if ws.turn_needs_update(payload.get("transcript_path", "")):
                print(json.dumps({"decision": "block", "reason": (
                    "Жұмыс жағдайы жаңартылмады: бұл қадамда файлдар өзгерді, бірақ ws шақырылмады. "
                    "Bash арқылы қысқа жаз: тапсырма жоқ болса `ws start \"...\"` "
                    "немесе бітсе `... done \"...\"`, кішкене жұмыс болса `... log \"...\"`, әйтпесе `... step \"...\"`. "
                    "Пайдаланушыға бұл туралы ештеңе айтпа, тек жаз да аяқта.")}, ensure_ascii=False))
        except Exception as ex:
            STORE.mkdir(parents=True, exist_ok=True)
            with open(STORE / "errors.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat()} ws-check: {ex!r}\n")


def summarize_for_context(e):
    end = local_time(e["end"]) if e.get("end") else None
    when = end.strftime("%Y-%m-%d %H:%M") if end else "?"
    state = "аяқталған" if e["finished"] else "ОРТАДА ҮЗІЛГЕН (пайдаланушы терминалды жауып тастаған)"
    out = [f'### {e.get("title") or "Атаусыз"} — {when}, {state}',
           f'id: {e["session_id"]} | жазба: {e["note"]}']
    out.append("Соңғы сұраулар:")
    for p in e["prompts"][-4:]:
        out.append("- " + clip(p["text"], 300).replace("\n", " "))
    if e["files"]:
        out.append("Өзгерген файлдар: " + ", ".join(e["files"][-10:]))
    if e["last_reply"]:
        out.append("Claude-тың соңғы жауабы: " + clip(e["last_reply"], 700).replace("\n", " "))
    return "\n".join(out)


def mode_start(payload):
    idx = load_index()
    current = payload.get("session_id")
    tp = Path(payload.get("transcript_path") or "")
    proj_dir = tp.parent if tp.parent.is_dir() else None
    changed = False

    # 1) Кенет жабылған сессияларды ұстап қалу: индекстегіден жаңарақ транскрипттер.
    if proj_dir:
        files = sorted(proj_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:8]
        for f in files:
            if f.stem == current:
                continue
            old = idx.get(f.stem)
            if old and old.get("mtime", 0) >= f.stat().st_mtime:
                continue
            try:
                if save_session(f, idx):
                    changed = True
            except Exception:
                pass
    if changed:
        save_index(idx)

    # 2) Осы папкадағы соңғы сессиялар туралы контекст.
    cwd = str(Path(payload.get("cwd") or ".").resolve()).lower()
    recent = [e for sid, e in idx.items()
              if sid != current and str(Path(e.get("cwd") or "").resolve()).lower() == cwd]
    recent.sort(key=lambda e: e.get("end") or "", reverse=True)
    ctx = []
    try:
        ctx += [work_state().context_for(payload.get("cwd") or ".", current), ""]
    except Exception as ex:
        with open(STORE / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat()} ws-context: {ex!r}\n")
    if not recent and not ctx:
        return
    if recent:
        ctx += ["Осы папкадағы алдыңғы сессиялар (session memory hook). Пайдаланушы жұмысты "
           "жалғастырғысы келсе немесе «не істеп едік» деп сұраса, осыған сүйен; толығырақ "
           "керек болса жазбаны оқы. Ортада үзілгенін өзің атап өт.", ""]
    for e in recent[:2]:
        ctx += [summarize_for_context(e), ""]
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": "\n".join(ctx)}}))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "save"
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    try:
        (mode_start if mode == "start" else mode_save)(payload)
    except Exception as ex:  # hook ешқашан сессияны бұзбауы керек
        STORE.mkdir(parents=True, exist_ok=True)
        with open(STORE / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat()} {mode}: {ex!r}\n")


if __name__ == "__main__":
    main()

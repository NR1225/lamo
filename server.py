"""Lamo — AI сессияларын (Claude Code, Codex, Cursor) көру, іздеу және жалғастыру қосымшасы.

Тек осы компьютерде (127.0.0.1) жұмыс істейді. Тәуелділік жоқ, тек Python stdlib.
Деректер: ~/.claude/projects/*/*.jsonl (транскрипттер) + ~/.claude/session-memory/index.json.
Транскрипттерді оқу үшін ~/.claude/hooks/session_memory.py ішіндегі parse_transcript қолданылады.

Іске қосу:  python server.py            (браузер өзі ашылады)
            python server.py --no-browser
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

PORT = int(os.environ.get("LAMO_PORT") or 7777)
# Lite нұсқасы: Диск мен Файлдар бөлімі жоқ, фондағы диск индексі / Downloads реттеу / файл индексі қосылмайды.
# Екі нұсқа: «Lamo» (жеңіл, Lamo.exe) және «Lamo Pro» (толық, LamoPro.exe).
# Жиналғанда exe атымен анықталады; көзден (python server.py) — әдепкі Pro, LAMO_LITE=1 / --lite → жеңіл.
_FROZEN_LITE = getattr(sys, "frozen", False) and not Path(sys.executable).stem.lower().startswith("lamopro")
LITE = (os.environ.get("LAMO_LITE") == "1" or "--lite" in sys.argv or _FROZEN_LITE) \
    and os.environ.get("LAMO_LITE") != "0" and "--pro" not in sys.argv
APP_NAME = "Lamo" if LITE else "Lamo Pro"
LITE_OFF = ("/disk", "/files", "/api/disk/", "/api/files/")
HOME = Path.home()
CLAUDE = HOME / ".claude"
PROJECTS_DIR = CLAUDE / "projects"
STORE = CLAUDE / "session-memory"
INDEX = STORE / "index.json"
CACHE = STORE / "app-cache.json"
STATIC = Path(__file__).resolve().parent / "static"
I18N = Path(__file__).resolve().parent / "i18n"
LANGS = ["kk", "ru", "en"]


def get_lang():
    """Интерфейс тілі: STORE/lang.json → LAMO_LANG env → kk."""
    try:
        lang = json.loads((STORE / "lang.json").read_text(encoding="utf-8")).get("lang")
    except Exception:
        lang = os.environ.get("LAMO_LANG")
    return lang if lang in LANGS else "kk"
SESSION_ID_RE = re.compile(r"^[0-9a-f-]{8,64}$")

# session_memory.py-ды жүктеу (hook-пен бір парсер)
_spec = importlib.util.spec_from_file_location("session_memory", CLAUDE / "hooks" / "session_memory.py")
sm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sm)
_spec2 = importlib.util.spec_from_file_location("work_state", CLAUDE / "hooks" / "work_state.py")
ws = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(ws)
_spec3 = importlib.util.spec_from_file_location("lamo_board", CLAUDE / "hooks" / "lamo_board.py")
board = importlib.util.module_from_spec(_spec3)
_spec3.loader.exec_module(board)
_spec4 = importlib.util.spec_from_file_location("agents", Path(__file__).resolve().parent / "agents.py")
agents = importlib.util.module_from_spec(_spec4)
_spec4.loader.exec_module(agents)


# ---------- деректер ----------

class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = {}   # id -> entry
        self.loaded_at = 0

    def _load_json(self, path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def refresh(self, others=True):
        """Жаңа немесе өзгерген транскрипттерді ғана қайта оқиды (mtime бойынша кэш).
        others=False — Codex/Cursor қайта оқылмайды (тек Claude өзгергенде, real-time үшін).
        Қайтарады: өзгерген/жаңа/жойылған сессиялардың id тізімі."""
        with self.lock:
            cache = self.sessions or self._load_json(CACHE)
            index = self._load_json(INDEX)
            seen = {}
            for f in PROJECTS_DIR.glob("*/*.jsonl"):
                sid = f.stem
                try:
                    mtime = f.stat().st_mtime
                except OSError:
                    continue
                old = cache.get(sid)
                if old and old.get("mtime") == mtime:
                    seen[sid] = old
                    continue
                try:
                    info = sm.parse_transcript(f)
                except Exception:
                    continue
                if not info["prompts"]:
                    continue
                proj = sm.detect_project(info)
                info.pop("touched", None)
                info.update(session_id=sid, ai="claude", transcript=str(f), mtime=mtime,
                            project=proj[0] if proj else None)
                seen[sid] = info
            # Codex, Cursor сессиялары (agents.py) — өзгермегені кэштен
            if others or not self.sessions:
                other = agents.other_sessions(cache)
            else:
                other = {k: v for k, v in self.sessions.items() if (v.get("ai") or "claude") != "claude"}
            for oid, info in other.items():
                if oid in seen:
                    continue
                if "project" not in info:
                    proj = sm.detect_project({**info, "touched": [info.get("cwd") or ""] + list(info.get("files") or [])})
                    info["project"] = proj[0] if proj else None
                seen[oid] = info
            # Obsidian жазбасы бар болса (hook сақтаған), сілтемесін қосамыз
            for sid, e in seen.items():
                note = (index.get(sid) or {}).get("note")
                e["note"] = note if note and Path(note).exists() else None
            prev = self.sessions
            changed = [k for k, e in seen.items() if (prev.get(k) or {}).get("mtime") != e.get("mtime")]
            changed += [k for k in prev if k not in seen]
            self.sessions = seen
            self.loaded_at = time.time()
            if changed or not CACHE.exists():
                self._dirty = True
            if getattr(self, "_dirty", False) and time.time() - getattr(self, "_saved", 0) > 15:
                self.save_cache()
            return changed

    def save_cache(self):
        STORE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.sessions, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE)
        self._dirty, self._saved = False, time.time()

    def summaries(self):
        out = []
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        recent = (_dt.now(_tz.utc) - _td(days=2)).isoformat()
        for e in self.sessions.values():
            first = re.sub(r"<[^>]+>", " ", e["prompts"][0]["text"]).strip() if e["prompts"] else ""
            out.append({
                "id": e["session_id"],
                "ai": e.get("ai") or "claude",
                "title": e.get("title") or sm.clip(first, 70),
                "project": e.get("project"),
                "cwd": e.get("cwd"),
                "start": e.get("start"),
                "end": e.get("end"),
                "finished": e.get("finished"),
                "turns": e.get("turns", 0),
                "files": len(e.get("files") or []),
                "preview": sm.clip(first, 160),
                # чат контекс көлемі (соңғы 2 тәулік, үзілген/ашық сессиялар үшін) — үлкен болса «жаңа сессияға көш»
                "ctx": board.context_size(e.get("transcript")) if (e.get("ai") or "claude") == "claude" and (e.get("end") or "") >= recent and not e.get("finished") else None,
                "search": " ".join([e.get("ai") or "claude", e.get("title") or "", e.get("project") or "", e.get("cwd") or ""]
                                   + [p["text"] for p in e["prompts"]]).lower()[:20000],
            })
        out.sort(key=lambda s: s["end"] or "", reverse=True)
        return out

    def get(self, sid):
        return self.sessions.get(sid)


store = Store()


# ---------- real-time: файлдарды бақылап, беттерге бірден хабар беру (SSE /api/events) ----------

class Live:
    """Әр секунд сайын арзан «қолтаңбаларды» (mtime/өлшем) тексереді. Өзгерсе — сол бөлікті қайта оқып,
    /api/events арқылы ашық беттерге хабарлайды: {"ver", "kinds": [sessions|tasks|board], "ids": [...]}."""

    def __init__(self):
        self.cond = threading.Condition()
        self.ver = 0
        self.log = []          # [(ver, kinds, ids)] — соңғы 50
        self.sig = {}
        self.started = False

    @staticmethod
    def _files_sig(paths):
        n, mx = 0, 0.0
        for f in paths:
            try:
                st = f.stat()
            except OSError:
                continue
            n += 1
            mx = max(mx, st.st_mtime)
        return (n, mx)

    def _sigs(self):
        sig = {"claude": self._files_sig(PROJECTS_DIR.glob("*/*.jsonl"))}
        croot = agents.codex_home() / "sessions"
        sig["codex"] = self._files_sig(croot.rglob("rollout-*.jsonl")) if croot.is_dir() else None
        db = agents.cursor_db()
        sig["cursor"] = tuple(self._files_sig([Path(str(db) + x)]) for x in ("", "-wal"))
        sig["tasks"] = self._files_sig([ws.STATE])
        sig["board"] = self._files_sig([board.BOARD])
        return sig

    def publish(self, kinds, ids=()):
        with self.cond:
            self.ver += 1
            self.log = (self.log + [(self.ver, set(kinds), list(ids))])[-50:]
            self.cond.notify_all()

    def since(self, ver, timeout):
        """ver-ден кейінгі өзгерістер (бірікен) немесе timeout өтсе None."""
        with self.cond:
            if self.ver == ver:
                self.cond.wait(timeout)
            if self.ver == ver:
                return None
            kinds, ids = set(), []
            for v, k, i in self.log:
                if v > ver:
                    kinds |= k
                    ids += i
            if self.log and self.log[0][0] > ver + 1:   # тым көп өткізіп алған — бәрін жаңартсын
                kinds |= {"sessions", "tasks", "board"}
            return {"ver": self.ver, "kinds": sorted(kinds), "ids": ids[-200:]}

    def loop(self):
        self.sig = self._sigs()
        last_other = 0.0
        while True:
            time.sleep(1)
            try:
                new = self._sigs()
                diff = {k for k in new if new[k] != self.sig.get(k)}
                kinds, ids = set(), []
                if "codex" in diff or "cursor" in diff:
                    if time.time() - last_other < 3:   # Cursor базасы жиі жазылады — 3 с сайын ғана
                        diff -= {"codex", "cursor"}
                        new["codex"], new["cursor"] = self.sig.get("codex"), self.sig.get("cursor")
                    else:
                        last_other = time.time()
                if diff & {"claude", "codex", "cursor"}:
                    ids = store.refresh(others=bool(diff & {"codex", "cursor"}))
                    if ids:
                        kinds.add("sessions")
                if "tasks" in diff:
                    kinds.add("tasks")
                if "board" in diff:
                    kinds.add("board")
                self.sig = new
                if kinds:
                    self.publish(kinds, ids)
                elif getattr(store, "_dirty", False) and time.time() - getattr(store, "_saved", 0) > 15:
                    with store.lock:
                        store.save_cache()
            except Exception as ex:
                print("live:", ex, file=sys.stderr)

    def start(self):
        if not self.started:
            self.started = True
            threading.Thread(target=self.loop, daemon=True, name="lamo-live").start()


live = Live()


# ---------- әрекеттер ----------

def _tool_summary(name, inp):
    """Құрал шақыруының бір жолдық сипаттамасы."""
    inp = inp or {}
    for key in ("command", "file_path", "notebook_path", "pattern", "url", "query", "path", "description", "prompt"):
        v = inp.get(key)
        if isinstance(v, str) and v.strip():
            return sm.clip(v.replace("\n", " ⏎ "), 300)
    return sm.clip(json.dumps(inp, ensure_ascii=False), 300)


def _result_text(content):
    if isinstance(content, str):
        return content
    parts = []
    for x in content or []:
        if x.get("type") == "text":
            parts.append(x.get("text", ""))
        elif x.get("type") == "image":
            parts.append("[сурет]")
    return "\n".join(parts)


def conversation(transcript, limit=4000):
    """Транскрипттен толық әңгіме: сұраулар, жауаптар, құралдар және нәтижелері.
    Соңғы `limit` жазба ғана қайтарылады (өте ұзын сессиялар үшін)."""
    items = []
    with open(transcript, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            if t not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                continue
            ts = d.get("timestamp")
            content = (d.get("message") or {}).get("content")
            if t == "user":
                if isinstance(content, str):
                    if sm.is_real_prompt(content):
                        items.append({"k": "user", "time": ts, "text": content.strip()})
                    continue
                for x in content or []:
                    if x.get("type") == "text" and sm.is_real_prompt(x.get("text", "")):
                        items.append({"k": "user", "time": ts, "text": x["text"].strip()})
                    elif x.get("type") == "tool_result":
                        txt = _result_text(x.get("content"))
                        items.append({"k": "result", "time": ts, "error": bool(x.get("is_error")),
                                      "text": txt if len(txt) <= 4000 else txt[:4000] + "\n… (қысқартылды)"})
                continue
            for x in content or []:
                if x.get("type") == "text" and x.get("text", "").strip():
                    items.append({"k": "assistant", "time": ts, "text": x["text"].strip()})
                elif x.get("type") == "tool_use":
                    items.append({"k": "tool", "time": ts, "name": x.get("name"),
                                  "text": _tool_summary(x.get("name"), x.get("input"))})
    total = len(items)
    return {"items": items[-limit:], "total": total, "truncated": total > limit}


HANDOFF = CLAUDE / "lamo_handoff.json"


def brief(e):
    """Сессияның Lamo-дағы қысқа қорытындысы — жаңа сессия ескі чатты оқымай, осыдан жалғастырады."""
    clip = lambda t, n: (t or "").strip()[:n] + ("…" if len((t or "").strip()) > n else "")
    isc = lambda t: bool(re.match(r"^This session is being continued|^<(system|command|local)-", t or ""))
    ps = [p["text"] for p in e.get("prompts", []) if not isc(p.get("text"))]
    sid = e["session_id"]
    task = next((t for t in ws.load()["tasks"].values() if sid in (t.get("known_sessions") or [])), None)
    L = [f"## Lamo қорытындысы: «{e.get('title') or 'сессия'}»",
         f"Бұл — бұрынғы сессияның ({sid[:8]}, {e.get('project') or ''}) жалғасы. Ескі чат тарихын (transcript) ОҚЫМА — "
         "керектің бәрі осында. Жетпесе ғана нақты сұрақпен: "
         f"`curl -s http://127.0.0.1:7777/api/session/{sid}` (prompts/last_reply/files)."]
    if ps:
        L += ["", "**Мақсаты (бірінші сұрау):** " + clip(ps[0], 500)]
        if len(ps) > 1:
            L += ["**Соңғы сұраулар:**"] + [f"- {clip(x, 300)}" for x in ps[-4:] if x != ps[0]]
    if task:
        L += ["", f"**Жұмыс жағдайы:** [{task.get('id')}] {task.get('title')} — {task.get('status')}"
              f" (жалғастыру: `ws resume {task.get('id')}`)"]
        steps = task.get("steps") or []
        if steps:
            L += ["Соңғы қадамдар:"] + [f"- {clip(x.get('text'), 200)}" for x in steps[-5:]]
        if task.get("next"):
            L += ["Келесі: " + "; ".join(task["next"])]
        if task.get("blocker"):
            L += ["Тоқтап тұр: " + task["blocker"]]
    if e.get("files"):
        L += ["", "**Өзгерген файлдар:** " + ", ".join(f"`{f}`" for f in e["files"][:15])]
    if e.get("last_reply"):
        L += ["", f"**{agents.AIS.get(e.get('ai') or 'claude', 'AI')}-дың соңғы жауабы (қысқартылған):**", clip(e["last_reply"], 1800)]
    return "\n".join(L)


def resume(e, full=False):
    """Жалғастыру. Әдепкі — жаңа сессия + Lamo қорытындысы (ескі чат қайта жүктелмейді, токен үнемделеді).
    full=True — бұрынғыдай claude --resume (бүкіл чат тарихымен)."""
    cwd = e.get("cwd") or str(HOME)
    if not Path(cwd).is_dir():
        cwd = str(HOME)
    title = (e.get("title") or "Claude")[:40]
    other = agents.resume_cmd(e, full)
    if other:
        cmd = other
    elif full:
        cmd = ["claude", "--resume", e["session_id"]]
    else:
        # SessionStart хугы (lamo_board.py start) осы файлды 3 минут ішінде, сол папкада ашылған сессияға береді
        HANDOFF.write_text(json.dumps({"time": time.time(), "cwd": cwd, "from": e["session_id"], "text": brief(e)},
                                      ensure_ascii=False), encoding="utf-8")
        cmd = ["claude", "Lamo қорытындысы бойынша жалғастыр: қайда тоқтағанын бір жолмен айт та, келесі қадамды істе."]
    if e.get("ai") == "cursor":   # Cursor — терминал емес, редакторды сол папкада ашамыз
        subprocess.Popen(["cmd", "/c", *cmd], cwd=cwd, creationflags=subprocess.CREATE_NO_WINDOW)
        return
    import shutil
    if shutil.which("wt.exe"):   # Windows Terminal-дың жаңа қойындысы, сол папкада
        subprocess.Popen(["wt.exe", "-w", "0", "nt", "-d", cwd, "--title", title, "cmd", "/k", *cmd],
                         creationflags=subprocess.CREATE_NO_WINDOW)
    else:                        # Windows Terminal жоқ компьютерде — қарапайым консоль
        subprocess.Popen(["cmd", "/c", "start", title, "cmd", "/k", *cmd], cwd=cwd,
                         creationflags=subprocess.CREATE_NO_WINDOW)


def open_note(e):
    note = e.get("note")
    if note and Path(note).exists():
        try:  # Lamo-ның өз «Жазбалар» бетінде ашылады (Obsidian керек емес)
            return "/notes#" + quote(load_notes().rel(Path(note)))
        except Exception:
            return None
    return None


def open_folder(e):
    cwd = e.get("cwd")
    if cwd and Path(cwd).is_dir():
        os.startfile(cwd)
        return True
    return False


# ---------- Жобалар + жалпы іздеу (Ctrl+K) ----------

_projc = {"data": None, "at": 0.0}


def _under(path, root):
    if not path:
        return False
    a, b = os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(root))
    return a == b or a.startswith(b + os.sep)


def projects_list(max_age=60):
    """code/ жобалары: сипаттама (Obsidian), стек, соңғы сессия, бітпеген ws тапсырмалары."""
    if _projc["data"] is not None and time.time() - _projc["at"] < max_age:
        base = _projc["data"]
    else:
        org = load_org()
        notes = org._notes()
        base = []
        for p in org._projects(notes):
            n = notes.get(os.path.normcase(os.path.normpath(str(p)))) or ("", "", "")
            try:
                mt = max([p.stat().st_mtime] + [e.stat().st_mtime for e in os.scandir(p) if not e.name.startswith(".")][:200])
            except OSError:
                mt = 0
            note_rel = None
            if n[0]:
                hit = next((x for x in (org.VAULT / "Жобалар").rglob(n[0] + ".md")), None)
                if hit:
                    note_rel = hit.relative_to(org.VAULT).as_posix()
            base.append({"name": p.name, "path": str(p), "group": org._group_key(p), "title": n[0] or p.name,
                         "desc": "" if n[1].startswith("(") else n[1], "status": n[2], "note": note_rel, "stack": org._stack(p), "mtime": mt})
        _projc.update(data=base, at=time.time())
    sess = store.summaries()
    tasks = [t for t in ws.load()["tasks"].values() if t.get("status") in ("doing", "blocked", "paused")]
    by_id = {x["id"]: x for x in sess}
    out = []
    for pr in base:
        names = {pr["title"].lower(), pr["name"].lower()}
        # сессия cwd-ы жоба ішінде, немесе Lamo оны осы жобаға жатқызған (cwd = ~ болса да)
        own = lambda x: bool(x) and (_under(x.get("cwd"), pr["path"]) or (x.get("project") or "").lower() in names)
        mine = [x for x in sess if own(x)]
        last = max(mine, key=lambda x: x.get("end") or "", default=None)
        tk = [{"id": t["id"], "title": t["title"], "status": t["status"], "next": (t.get("next") or [None])[0]}
              for t in tasks if _under(t.get("cwd"), pr["path"]) or (t.get("project") and t["project"] == pr["title"])
              or any(_under((by_id.get(x) or {}).get("cwd"), pr["path"]) for x in t.get("sessions", []))]
        out.append({**pr, "sessions": len(mine), "tasks": tk,
                    "last": {k: last.get(k) for k in ("id", "title", "end", "ai")} if last else None,
                    "active": max(pr["mtime"], time.mktime(time.strptime(last["end"][:19], "%Y-%m-%dT%H:%M:%S")) if last and last.get("end") else 0)})
    out.sort(key=lambda x: -x["active"])
    return {"projects": out}


def project_open(path, how):
    """Жоба папкасын ашу: folder | code | claude. Тек code/ ішіндегі белгілі жобаға."""
    if not any(os.path.normcase(path) == os.path.normcase(x["path"]) for x in (_projc["data"] or projects_list()["projects"])):
        return {"ok": False, "error": "жоба табылмады"}
    import shutil
    if how == "folder":
        os.startfile(path)
    elif how == "code":
        c = shutil.which("code") or shutil.which("code.cmd")
        if not c:
            return {"ok": False, "error": "VS Code (code) табылмады"}
        subprocess.Popen([c, path], creationflags=subprocess.CREATE_NO_WINDOW)
    elif how == "claude":
        title = Path(path).name[:40]
        if shutil.which("wt.exe"):
            subprocess.Popen(["wt.exe", "-w", "0", "nt", "-d", path, "--title", title, "cmd", "/k", "claude"],
                             creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            subprocess.Popen(["cmd", "/c", "start", title, "cmd", "/k", "claude"], cwd=path,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        return {"ok": False, "error": "how?"}
    return {"ok": True}


def search_all(q):
    """Ctrl+K: сессиялар, жобалар, жазбалар, файлдар — бір сұраумен."""
    words = [w for w in q.lower().split() if w]
    if not words:
        return {"sessions": [], "projects": [], "notes": [], "files": []}
    hit = lambda text: all(w in text for w in words)
    sess = [x for x in store.summaries() if hit(x.get("search") or (x.get("title") or "").lower())]
    sess = sorted(sess, key=lambda x: (sum(w in (x.get("title") or "").lower() for w in words), x.get("end") or ""), reverse=True)[:8]
    prj = [p for p in projects_list()["projects"] if hit(f"{p['name']} {p['title']} {p['desc']} {' '.join(p['stack'])}".lower())][:6]
    try:
        nts = load_notes().search(" ".join(words), limit=6)["results"]
    except Exception:
        nts = []
    try:
        fls = [] if LITE else load_org().find(q, n=8)
    except Exception:
        fls = []
    return {"sessions": [{k: x.get(k) for k in ("id", "title", "project", "end", "ai", "preview")} for x in sess],
            "projects": [{k: p[k] for k in ("name", "path", "title", "desc", "note")} for p in prj],
            "notes": nts, "files": fls}


# ---------- HTTP ----------

_monitor = None
_monitor_lock = threading.Lock()


def load_monitor():
    """monitor.py-ды бірінші рет «Жүйе» ашылғанда ғана жүктейді (psutil керек)."""
    global _monitor
    with _monitor_lock:
        return _load_monitor()


def _load_monitor():
    global _monitor
    if _monitor is None:
        try:
            spec = importlib.util.spec_from_file_location("monitor", Path(__file__).resolve().parent / "monitor.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _monitor = mod
        except ImportError:
            return None
    return _monitor


_tokens = None


def load_tokens():
    """tokens.py — «Токендер» бөлімі (тек stdlib)."""
    global _tokens
    with _monitor_lock:
        if _tokens is None:
            spec = importlib.util.spec_from_file_location("tokens", Path(__file__).resolve().parent / "tokens.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _tokens = mod
    return _tokens


_disk = None


def load_disk():
    """disk.py — «Диск» бөлімі (тек stdlib, Windows)."""
    global _disk
    with _monitor_lock:
        if _disk is None:
            spec = importlib.util.spec_from_file_location("disk", Path(__file__).resolve().parent / "disk.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _disk = mod
            mod.init()   # сақталған индексті жүктеу / жаңа компьютерде алғашқы сканер + бағдарлама watcher
    return _disk


_org = None


def load_org():
    """organize.py — «Файлдар» бөлімі: Downloads реттеу, ~/КАРТА.md, іздеу индексі."""
    global _org
    with _monitor_lock:
        if _org is None:
            spec = importlib.util.spec_from_file_location("organize", Path(__file__).resolve().parent / "organize.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _org = mod
    return _org


def warm_disk():
    """Сервер қосылғанда «Диск» индексін және бағдарламалар тізімін фонда дайындау (бетті ашпай-ақ)."""
    if not LITE:
        threading.Thread(target=lambda: (load_disk(), programs_cached()), daemon=True).start()
    threading.Thread(target=lambda: projects_list(), daemon=True).start()   # «Жобалар» беті мен Ctrl+K бірден ашылсын


_prog = {"data": None, "at": 0.0, "busy": False}
_prog_lock = threading.Lock()


def _prog_refresh():
    try:
        data = load_disk().programs()
        with _prog_lock:
            _prog.update(data=data, at=time.time())
    finally:
        _prog["busy"] = False


def programs_cached(force=False):
    """«Бағдарламалар» тізімі ~3 с есептеледі: кэштен бірден береміз, 30 с-тан ескі болса фонда жаңартамыз."""
    if _prog["data"] is None or force:
        _prog["busy"] = True
        _prog_refresh()
    elif time.time() - _prog["at"] > 30 and not _prog["busy"]:
        _prog["busy"] = True
        threading.Thread(target=_prog_refresh, daemon=True).start()
    return _prog["data"]


# Lamo.exe (desktop.py) терезесін көрсететін функцияны осында қояды: екінші рет ашқанда бар терезе шығады
APP_SHOW = None
APP_HIDDEN = False   # десктоп терезесі трейде жасырын ба (desktop.py қояды)


_notes = None
_notes_lock = threading.Lock()


def load_notes():
    """notes.py — «Жазбалар» бөлімі (Obsidian орнына)."""
    global _notes
    with _notes_lock:
        if _notes is None:
            spec = importlib.util.spec_from_file_location("notes", Path(__file__).resolve().parent / "notes.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _notes = mod
    return _notes


def warm_tokens():
    """Алғашқы толық есеп ~10 с алады — фонда алдын ала жасап қоямыз."""
    threading.Thread(target=lambda: load_tokens().report(), daemon=True).start()


class Server(ThreadingHTTPServer):
    # Windows-та SO_REUSEADDR бір портқа бірнеше серверді қатар отырғызады — ескісі жауап бере береді.
    # Оның орнына портты жалғыз иелену: екінші дана бірден қате алып, барына қосылады.
    allow_reuse_address = False

    def server_bind(self):
        import socket as _s
        if hasattr(_s, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(_s.SOL_SOCKET, _s.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # бет жабылғанда/жаңарғанда үзілген байланыстар — қалыпты жағдай, логқа шығармаймыз
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        if len(data) > 32 * 1024 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            import gzip
            data = gzip.compress(data, 5)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "host"})
        path = self.path.split("?")[0]
        if path == "/":
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/lamo.css":
            return self._send(200, (STATIC / "lamo.css").read_bytes(), "text/css; charset=utf-8")
        if path == "/i18n.js":
            lang = get_lang()
            d = {}
            if lang != "kk":
                try:
                    d = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
                except Exception:
                    pass
            head = f"window.LAMO_LANG={json.dumps(lang)};window.LAMO_DICT={json.dumps(d, ensure_ascii=False)};\n"
            return self._send(200, head.encode("utf-8") + (STATIC / "i18n.js").read_bytes(), "text/javascript; charset=utf-8")
        if path == "/api/lang":
            return self._send(200, {"lang": get_lang(), "langs": LANGS})
        if path in ("/nav.js", "/ring.js"):
            js = (STATIC / path[1:]).read_bytes()
            if path == "/nav.js":
                js = f"window.LAMO_LITE={'true' if LITE else 'false'};\n".encode() + js
            return self._send(200, js, "text/javascript; charset=utf-8")
        if LITE and any(path == x.rstrip("/") or (x.endswith("/") and path.startswith(x)) for x in LITE_OFF):
            if path.startswith("/api/"):
                return self._send(404, {"error": "Lamo Lite-та жоқ"})
            self.send_response(302); self.send_header("Location", "/"); self.end_headers(); return
        if path == "/api/tasks":
            state = ws.load()
            tasks = sorted(state["tasks"].values(), key=lambda t: t["updated"], reverse=True)
            for t in tasks:  # тапсырманың сессиялары тізімде бар ма
                t["known_sessions"] = [x for x in t.get("sessions", []) if store.get(x)]
            return self._send(200, {"tasks": tasks})
        if path == "/tokens":
            return self._send(200, (STATIC / "tokens.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/tokens":
            sm_ = store.summaries()
            titles = {x["id"]: x["title"] for x in sm_}
            projects = {x["id"]: x.get("project") or "" for x in sm_}
            return self._send(200, load_tokens().report(titles=titles, projects=projects))
        if path == "/monitor":
            return self._send(200, (STATIC / "monitor.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/projects":
            return self._send(200, (STATIC / "projects.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/projects":
            return self._send(200, projects_list())
        if path == "/api/search":
            from urllib.parse import parse_qs, urlparse
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0]
            return self._send(200, search_all(q))
        if path == "/notes":
            return self._send(200, (STATIC / "notes.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/api/notes/"):
            from urllib.parse import parse_qs, urlparse
            qs = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            n, sub = load_notes(), path[len("/api/notes/"):]
            try:
                if sub == "tree":
                    return self._send(200, n.tree())
                if sub == "read":
                    return self._send(200, n.read(qs.get("path")))
                if sub == "search":
                    return self._send(200, n.search(qs.get("q")))
                if sub == "backlinks":
                    return self._send(200, n.backlinks(qs.get("path") or ""))
                if sub == "tags":
                    return self._send(200, n.tags())
                if sub == "file":
                    data, ctype = n.file_bytes(qs.get("path"))
                    return self._send(200, data, ctype)
            except n.NoteError as ex:
                return self._send(400, {"error": str(ex)})
            return self._send(404, {"error": "not found"})
        if path == "/disk":
            return self._send(200, (STATIC / "disk.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/files":
            return self._send(200, (STATIC / "files.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/api/files/"):
            from urllib.parse import parse_qs, urlparse
            qs = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            o, sub = load_org(), path[len("/api/files/"):]
            if sub == "plan":
                return self._send(200, o.plan())
            if sub == "map":
                return self._send(200, o.read_map())
            if sub == "rules":
                return self._send(200, o.rules())
            if sub == "find":
                return self._send(200, {"items": o.find(qs.get("q") or "", int(qs.get("n", 40)))})
        if path.startswith("/api/disk/"):
            from urllib.parse import parse_qs, urlparse
            qs = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            d, sub = load_disk(), path[len("/api/disk/"):]
            if sub == "drives":
                return self._send(200, {"drives": d.drives(), "scan": d.scanner.status()})
            if sub == "status":
                return self._send(200, d.scanner.status())
            if sub == "ls":
                return self._send(200, {**d.scanner.ls(qs.get("path") or "C:\\"), "scan": d.scanner.status()})
            if sub == "big":
                return self._send(200, {"files": d.scanner.biggest(int(qs.get("n", 100)))})
            if sub == "caches":
                return self._send(200, d.caches())
            if sub == "programs":
                return self._send(200, programs_cached("fresh" in qs))
        if path == "/api/board":
            return self._send(200, {"messages": board.load()["messages"][-100:]})
        if path == "/api/stats":
            if APP_HIDDEN and "app=1" in self.path:   # трейдегі терезе: процестерді санамаймыз
                return self._send(200, {"paused": True})
            mon = load_monitor()
            if mon is None:
                return self._send(503, {"error": "psutil орнатылмаған: pip install psutil"})
            return self._send(200, mon.stats())
        if path == "/api/events":
            return self._events()
        if path == "/api/sessions":
            return self._send(200, {"sessions": store.summaries(), "loaded_at": store.loaded_at})
        m = re.match(r"^/api/session/([0-9a-f-]+)/conversation$", path)
        if m:
            e = store.get(m.group(1))
            if e and (e.get("ai") or "claude") != "claude":
                try:
                    return self._send(200, agents.conversation(e))
                except Exception as ex:
                    return self._send(500, {"error": str(ex)})
            if not e or not Path(e["transcript"]).is_file():
                return self._send(404, {"error": "not found"})
            return self._send(200, conversation(e["transcript"]))
        m = re.match(r"^/api/session/([0-9a-f-]+)$", path)
        if m:
            e = store.get(m.group(1))
            return self._send(200, e) if e else self._send(404, {"error": "not found"})
        self._send(404, {"error": "not found"})

    def _events(self):
        """Server-Sent Events: өзгеріс болғанда бірден, әйтпесе 15 с сайын ping."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        ver = live.ver
        try:
            self.wfile.write(f"retry: 2000\ndata: {json.dumps({'ver': ver, 'kinds': [], 'ids': []})}\n\n".encode())
            self.wfile.flush()
            while True:
                ev = live.since(ver, 15)
                if ev is None:
                    self.wfile.write(b": ping\n\n")
                else:
                    ver = ev["ver"]
                    self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def do_POST(self):
        # Бөтен сайттардан қорғаныс: тек өз хостымыз + арнайы заголовок (браузер оны preflight-сыз жібермейді)
        if not self._host_ok() or self.headers.get("X-Claude-Sessions") != "1":
            return self._send(403, {"error": "forbidden"})
        if self.path.startswith("/api/notes/upload"):  # сурет: шикі байттар, аты ?name=
            from urllib.parse import parse_qs, urlparse
            name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            size = int(self.headers.get("Content-Length") or 0)
            if size > 25 * 1024 * 1024:
                return self._send(413, {"error": "тым үлкен"})
            n = load_notes()
            try:
                return self._send(200, n.save_image(name, self.rfile.read(size)))
            except n.NoteError as ex:
                return self._send(400, {"error": str(ex)})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except Exception:
            body = {}
        path = self.path
        if path == "/api/lang":
            lang = body.get("lang")
            if lang not in LANGS:
                return self._send(400, {"error": "lang"})
            (STORE / "lang.json").write_text(json.dumps({"lang": lang}), encoding="utf-8")
            return self._send(200, {"lang": lang})
        if path.startswith("/api/notes/"):
            n, sub = load_notes(), path[len("/api/notes/"):]
            try:
                if sub == "write":
                    return self._send(200, n.write(body.get("path"), str(body.get("text", "")), body.get("mtime")))
                if sub == "create":
                    return self._send(200, n.create(body.get("folder") or "", body.get("name"), body.get("template")))
                if sub == "daily":
                    return self._send(200, n.daily())
                if sub == "mkdir":
                    return self._send(200, n.mkdir(body.get("path")))
                if sub == "rename":
                    return self._send(200, n.rename(body.get("path"), body.get("new_path")))
                if sub == "delete":
                    return self._send(200, n.delete(body.get("path")))
            except n.NoteError as ex:
                return self._send(400, {"error": str(ex)})
            except OSError as ex:
                return self._send(500, {"error": str(ex)})
            return self._send(404, {"error": "not found"})
        if path == "/api/task-status":
            tid, st = str(body.get("id", "")), body.get("status")
            state = ws.load()
            t = state["tasks"].get(tid)
            if not t or st not in ws.STATUS:
                return self._send(400, {"error": "bad request"})
            t["status"] = st
            if st == "done":
                t["next"], t["blocker"] = [], None
            t["updated"] = ws.now()
            t.setdefault("steps", []).append({"time": t["updated"], "text": f"қосымшадан: {ws.STATUS[st][1]}"})
            ws.save(state)
            return self._send(200, {"ok": True})
        if LITE and path.startswith("/api/files/") and path.endswith("/open"):
            folder = str(body.get("path") or "")
            if folder and os.path.exists(folder):
                os.startfile(folder)
                return self._send(200, {"ok": True})
            return self._send(200, {"ok": False, "error": "жоқ"})
        if LITE and (path.startswith("/api/disk/") or path.startswith("/api/files/")):
            return self._send(404, {"error": "Lamo Lite-та жоқ"})
        if path.startswith("/api/disk/"):
            d, sub = load_disk(), path[len("/api/disk/"):]
            if sub == "scan":
                d.scanner.start(str(body.get("root") or "C:\\"))
                return self._send(200, {"ok": True})
            if sub == "delete":
                return self._send(200, d.delete(str(body.get("path") or "")))
            if sub == "clean":
                return self._send(200, d.clean(str(body.get("id") or "")))
            if sub == "empty-bin":
                return self._send(200, d.empty_bin())
            if sub == "uninstall":
                _prog["at"] = 0   # тізім келесі сұрауда фонда жаңарады
                return self._send(200, d.uninstall(str(body.get("key") or "")))
            if sub == "open":
                return self._send(200, d.open_in_explorer(str(body.get("path") or "")))
            return self._send(404, {"error": "not found"})
        if path.startswith("/api/files/"):
            o, sub = load_org(), path[len("/api/files/"):]
            if sub == "apply":
                return self._send(200, o.apply(body.get("moves") or []))
            if sub == "undo":
                return self._send(200, o.undo())
            if sub == "auto":
                return self._send(200, o.set_auto(body.get("on")))
            if sub == "rules":
                return self._send(200, o.save_rules(body.get("rules")))
            if sub == "map":
                return self._send(200, o.build_map())
            if sub == "reindex":
                return self._send(200, o.build_index())
            if sub == "open":
                return self._send(200, load_disk().open_in_explorer(str(body.get("path") or "")))
            return self._send(404, {"error": "not found"})
        if path.startswith("/api/board/"):
            sub = path[len("/api/board/"):]
            if sub == "say":
                to = str(body.get("to") or "all")
                if to != "all" and not SESSION_ID_RE.match(to):
                    return self._send(400, {"error": "bad target"})
                m = board.say(str(body.get("text") or ""), to=to, pin=bool(body.get("pin")), task=bool(body.get("task")))
                return self._send(200, {"ok": bool(m), "message": m})
            if sub == "share":   # сессияның соңғы жауабын тақтаға салу (басқа сессиялар оқиды)
                sid = str(body.get("id", ""))
                e = store.get(sid) if SESSION_ID_RE.match(sid) else None
                if not e or not e.get("last_reply"):
                    return self._send(404, {"error": "жауап жоқ"})
                text = f"«{e.get('title') or 'сессия'}» сессиясының соңғы жауабы:\n{e['last_reply'][:3500]}"
                m = board.say(text, to=str(body.get("to") or "all"), pin=bool(body.get("pin")), sid=sid,
                              who=f"{agents.AIS.get(e.get('ai') or 'claude', 'AI')} · {e.get('title') or sid[:8]}")
                return self._send(200, {"ok": bool(m), "message": m})
            if sub == "pin":
                return self._send(200, {"ok": board.set_pin(str(body.get("id")), bool(body.get("pin")))})
            if sub == "del":
                return self._send(200, {"ok": board.delete(str(body.get("id")))})
            return self._send(404, {"error": "not found"})
        if path == "/api/kill":
            mon = load_monitor()
            if mon is None:
                return self._send(503, {"error": "psutil жоқ"})
            name, pid = body.get("name"), body.get("pid")
            return self._send(200, mon.kill(name=str(name) if name else None, pid=int(pid) if pid else None))
        if path == "/api/app/show":
            if APP_SHOW is None:
                return self._send(200, {"ok": False})
            APP_SHOW(body.get("page") or "")
            return self._send(200, {"ok": True})
        if path == "/api/projects/open":
            return self._send(200, project_open(str(body.get("path") or ""), str(body.get("how") or "")))
        if path == "/api/refresh":
            ids = store.refresh()
            if ids:
                live.publish({"sessions"}, ids)
            return self._send(200, {"ok": True, "count": len(store.sessions)})
        sid = str(body.get("id", ""))
        e = store.get(sid) if SESSION_ID_RE.match(sid) else None
        if not e:
            return self._send(404, {"error": "session not found"})
        if path == "/api/resume":
            resume(e, full=bool(body.get("full")))
            return self._send(200, {"ok": True})
        if path == "/api/open-note":
            url = open_note(e)
            return self._send(200, {"ok": bool(url), "url": url})
        if path == "/api/open-folder":
            return self._send(200, {"ok": open_folder(e)})
        self._send(404, {"error": "not found"})


def main():
    print("Сессиялар оқылып жатыр...")
    t = time.time()
    store.refresh()
    warm_tokens()
    print(f"{len(store.sessions)} сессия, {time.time() - t:.1f} с")
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Порт {PORT} бос емес — қосымша бұрын іске қосылған болуы мүмкін.")
        if "--no-browser" not in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return
    warm_disk()
    if not LITE:
        threading.Thread(target=lambda: load_org().start(), daemon=True).start()
    live.start()
    url = f"http://127.0.0.1:{PORT}/"
    print("Ашық:", url)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    srv.serve_forever()


if __name__ == "__main__":
    main()

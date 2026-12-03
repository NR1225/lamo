"""Claude Sessions — Claude Code сессияларын көру, іздеу және жалғастыру қосымшасы.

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

PORT = 7777
HOME = Path.home()
CLAUDE = HOME / ".claude"
PROJECTS_DIR = CLAUDE / "projects"
STORE = CLAUDE / "session-memory"
INDEX = STORE / "index.json"
CACHE = STORE / "app-cache.json"
STATIC = Path(__file__).resolve().parent / "static"
SESSION_ID_RE = re.compile(r"^[0-9a-f-]{8,64}$")

# session_memory.py-ды жүктеу (hook-пен бір парсер)
_spec = importlib.util.spec_from_file_location("session_memory", CLAUDE / "hooks" / "session_memory.py")
sm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sm)
_spec2 = importlib.util.spec_from_file_location("work_state", CLAUDE / "hooks" / "work_state.py")
ws = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(ws)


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

    def refresh(self):
        """Жаңа немесе өзгерген транскрипттерді ғана қайта оқиды (mtime бойынша кэш)."""
        with self.lock:
            cache = self._load_json(CACHE)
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
                info.update(session_id=sid, transcript=str(f), mtime=mtime,
                            project=proj[0] if proj else None)
                seen[sid] = info
            # Obsidian жазбасы бар болса (hook сақтаған), сілтемесін қосамыз
            for sid, e in seen.items():
                note = (index.get(sid) or {}).get("note")
                e["note"] = note if note and Path(note).exists() else None
            self.sessions = seen
            self.loaded_at = time.time()
            STORE.mkdir(parents=True, exist_ok=True)
            tmp = CACHE.with_suffix(".tmp")
            tmp.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
            tmp.replace(CACHE)

    def summaries(self):
        out = []
        for e in self.sessions.values():
            first = re.sub(r"<[^>]+>", " ", e["prompts"][0]["text"]).strip() if e["prompts"] else ""
            out.append({
                "id": e["session_id"],
                "title": e.get("title") or sm.clip(first, 70),
                "project": e.get("project"),
                "cwd": e.get("cwd"),
                "start": e.get("start"),
                "end": e.get("end"),
                "finished": e.get("finished"),
                "turns": e.get("turns", 0),
                "files": len(e.get("files") or []),
                "preview": sm.clip(first, 160),
                "search": " ".join([e.get("title") or "", e.get("project") or "", e.get("cwd") or ""]
                                   + [p["text"] for p in e["prompts"]]).lower()[:20000],
            })
        out.sort(key=lambda s: s["end"] or "", reverse=True)
        return out

    def get(self, sid):
        return self.sessions.get(sid)


store = Store()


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


def resume(e):
    cwd = e.get("cwd") or str(HOME)
    if not Path(cwd).is_dir():
        cwd = str(HOME)
    title = (e.get("title") or "Claude")[:40]
    # Windows Terminal-дың жаңа қойындысы, сол папкада, claude --resume <id>
    subprocess.Popen(["wt.exe", "-w", "0", "nt", "-d", cwd, "--title", title,
                      "cmd", "/k", "claude", "--resume", e["session_id"]],
                     creationflags=subprocess.CREATE_NO_WINDOW)


def open_note(e):
    note = e.get("note")
    if note and Path(note).exists():
        os.startfile("obsidian://open?path=" + quote(note.replace("\\", "/"), safe="/:"))
        return True
    return False


def open_folder(e):
    cwd = e.get("cwd")
    if cwd and Path(cwd).is_dir():
        os.startfile(cwd)
        return True
    return False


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


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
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
        if path == "/api/tasks":
            state = ws.load()
            tasks = sorted(state["tasks"].values(), key=lambda t: t["updated"], reverse=True)
            for t in tasks:  # тапсырманың сессиялары тізімде бар ма
                t["known_sessions"] = [x for x in t.get("sessions", []) if store.get(x)]
            return self._send(200, {"tasks": tasks})
        if path == "/tokens":
            return self._send(200, (STATIC / "tokens.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/tokens":
            titles = {x["id"]: x["title"] for x in store.summaries()}
            return self._send(200, load_tokens().report(titles=titles))
        if path == "/monitor":
            return self._send(200, (STATIC / "monitor.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/stats":
            mon = load_monitor()
            if mon is None:
                return self._send(503, {"error": "psutil орнатылмаған: pip install psutil"})
            return self._send(200, mon.stats())
        if path == "/api/sessions":
            return self._send(200, {"sessions": store.summaries(), "loaded_at": store.loaded_at})
        m = re.match(r"^/api/session/([0-9a-f-]+)/conversation$", path)
        if m:
            e = store.get(m.group(1))
            if not e or not Path(e["transcript"]).is_file():
                return self._send(404, {"error": "not found"})
            return self._send(200, conversation(e["transcript"]))
        m = re.match(r"^/api/session/([0-9a-f-]+)$", path)
        if m:
            e = store.get(m.group(1))
            return self._send(200, e) if e else self._send(404, {"error": "not found"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        # Бөтен сайттардан қорғаныс: тек өз хостымыз + арнайы заголовок (браузер оны preflight-сыз жібермейді)
        if not self._host_ok() or self.headers.get("X-Claude-Sessions") != "1":
            return self._send(403, {"error": "forbidden"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except Exception:
            body = {}
        path = self.path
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
        if path == "/api/refresh":
            store.refresh()
            return self._send(200, {"ok": True, "count": len(store.sessions)})
        sid = str(body.get("id", ""))
        e = store.get(sid) if SESSION_ID_RE.match(sid) else None
        if not e:
            return self._send(404, {"error": "session not found"})
        if path == "/api/resume":
            resume(e)
            return self._send(200, {"ok": True})
        if path == "/api/open-note":
            return self._send(200, {"ok": open_note(e)})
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
    url = f"http://127.0.0.1:{PORT}/"
    print("Ашық:", url)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    srv.serve_forever()


if __name__ == "__main__":
    main()

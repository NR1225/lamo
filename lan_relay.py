"""Lamo LAN relay: басқа компьютерлердегі (мысалы Mac) Claude сессияларын осы компьютердің хабар тақтасына қосу.

Тек тақта (lamo_board.py) желіге ашылады. Сессиялар, файлдар және әңгімелер желіге шықпайды.
Әр сұрауда `X-Lamo-Token` тексеріледі (кілт: ~/.claude/lamo_lan.json, алғаш іске қосқанда жасалады).

Іске қосу:  pythonw lan_relay.py         (фонда)
            python lan_relay.py --info    (IP, порт, кілтті көрсету)
Порт: 7787 (LAMO_LAN_PORT; 7778 — server.py тест порты). Файрвол: README_LAN.md қараңыз.

API (бәрі POST, JSON, X-Lamo-Token керек):
  /say      {text, to, task, pin, sid, from}  → {id}
  /deliver  {sid, mode}                      → {ctx}   (mode: start|prompt)
  /pending  {sid}                            → {pending}
  /list     {n}                              → {messages}
  /ping     {}                               → {ok, host}
"""
import hmac
import importlib.util
import json
import os
import secrets
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("LAMO_LAN_PORT") or 7787)
CLAUDE = Path.home() / ".claude"
CONF = CLAUDE / "lamo_lan.json"

_spec = importlib.util.spec_from_file_location("lamo_board", CLAUDE / "hooks" / "lamo_board.py")
board = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(board)


def conf():
    try:
        c = json.loads(CONF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    if not c.get("token"):
        c["token"] = secrets.token_urlsafe(24)
        CONF.write_text(json.dumps(c, indent=1), encoding="utf-8")
    return c


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


TOKEN = conf()["token"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send(404, {"error": "POST only"})

    def do_POST(self):
        if not hmac.compare_digest(self.headers.get("X-Lamo-Token", ""), TOKEN):
            return self._send(403, {"error": "token"})
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 64_000)
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "json"})
        p = self.path.rstrip("/")
        sid = str(body.get("sid") or "")[:64] or None
        if p == "/ping":
            return self._send(200, {"ok": True, "host": socket.gethostname()})
        if p == "/say":
            m = board.say(str(body.get("text") or ""), to=str(body.get("to") or "all"), pin=bool(body.get("pin")),
                          sid=sid, who=str(body.get("from") or "Mac Claude")[:40], task=bool(body.get("task")))
            return self._send(200, {"id": m["id"] if m else None})
        if not sid and p in ("/deliver", "/pending"):
            return self._send(400, {"error": "sid"})
        if p == "/deliver":
            mode = "start" if body.get("mode") == "start" else "prompt"
            return self._send(200, {"ctx": board.deliver(sid, mode)})
        if p == "/pending":
            return self._send(200, {"pending": board.pending(sid)})
        if p == "/list":
            n = max(1, min(int(body.get("n") or 20), 100))
            return self._send(200, {"messages": board.load()["messages"][-n:]})
        return self._send(404, {"error": "path"})


def main():
    if "--info" in sys.argv:
        print(json.dumps({"host": lan_ip(), "port": PORT, "token": TOKEN}, indent=1))
        return
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Lamo LAN relay: http://{lan_ip()}:{PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure") and sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    main()

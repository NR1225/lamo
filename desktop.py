"""Claude Sessions — десктоп қосымша (pywebview / WebView2, браузерсіз).

Сервер осы процестің ішінде (127.0.0.1:7777) жұмыс істейді, терезе жабылса бәрі тоқтайды.
Порт бос емес болса (сервер бөлек қосылып тұрса), соған қосылады.
Терезенің өлшемі мен орны ~/.claude/session-memory/window.json-да сақталады.

Іске қосу:  pythonw desktop.py [monitor]
Жинау:      build.cmd  →  dist/Claude Sessions/Claude Sessions.exe
"""
import json
import socket
import sys
import threading
from pathlib import Path

import webview

import server

STATE = server.STORE / "window.json"
PAGE = next((a for a in sys.argv[1:] if a in ("monitor", "tokens")), "")
URL = f"http://127.0.0.1:{server.PORT}/" + PAGE


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", server.PORT)) == 0


def start_server():
    if port_open():
        return  # бұрыннан қосылған сервер бар
    srv = server.Server(("127.0.0.1", server.PORT), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def load_geom():
    try:
        g = json.loads(STATE.read_text(encoding="utf-8"))
        return {k: int(g[k]) for k in ("width", "height", "x", "y") if g.get(k) is not None}
    except Exception:
        return {}


def save_geom(win):
    try:
        g = {"width": win.width, "height": win.height, "x": win.x, "y": win.y}
        if g["width"] > 300 and g["height"] > 300 and g["x"] > -2000 and g["y"] > -2000:
            STATE.write_text(json.dumps(g), encoding="utf-8")
    except Exception:
        pass


def main():
    server.store.refresh()
    server.warm_tokens()
    start_server()
    g = load_geom()
    win = webview.create_window(
        "Claude Sessions", URL,
        width=g.get("width", 1400), height=g.get("height", 880), x=g.get("x"), y=g.get("y"),
        min_size=(420, 520), background_color="#050608", text_select=True,
    )
    win.events.closing += lambda: save_geom(win)
    icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "app.ico"
    webview.start(gui="edgechromium", icon=str(icon) if icon.exists() else None, private_mode=False,
                  storage_path=str(server.STORE / "webview"))


if __name__ == "__main__":
    main()

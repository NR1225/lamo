"""Lamo — десктоп қосымша (pywebview / WebView2, браузерсіз) + жүйелік трей.

Сервер осы процестің ішінде (127.0.0.1:7777) жұмыс істейді. Терезені жапса — трейге кетеді,
сервер (іздеу, карта, real-time) жұмысын жалғастырады. Толық шығу — трей мәзіріндегі «Шығу».
Lamo бұрыннан қосулы болса, екінші рет ашқанда бар терезе шығады (жаңа процесс жасалмайды).
Терезенің өлшемі мен орны ~/.claude/session-memory/window.json-да сақталады.

Іске қосу:  pythonw desktop.py [monitor|tokens] [--hidden]   (--hidden: тек трейде, Windows автоқосылуы үшін)
Жинау:      build.cmd  →  dist/Lamo/Lamo.exe (жеңіл) + dist/LamoPro/LamoPro.exe (толық)
"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import gamewatch

PORT = int(os.environ.get("LAMO_PORT", 7777))
PAGE = next((a for a in sys.argv[1:] if a in ("monitor", "tokens", "files", "disk", "notes", "projects")), "")
HIDDEN = "--hidden" in sys.argv


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def show_existing():
    """Бар Lamo-ның терезесін шығару. True — шықты, бұл процесс керек емес."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/app/show", method="POST",
                                     data=json.dumps({"page": PAGE}).encode(),
                                     headers={"X-Claude-Sessions": "1", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return bool(json.loads(r.read()).get("ok"))
    except Exception:
        return False


if __name__ == "__main__" and HIDDEN:
    if gamewatch.AFTER in sys.argv:   # ойын ашылғанда жабылған Lamo-ның орнына күтеді; алдымен ескісі порты босатсын
        for _ in range(60):
            if not port_open():
                break
            time.sleep(0.5)
    waited = gamewatch.AFTER in sys.argv or gamewatch.running()
    if waited:   # автоқосылу ойын үстіне келсе де күтеді
        if not gamewatch.single_waiter():
            sys.exit(0)
        gamewatch.wait_end()
        gamewatch.release_waiter()
    if (waited or gamewatch.BY_CLAUDE not in sys.argv) and not gamewatch.claude_running():
        sys.exit(0)   # Claude ашық емес — Lamo керек емес; SessionStart hook-ы өзі қосады

if __name__ == "__main__" and port_open() and (HIDDEN or show_existing()):
    sys.exit(0)   # Lamo қосулы: терезесі шықты (немесе автоқосылу — ештеңе керек емес)

import webview  # noqa: E402

import lamo_setup  # noqa: E402

SETUP_LOG = lamo_setup.ensure()   # жаңа компьютерде: hook-тар, vault, ws/lamo командалары (server-ден бұрын)

import server  # noqa: E402

STATE = server.STORE / "window.json"
BASE = f"http://127.0.0.1:{server.PORT}/"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
quitting = False


def start_server():
    if port_open():
        return  # бөлек қосылған сервер (python server.py) бар — соған қосыламыз
    srv = server.Server(("127.0.0.1", server.PORT), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    server.warm_disk()
    if not server.LITE:
        threading.Thread(target=lambda: server.load_org().start(), daemon=True).start()  # Downloads реттеу + КАРТА.md
    server.live.start()


def remember_app():
    """SessionStart hook-ы Lamo-ны қайдан қосатынын білуі үшін."""
    cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve())]
    try:
        (Path.home() / ".claude" / "lamo_app.json").write_text(json.dumps({"cmd": cmd}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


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


def make_tray(win):
    try:
        import pystray
        from PIL import Image
    except ImportError:
        return None

    def show(page=None):
        server.APP_HIDDEN = False
        win.show()
        win.restore()
        if page is not None:
            win.load_url(BASE + page)
        # on_top-ты ауыстырып алдыға шығару pywebview-де тұйыққа әкеледі (сервер тоқтайды) — қолданба

    def quit_all(icon, _item=None):
        global quitting
        quitting = True
        icon.stop()
        save_geom(win)
        win.destroy()

    item = pystray.MenuItem
    menu = pystray.Menu(
        item("Lamo-ны ашу", lambda: show(), default=True),
        item("Сессиялар", lambda: show("")),
        item("Жобалар", lambda: show("projects")),
        item("Файлдар", lambda: show("files")),
        item("Жазбалар", lambda: show("notes")),
        item("Жүйе", lambda: show("monitor")),
        pystray.Menu.SEPARATOR,
        item("Шығу", quit_all),
    )
    if (HERE / "app.ico").exists():
        with Image.open(HERE / "app.ico") as im:   # файлды ұстап қалмау үшін көшірме
            img = im.copy()
    else:
        img = Image.new("RGB", (64, 64), "#d97757")
    icon = pystray.Icon("Lamo", img, server.APP_NAME, menu)
    # HTTP сұрауын ұстап тұрмау үшін бөлек ағында
    server.APP_SHOW = lambda page="": threading.Thread(target=show, args=(page or None,), daemon=True).start()
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


def main():
    if getattr(sys, "frozen", False):
        remember_app()
    server.store.refresh()
    server.warm_tokens()
    start_server()
    g = load_geom()
    win = webview.create_window(
        server.APP_NAME, BASE + PAGE,
        width=g.get("width", 1400), height=g.get("height", 880), x=g.get("x"), y=g.get("y"),
        min_size=(420, 520), background_color="#0b0b0b", text_select=True, minimized=HIDDEN,
    )
    tray = make_tray(win)

    def hide():
        server.APP_HIDDEN = True   # жасырын терезе /api/stats-пен CPU жемесін
        win.hide()

    def on_game():
        """Ойын ашылды: күтуші процесті қалдырып, толық жабылу."""
        try:
            gamewatch.spawn_waiter()
        except OSError:
            return   # қайта қоса алмасақ — жабылмаймыз
        leave()

    def leave():
        """Толық жабылу (ойын ашылды немесе Claude жабылды)."""
        global quitting
        quitting = True
        threading.Timer(10, lambda: os._exit(0)).start()   # терезе жабылмай тұрып қалса да ойынға кедергі болмасын
        if tray is not None:
            tray.stop()
        save_geom(win)
        win.destroy()

    def on_closing():
        save_geom(win)
        if tray is not None and not quitting:
            hide()      # жабу = трейге кету, сервер жұмысын жалғастырады
            return False
        return True

    win.events.closing += on_closing
    if HIDDEN and tray is not None:   # автоқосылу: тек трейде тұру
        win.events.shown += hide
    threading.Thread(target=gamewatch.watch, args=(on_game, leave, lambda: server.APP_HIDDEN), daemon=True, name="gamewatch").start()
    webview.start(gui="edgechromium", icon=str(HERE / "app.ico") if (HERE / "app.ico").exists() else None,
                  private_mode=False, storage_path=str(server.STORE / "webview"))
    if tray is not None and not quitting:
        tray.stop()
    if quitting:
        os._exit(0)   # 10 с таймерін күтпей бірден шығу


if __name__ == "__main__":
    main()

"""Claude Sessions — десктоп терезе ретінде ашу.

Сервер қосылмаған болса консолсіз іске қосады, сосын Edge-ті --app режимінде
(мекенжай жолағы мен қойындыларсыз, өз иконкасымен) ашады.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 7777
# `app.pyw monitor` — бірден «Жүйе» бөлімін ашады (бұрынғы Nitro Monitor ярлыгы)
URL = f"http://127.0.0.1:{PORT}/" + ("monitor" if "monitor" in sys.argv[1:] else "")
SIZE = "1400,880"


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def browser():
    for p in (r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
              r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
              r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"):
        p = os.path.expandvars(p)
        if os.path.isfile(p):
            return p
    return None


if not port_open():
    pyw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pyw), "-I", str(HERE / "server.py"), "--no-browser"],
                     cwd=HERE, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)
    for _ in range(60):
        if port_open():
            break
        time.sleep(0.25)

b = browser()
if b:
    subprocess.Popen([b, f"--app={URL}", f"--window-size={SIZE}"])
else:
    os.startfile(URL)

"""Бір файлдық орнатқыш (LamoSetup.exe / LamoProSetup.exe).
Ішіне dist/<Lamo|LamoPro> папкасы салынады; іске қосқанда уақытша папкаға ашылып, install.ps1 жүреді
(сол рұқсат сұрақтары, %LOCALAPPDATA%\\Programs-ке көшіру, белгішелер, іске қосу)."""
import subprocess
import sys
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
app = HERE / "app"
ps1 = app / "install.ps1"
if not ps1.exists():
    print("install.ps1 табылмады / not found")
    input("Enter...")
    sys.exit(1)
code = subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)])
try:
    input("\nEnter — жабу / close / закрыть")
except EOFError:
    pass
sys.exit(code)

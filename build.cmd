@echo off
rem Claude Sessions.exe жинау: dist\Claude Sessions\Claude Sessions.exe
cd /d "%~dp0"
"C:\Users\nurda\AppData\Local\Programs\Python\Python314\python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir ^
  --name "Claude Sessions" --icon app.ico ^
  --add-data "static;static" --add-data "monitor.py;." --add-data "tokens.py;." --add-data "app.ico;." ^
  --hidden-import psutil ^
  desktop.py

# -*- mode: python ; coding: utf-8 -*-
# Lamo Pro — толық нұсқа (Диск, Файлдар бар). dist/LamoPro/{LamoPro.exe, lamoc.exe}
# Екі exe, бір папка: LamoPro.exe (терезе) + lamoc.exe (консоль: hook-тар, ws, lamo list/show)
import os
HOOKS = 'hooks'   # реподағы hook-тар (~/.claude/hooks-тан көшірме: sync_hooks.cmd)
datas = [('static', 'static'), ('monitor.py', '.'), ('tokens.py', '.'), ('disk.py', '.'), ('notes.py', '.'), ('organize.py', '.'),
         ('agents.py', '.'), ('server.py', '.'), ('lamo_setup.py', '.'), ('app.ico', '.')]
datas += [(os.path.join(HOOKS, n + '.py'), 'hooks') for n in ('session_memory', 'notes_sync', 'work_state', 'lamo_board')]
datas += [(os.path.join('i18n', f), 'i18n') for f in ('ru.json', 'en.json')]
hidden = ['psutil', 'sqlite3', 'argparse', 'uuid', 'runpy', 'winreg', 'ctypes', 'shutil', 'urllib.parse',
          'importlib.util', 'http.server', 'webbrowser', 'gzip', 'socket', 'subprocess', 'difflib', 'hashlib',
          'urllib.request', 'pystray', 'pystray._win32', 'PIL.Image', 'PIL.IcoImagePlugin']

a = Analysis(['desktop.py'], pathex=[], binaries=[], datas=datas, hiddenimports=hidden + ['gamewatch'],
             hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False, optimize=0)
b = Analysis(['lamo_cli.py'], pathex=[], binaries=[], datas=[], hiddenimports=hidden,
             hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['webview', 'pystray', 'PIL'], noarchive=False, optimize=0)
pyz_a = PYZ(a.pure)
pyz_b = PYZ(b.pure)

exe_a = EXE(pyz_a, a.scripts, [], exclude_binaries=True, name='LamoPro', debug=False, bootloader_ignore_signals=False,
            strip=False, upx=True, console=False, disable_windowed_traceback=False, argv_emulation=False,
            target_arch=None, codesign_identity=None, entitlements_file=None, icon=['app.ico'])
exe_b = EXE(pyz_b, b.scripts, [], exclude_binaries=True, name='lamoc', debug=False, bootloader_ignore_signals=False,
            strip=False, upx=True, console=True, disable_windowed_traceback=False, argv_emulation=False,
            target_arch=None, codesign_identity=None, entitlements_file=None, icon=['app.ico'])
coll = COLLECT(exe_a, exe_b, a.binaries + b.binaries, a.datas + b.datas, strip=False, upx=True, upx_exclude=[], name='LamoPro')

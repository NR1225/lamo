# -*- mode: python ; coding: utf-8 -*-
# Бір файлдық орнатқыш: dist/<NAME> (Lamo | LamoPro) → dist/<NAME>Setup.exe
# Іске қосу: set LAMO_SETUP_NAME=Lamo && python -m PyInstaller --noconfirm Setup.spec
import os
NAME = os.environ.get('LAMO_SETUP_NAME', 'Lamo')
a = Analysis(['installer_exe.py'], pathex=[], binaries=[], datas=[(os.path.join('dist', NAME), 'app')],
             hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME + 'Setup', debug=False, bootloader_ignore_signals=False,
          strip=False, upx=True, upx_exclude=[], runtime_tmpdir=None, console=True, disable_windowed_traceback=False,
          argv_emulation=False, target_arch=None, codesign_identity=None, entitlements_file=None, icon=['app.ico'])

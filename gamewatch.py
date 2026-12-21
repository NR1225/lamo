"""Lamo қашан қосулы тұрады: тек Claude Code ашық кезде, ойын (cs2.exe) кезінде — жоқ.

- Claude Code сессиясы басталса — SessionStart hook-ы (lamo_board.py → launch_lamo) Lamo-ны трейде қосады.
- Claude Code процесі GRACE с бойы болмаса және терезе трейде жасырын тұрса — Lamo өзі жабылады.
- Ойын ашылса — бірден жабылады; ойын біткенде Claude әлі ашық болса ғана қайта қосылады.

Тек процестер тізімінің атын оқиды (Toolhelp snapshot) — ойын процесін ашпайды, оған тимейді.
Күту процесі терезе мен серверді жүктемейді, сондықтан ойын кезінде жад пен CPU-ды дерлік жемейді.
Басқа ойын қосу: LAMO_GAMES="cs2.exe;dota2.exe". Өшіру: LAMO_GAMES="" (бос).
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

GAMES = {g.strip().lower() for g in os.environ.get("LAMO_GAMES", "cs2.exe").split(";") if g.strip()}
CLAUDE = {os.environ.get("LAMO_CLAUDE_EXE", "claude.exe").lower()}   # env — тест үшін
EVERY = 5        # с: тексеру аралығы
GRACE = 60       # с: Claude жабылғаннан кейін күту (сессияны қайта ашып үлгеру үшін)
AFTER = "--after-game"
BY_CLAUDE = "--by-claude"   # SessionStart hook-ы іске қосты


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("ppid", wintypes.DWORD), ("pri", wintypes.LONG), ("flags", wintypes.DWORD),
                ("exe", wintypes.WCHAR * 260)]


def _pids(names):
    """Аты names ішіндегі процестердің pid тізімі. Windows емес немесе тізім оқылмаса — бос."""
    if not names or sys.platform != "win32":
        return []
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.CreateToolhelp32Snapshot(2, 0)     # TH32CS_SNAPPROCESS
    if not h or h == wintypes.HANDLE(-1).value:
        return []
    out = []
    try:
        e = _Entry()
        e.dwSize = ctypes.sizeof(e)
        ok = k.Process32FirstW(h, ctypes.byref(e))
        while ok:
            if e.exe.lower() in names:
                out.append(e.pid)
            ok = k.Process32NextW(h, ctypes.byref(e))
        return out
    finally:
        k.CloseHandle(h)


def running():
    """Ойын қосулы ма."""
    return bool(_pids(GAMES))


def claude_running():
    """Claude Code (CLI) ашық па. Claude десктоп қосымшасы да claude.exe — ол (WindowsApps) есептелмейді."""
    import psutil
    for pid in _pids(CLAUDE):
        try:
            if "\\windowsapps\\" not in psutil.Process(pid).exe().lower():
                return True
        except psutil.NoSuchProcess:
            continue
        except psutil.Error:
            return True
    return False


_mutex = None


def single_waiter():
    """Ойынның бітуін бір ғана процесс күтсін. False — басқасы күтіп тұр."""
    global _mutex
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _mutex = k.CreateMutexW(None, False, f"LamoGameWaiter{os.environ.get('LAMO_PORT', 7777)}")
    return ctypes.get_last_error() != 183     # ERROR_ALREADY_EXISTS


def release_waiter():
    global _mutex
    if _mutex:
        k = ctypes.WinDLL("kernel32")
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle(_mutex)
        _mutex = None


def wait_end():
    """Ойын біткенше күту (қатарынан екі рет жоқ болса — бітті)."""
    misses = 0
    while misses < 2:
        misses = 0 if running() else misses + 1
        if misses < 2:
            time.sleep(EVERY)


def spawn_waiter():
    """Ойын біткенше күтіп, сосын трейде ашылатын жаңа Lamo процесі."""
    cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).with_name("desktop.py"))]
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([*cmd, "--hidden", AFTER], env=env, close_fds=True,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)


def watch(on_start, on_idle, hidden):
    """Ойын енді ғана ашылғанда on_start(); Claude жабылып, терезе жасырын болса on_idle().
    Ойын үстінде Lamo-ны қолмен ашса — жаппайды. Hook қосып, бірақ claude.exe көрінбесе (npm нұсқасы) — on_idle жоқ."""
    was, seen, gone = running(), claude_running() or BY_CLAUDE not in sys.argv, None
    while True:
        time.sleep(EVERY)
        now = running()
        if now and not was:
            on_start()
            return
        was = now
        if claude_running():
            seen, gone = True, None
        elif seen and hidden():
            gone = gone or time.monotonic()
            if time.monotonic() - gone >= GRACE:
                on_idle()
                return
        else:
            gone = None

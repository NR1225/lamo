"""Lamo «Диск» бөлімі: дискілер, папка өлшемдері, ең үлкен файлдар, кэштер, орнатылған бағдарламалар.

Әрекеттер (барлығы пайдаланушы басқанда ғана):
  delete(path)      — файл/папканы Себетке жібереді (қайтаруға болады); жүйелік жерлер қорғалған
  clean(cache_id)   — белгілі кэш папкасының ішін біржола тазалайды (бос емес/бос емес файлдар өткізіледі)
  empty_bin()       — Себетті босатады (біржола)
  uninstall(key)    — бағдарламаның өз жою терезесін ашады (растауды сол терезе сұрайды)
Сканер фонда жүреді: scan(root) → status() арқылы прогресс, ls(path) — балалары өлшемімен.

Тұрақты индекс (жаңа компьютерге орнатқанда да):
  init()            — сақталған индексті жүктейді (%LOCALAPPDATA%\\Lamo\\disk_index.json.gz);
                      индекс жоқ болса (алғашқы іске қосу) — жүйелік дискіні өзі бір рет толық сканерлейді.
  Бағдарламалар әрқайсысы өз папкаларымен «байланыстырылады» (programs.json). Watcher әр минут тізілімді
  тексеріп, тек ЖАҢА орнатылған бағдарламаның папкаларын қайта санайды (refresh), жойылғанын индекстен алады.
  Толық қайта сканерлеу тек пайдаланушы батырманы басқанда.
"""
import gzip
import json
import re
import ctypes
import heapq
import os
import shutil
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

NOWIN = subprocess.CREATE_NO_WINDOW
HOME = Path.home()
LOCAL = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local"))
ROAMING = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming"))
WINDIR = Path(os.environ.get("WINDIR", r"C:\Windows"))
DATA = LOCAL / "Lamo"
INDEX = DATA / "disk_index.json.gz"
LINKS = DATA / "programs.json"
SYSROOT = (os.environ.get("SystemDrive") or "C:") + "\\"


# ---------------------------------------------------------------- дискілер
def drives():
    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if not mask >> i & 1:
            continue
        root = f"{chr(65 + i)}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) != 3:   # тек жергілікті қатты диск
            continue
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        out.append({"root": root, "total": u.total, "used": u.used, "free": u.free, "pct": round(u.used / u.total * 100, 1)})
    return out


# ---------------------------------------------------------------- қорғау
def _norm(p):
    return os.path.normcase(os.path.abspath(p)).rstrip("\\")


PROTECT_EXACT = {_norm(x) for x in [HOME, HOME / "AppData", LOCAL, ROAMING, HOME / "AppData" / "LocalLow", HOME / "Desktop",
                                    HOME / "Documents", HOME / "Downloads", HOME / "Pictures", HOME / "Videos", HOME / "Music",
                                    r"C:\Users", r"C:\ProgramData", r"C:\Program Files", r"C:\Program Files (x86)"]}
PROTECT_TREE = [_norm(x) for x in [WINDIR, r"C:\$Recycle.Bin", r"C:\System Volume Information", r"C:\Recovery", r"C:\Boot",
                                   HOME / ".claude", Path(__file__).resolve().parent]]
PROTECT_FILES = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log.tmp", "bootmgr", "ntuser.dat"}


def protected(path):
    n = _norm(path)
    if len(n) <= 3 or n in PROTECT_EXACT:          # дискінің түбірі, профиль, негізгі папкалар
        return True
    if os.path.basename(n) in PROTECT_FILES:
        return True
    return any(n == t or n.startswith(t + "\\") for t in PROTECT_TREE)


# ---------------------------------------------------------------- сканер
_save_lock = threading.Lock()


class Scanner:
    """Бір түбірді фонда айналып шығады: әр папканың өлшемі мен файл саны, ең үлкен 200 файл."""

    def __init__(self):
        self.lock = threading.Lock()
        self.root = None
        self.sizes = {}        # norm(dir) -> [size, files, dirs]
        self.names = {}        # norm(dir) -> шын жазылуы
        self.top = []          # (size, path) min-heap
        self.state = "idle"    # idle | scanning | done
        self.done_files = 0
        self.done_bytes = 0
        self.started = 0
        self.finished = 0
        self.cancel = False

    def start(self, root):
        with self.lock:
            if self.state == "scanning":
                self.cancel = True
        t = threading.Thread(target=self._run, args=(root,), daemon=True)
        t.start()

    def _run(self, root):
        time.sleep(0.05)
        with self.lock:
            self.root, self.sizes, self.names, self.top = root, {}, {}, []
            self.state, self.done_files, self.done_bytes, self.cancel = "scanning", 0, 0, False
            self.started, self.finished = time.time(), 0
        self._walk(root)
        with self.lock:
            if self.cancel:
                return
            self.state, self.finished = "done", time.time()
        self.save()
        relink_all()   # толық сканнан кейін бағдарлама өлшемдерін индекстен жаңартамыз

    def _walk(self, path):
        size = files = dirs = 0
        try:
            it = os.scandir(path)
        except OSError:
            return 0, 0
        with it:
            for e in it:
                if self.cancel:
                    break
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        # reparse нүктелерін (junction) айналмаймыз — екі рет санамау үшін
                        if e.stat(follow_symlinks=False).st_file_attributes & 0x400:
                            continue
                        s, f = self._walk(e.path)
                        size += s
                        files += f
                        dirs += 1
                    else:
                        s = e.stat(follow_symlinks=False).st_size
                        size += s
                        files += 1
                        self.done_files += 1
                        self.done_bytes += s
                        if len(self.top) < 200:
                            heapq.heappush(self.top, (s, e.path))
                        elif s > self.top[0][0]:
                            heapq.heapreplace(self.top, (s, e.path))
                except OSError:
                    pass
        k = _norm(path)
        self.sizes[k] = [size, files, dirs]
        self.names[k] = path
        return size, files

    def status(self):
        return {"root": self.root, "state": self.state, "files": self.done_files, "bytes": self.done_bytes,
                "secs": round((self.finished or time.time()) - self.started, 1) if self.started else 0,
                "at": self.finished or None, "saved": INDEX.exists()}

    # ---- тұрақты индекс
    def save(self):
        if self.state != "done":
            return
        with self.lock:
            data = {"v": 1, "root": self.root, "started": self.started, "finished": self.finished,
                    "files": self.done_files, "bytes": self.done_bytes,
                    "sizes": [[k, *v] for k, v in self.sizes.items()], "top": list(self.top)}
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            tmp = INDEX.with_name(f"disk_index.{os.getpid()}.{threading.get_ident()}.tmp")
            with _save_lock:
                with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as f:
                    json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
                os.replace(tmp, INDEX)
        except OSError:
            pass

    def load(self):
        try:
            with gzip.open(INDEX, "rt", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False
        if data.get("v") != 1 or self.state == "scanning":
            return False
        with self.lock:
            self.root, self.started, self.finished = data["root"], data["started"], data["finished"]
            self.done_files, self.done_bytes = data["files"], data["bytes"]
            self.sizes = {r[0]: r[1:] for r in data["sizes"]}
            self.top = [tuple(t) for t in data["top"]]
            heapq.heapify(self.top)
            self.state = "done"
        return True

    def covers(self, path):
        if self.state != "done" or not self.root:
            return False
        r = _norm(self.root)
        k = _norm(path)
        return k == r or k.startswith(r if r.endswith("\\") else r + "\\")

    def refresh(self, path):
        """Тек бір папканы (бағдарлама папкасын) қайта санап, ата-папкаларға айырманы қосу — толық сканерсіз."""
        if not self.covers(path):
            return None
        k = _norm(path)
        old = self.sizes.get(k)
        if not os.path.isdir(path):
            self.forget(path)
            return 0
        with self.lock:
            for d in [d for d in self.sizes if d.startswith(k + "\\")]:
                self.sizes.pop(d, None)
            self.top = [(s, p) for s, p in self.top if not _norm(p).startswith(k + "\\")]
            heapq.heapify(self.top)
            files0, bytes0 = self.done_files, self.done_bytes
            size, files = self._walk(path)
            self.done_files, self.done_bytes = files0, bytes0
            ds = size - (old[0] if old else 0)
            df = files - (old[1] if old else 0)
            parent = os.path.dirname(k)
            while parent and parent in self.sizes:
                self.sizes[parent][0] += ds
                self.sizes[parent][1] += df
                np_ = os.path.dirname(parent)
                if np_ == parent:
                    break
                parent = np_
            self.done_files += df
            self.done_bytes += ds
        return size

    def size_of(self, path):
        info = self.sizes.get(_norm(path))
        return info[0] if info else None

    def ls(self, path):
        """Папканың балалары өлшемімен (сканерленген болса), үлкені бірінші."""
        items = []
        try:
            it = os.scandir(path)
        except OSError as ex:
            return {"error": str(ex), "items": []}
        with it:
            for e in it:
                try:
                    isdir = e.is_dir(follow_symlinks=False)
                    if isdir:
                        info = self.sizes.get(_norm(e.path))
                        size, files = (info[0], info[1]) if info else (None, None)
                    else:
                        size, files = e.stat(follow_symlinks=False).st_size, None
                    items.append({"name": e.name, "path": e.path, "dir": isdir, "size": size, "files": files,
                                  "mtime": e.stat(follow_symlinks=False).st_mtime, "protected": protected(e.path)})
                except OSError:
                    pass
        items.sort(key=lambda x: -(x["size"] or 0))
        for x in items[:300]:
            x["what"] = describe(x["name"], x["path"], x["dir"])
        own = self.sizes.get(_norm(path))
        return {"path": path, "size": own[0] if own else None, "items": items, "protected": protected(path)}

    def biggest(self, n=100):
        out = []
        for s, p in sorted(self.top, reverse=True)[:n]:
            if os.path.exists(p):
                out.append({"path": p, "name": os.path.basename(p), "size": s, "protected": protected(p),
                            "what": describe(os.path.basename(p), p)})
        return out

    def forget(self, path):
        """Жойылған жолдың өлшемін ата-папкалардан шегеру."""
        k = _norm(path)
        info = self.sizes.get(k)
        size = info[0] if info else None
        if size is None:
            for i, (s, p) in enumerate(self.top):
                if _norm(p) == k:
                    size = s
        if size is None:
            return
        for d in list(self.sizes):
            if d.startswith(k + "\\") or d == k:
                self.sizes.pop(d, None)
        parent = os.path.dirname(k)
        while parent and parent in self.sizes:
            self.sizes[parent][0] -= size
            np = os.path.dirname(parent)
            if np == parent:
                break
            parent = np
        self.top = [(s, p) for s, p in self.top if not (_norm(p) == k or _norm(p).startswith(k + "\\"))]
        heapq.heapify(self.top)


scanner = Scanner()


def init():
    """Сервер іске қосылғанда: индексті жүктеу немесе (жаңа компьютер) алғашқы толық сканер, сосын watcher."""
    if getattr(init, "done", False):
        return
    init.done = True
    if not scanner.load():
        scanner.start(SYSROOT)      # алғашқы рет — өзі сканерлейді, біткенде relink_all() бағдарламаларды байланыстырады
    else:
        threading.Thread(target=sync_programs, daemon=True).start()
    threading.Thread(target=_watch, daemon=True).start()


def _watch():
    while True:
        time.sleep(60)
        try:
            if sync_programs()["changed"]:
                scanner.save()
        except Exception:
            pass


# ---------------------------------------------------------------- Себетке жіберу
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", ctypes.c_uint), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


def to_recycle_bin(path):
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted


def delete(path):
    if not path or not os.path.isabs(path) or not os.path.exists(path):
        return {"ok": False, "error": "жол табылмады"}
    if protected(path):
        return {"ok": False, "error": "қорғалған жер — жоюға болмайды"}
    ok = to_recycle_bin(path)
    if ok:
        scanner.forget(path)
        threading.Thread(target=scanner.save, daemon=True).start()   # индекс жойылғанды есте сақтасын
    return {"ok": ok and not os.path.exists(path), "error": None if ok else "жойылмады (бос емес не рұқсат жоқ)"}


# ---------------------------------------------------------------- кэштер
def _caches():
    c = [
        ("temp", "Уақытша файлдар (сіздікі)", Path(os.environ.get("TEMP", LOCAL / "Temp")), "Бағдарламалар қалдырған уақытша файлдар"),
        ("wintemp", "Windows уақытша файлдары", WINDIR / "Temp", "Әкімші құқығы болмаса, бір бөлігі ғана тазаланады"),
        ("chrome", "Chrome кэші", LOCAL / "Google/Chrome/User Data/Default/Cache", "Сайттар қайта жүктеледі, кіру сақталады"),
        ("chrome_code", "Chrome код кэші", LOCAL / "Google/Chrome/User Data/Default/Code Cache", ""),
        ("edge", "Edge кэші", LOCAL / "Microsoft/Edge/User Data/Default/Cache", "Сайттар қайта жүктеледі, кіру сақталады"),
        ("edge_code", "Edge код кэші", LOCAL / "Microsoft/Edge/User Data/Default/Code Cache", ""),
        ("npm", "npm кэші", LOCAL / "npm-cache", "Пакеттер керек кезде қайта жүктеледі"),
        ("pip", "pip кэші", LOCAL / "pip/cache", "Пакеттер керек кезде қайта жүктеледі"),
        ("yarn", "Yarn кэші", LOCAL / "Yarn/Cache", ""),
        ("thumbs", "Эскиз кэші (Explorer)", LOCAL / "Microsoft/Windows/Explorer", "Тек thumbcache/iconcache файлдары, Explorer ашық болса бір бөлігі қалады"),
        ("crash", "Апат есептері (CrashDumps)", LOCAL / "CrashDumps", ""),
        ("wer", "Windows қате есептері", LOCAL / "Microsoft/Windows/WER", ""),
        ("d3d", "DirectX шейдер кэші", LOCAL / "D3DSCache", "Ойындар бірінші ашылғанда сәл баяу болуы мүмкін"),
        ("nvidia", "NVIDIA шейдер кэші", LOCAL / "NVIDIA/DXCache", ""),
        ("vscode", "VS Code кэші", ROAMING / "Code/Cache", ""),
        ("vscode_data", "VS Code CachedData", ROAMING / "Code/CachedData", ""),
        ("discord", "Discord кэші", ROAMING / "discord/Cache", ""),
        ("telegram", "Telegram кэші", ROAMING / "Telegram Desktop/tdata/user_data", "Медиа кэші, чаттар сақталады"),
        ("winupdate", "Windows Update жүктемелері", WINDIR / "SoftwareDistribution/Download", "Әкімші құқығы керек болуы мүмкін"),
    ]
    return [{"id": i, "name": n, "path": str(p), "note": note} for i, n, p, note in c if p.exists()]


def _du(path, limit=8.0):
    """Папка өлшемі (limit секундтан асса — шамамен)."""
    total = files = 0
    t0 = time.time()
    stack = [path]
    while stack:
        if time.time() - t0 > limit:
            return total, files, True
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        pass
        except OSError:
            pass
    return total, files, False


def recycle_size():
    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]
    info = SHQUERYRBINFO(ctypes.sizeof(SHQUERYRBINFO), 0, 0)
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
        return {"size": info.i64Size, "items": info.i64NumItems}
    return {"size": None, "items": None}


def caches():
    out = []
    for c in _caches():
        s, f, approx = _du(c["path"], 4.0)
        out.append({**c, "size": s, "files": f, "approx": approx})
    out.sort(key=lambda x: -x["size"])
    return {"caches": out, "bin": recycle_size()}


def clean(cache_id):
    c = next((x for x in _caches() if x["id"] == cache_id), None)
    if not c:
        return {"ok": False, "error": "кэш табылмады"}
    root = c["path"]
    freed = removed = left = 0
    only_thumbs = cache_id == "thumbs"
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for fn in filenames:
            if only_thumbs and not (fn.startswith("thumbcache_") or fn.startswith("iconcache_")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                s = os.path.getsize(fp)
                os.remove(fp)
                freed += s
                removed += 1
            except OSError:
                left += 1
        if not only_thumbs and dirpath != root:
            try:
                os.rmdir(dirpath)
            except OSError:
                pass
    return {"ok": True, "freed": freed, "removed": removed, "left": left}


def empty_bin():
    SHERB_NOCONFIRMATION, SHERB_NOPROGRESSUI, SHERB_NOSOUND = 1, 2, 4
    before = recycle_size()["size"] or 0
    rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND)
    return {"ok": rc in (0, -2147418113), "freed": before}   # E_UNEXPECTED = себет бұрыннан бос


# ---------------------------------------------------------------- бағдарламалар
UNINST = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
          (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]


def _val(k, name):
    try:
        return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _apps_raw():
    seen = {}
    for hive, base in UNINST:
        try:
            root = winreg.OpenKey(hive, base)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    sub = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, sub) as k:
                        name = _val(k, "DisplayName")
                        if not name or _val(k, "SystemComponent") == 1 or _val(k, "ParentKeyName"):
                            continue
                        un = _val(k, "UninstallString")
                        if not un:
                            continue
                        key = f"{'HKLM' if hive == winreg.HKEY_LOCAL_MACHINE else 'HKCU'}\\{base}\\{sub}"
                        size = _val(k, "EstimatedSize")
                        d = _val(k, "InstallDate")
                        if name.lower() in seen:
                            continue
                        seen[name.lower()] = {"key": key, "name": name, "publisher": _val(k, "Publisher") or "",
                                              "version": _val(k, "DisplayVersion") or "",
                                              "size": int(size) * 1024 if isinstance(size, int) else None,
                                              "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if isinstance(d, str) and len(d) == 8 else None,
                                              "location": _val(k, "InstallLocation") or "", "uninstall": un,
                                              "comments": _val(k, "Comments") or "", "icon": _val(k, "DisplayIcon") or ""}
                except OSError:
                    pass
    return list(seen.values())


# ---- бағдарлама ↔ папка байланысы
GENERIC = {"microsoft", "windows", "corporation", "inc", "ltd", "llc", "the", "app", "apps", "tools", "software", "update",
           "runtime", "driver", "drivers", "system", "setup", "studio", "desktop", "client", "service", "services", "for", "and",
           "x64", "x86", "64-bit", "32-bit", "edition", "pro", "free", "user", "machine", "redistributable", "sdk", "package", "installer", "visual", "graphics", "launcher", "agent"}
_links_lock = threading.Lock()


def _tokens(text, skip=()):
    t = re.sub(r"\(.*?\)|\bv?\d+(\.\d+)+\b|[-–]\s*\d.*$", " ", (text or "").lower())
    t = re.sub(r"[^a-zа-я0-9+ .]+", " ", t)
    words = [w for w in t.split() if w]
    full = " ".join(words)
    out = {full, full.replace(" ", "")} if full else set()
    rest = [w for w in words if w not in skip]   # баспагер атын (Google Chrome → chrome) алып тастаймыз
    if rest and len(rest[0]) >= 4 and rest[0] not in GENERIC and len(words) > 1 or (len(words) == 1 and words[0] not in skip):
        out.add(rest[0])
    return {x for x in out if len(x) >= 3}


def _bases():
    pf = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramData")]
    return [Path(p) for p in pf if p] + [LOCAL, LOCAL / "Programs", ROAMING]


def find_folders(app):
    """Бағдарламаның дискідегі папкалары: орнату жері + AppData/ProgramData ішіндегі аттас папкалар."""
    found = []
    loc = (app.get("location") or "").strip().strip('"')
    if loc and os.path.isdir(loc) and not protected(loc):
        found.append(loc)
    icon = (app.get("icon") or "").split(",")[0].strip().strip('"')
    if icon.lower().endswith(".exe") and os.path.isfile(icon):
        d = os.path.dirname(icon)
        if not protected(d) and os.path.basename(d).lower() not in ("bin", "installer"):
            found.append(d)
    pubs = _tokens(app.get("publisher")) - {"microsoft"}
    pw = set((app.get("publisher") or "").lower().replace(",", " ").split()) | {"microsoft"}
    names = _tokens(app.get("name"), pw)
    for base in _bases():
        try:
            children = [e for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for e in children:
            n = e.name.lower()
            if n in names or n.replace(" ", "") in names:
                found.append(e.path)
            elif n in pubs:   # Publisher\Бағдарлама (мыс. Google\Chrome)
                try:
                    for g in os.scandir(e.path):
                        gn = g.name.lower()
                        if g.is_dir(follow_symlinks=False) and (gn in names or gn.replace(" ", "") in names):
                            found.append(g.path)
                except OSError:
                    pass
    out = []   # қайталау мен бір-бірінің ішіндегілерді алып тастау
    for f in sorted({_norm(x): x for x in found if not protected(x)}.values(), key=lambda x: len(x)):
        if not any(_norm(f).startswith(_norm(o) + "\\") for o in out):
            out.append(f)
    return out


def _folder_size(path):
    s = scanner.size_of(path)
    if s is None and scanner.state != "scanning":
        s = _du(path, 1.0)[0]
    return s


def _load_links():
    try:
        return json.loads(LINKS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_links(links):
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = LINKS.with_suffix(".tmp")
        tmp.write_text(json.dumps(links, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, LINKS)
    except OSError:
        pass


def _link(app, refresh=False):
    folders = find_folders(app)
    if refresh:   # жаңа бағдарлама: тек оның папкаларын қайта санаймыз
        for f in folders:
            scanner.refresh(f)
    return {"name": app["name"], "version": app.get("version", ""), "folders": folders,
            "disk": sum(_folder_size(f) or 0 for f in folders), "linked": time.time()}


def sync_programs():
    """Тізілімді сақталған байланыстармен салыстыру: жаңасын байланыстыру, жойылғанын алу. Бар бағдарламаға тимейді."""
    with _links_lock:
        links = _load_links()
        first = not links
        apps = {a["key"]: a for a in _apps_raw()}
        added, removed = [], []
        for key, a in apps.items():
            old = links.get(key)
            if old is None or old.get("version") != a.get("version", ""):   # жаңа немесе жаңартылған
                links[key] = _link(a, refresh=not first)
                if not first and old is None:
                    links[key]["new"] = True
                    added.append(a["name"])
        for key in [k for k in links if k not in apps]:
            for f in links[key].get("folders", []):
                if not os.path.exists(f):
                    scanner.forget(f)
            removed.append(links.pop(key)["name"])
        if added or removed or first:
            _save_links(links)
        return {"links": links, "added": added, "removed": removed, "changed": bool(added or removed)}


def relink_all():
    """Толық сканнан кейін: папкаларды қайта тауып, өлшемді индекстен алу (жылдам)."""
    with _links_lock:
        links = {}
        old = _load_links()
        for a in _apps_raw():
            links[a["key"]] = _link(a)
            if old.get(a["key"], {}).get("new"):
                links[a["key"]]["new"] = True
        _save_links(links)


def programs():
    r = sync_programs()
    if r["changed"]:
        threading.Thread(target=scanner.save, daemon=True).start()
    links = r["links"]
    out = []
    for a in _apps_raw():
        a = dict(a)
        a.pop("uninstall")
        icon = a.pop("icon", "").split(",")[0].strip('"')
        com = a.pop("comments", "")

        def fresh(t):   # аты қайталанбаса және нұсқа жолы болмаса ғана пайдалы
            if not t:
                return None
            tl, nl = t.lower(), a["name"].lower()
            return None if (tl in nl or nl.split(" (")[0] in tl or "version" in tl or "@" in tl or len(t) > 160) else t
        what = program_hint(a["name"], a["publisher"]) or fresh(com)
        if not what and icon.lower().endswith(".exe") and os.path.isfile(icon):
            what = fresh(exe_description(icon))
        a["what"] = what
        ln = links.get(a["key"]) or {}
        a["folders"] = ln.get("folders", [])
        a["disk"] = ln.get("disk")
        a["new"] = bool(ln.get("new")) and time.time() - ln.get("linked", 0) < 7 * 86400
        if not a["size"] and a["disk"]:
            a["size"] = a["disk"]
        if not a["location"] and a["folders"]:
            a["location"] = a["folders"][0]
        out.append(a)
    out.sort(key=lambda x: -(x["size"] or 0))
    return {"programs": out}


HINTS = [("visual c++", "Microsoft C++ кітапханасы — көп бағдарлама керек етеді, жоймаңыз"), (".net", ".NET орындау ортасы — бағдарламалар керек етеді"),
         ("driver", "Құрылғы драйвері"), ("nvidia", "NVIDIA видеокарта бағдарламасы/драйвері"), ("realtek", "Дыбыс/желі драйвері"),
         ("intel", "Intel драйвері/құралы"), ("amd", "AMD драйвері/құралы"), ("python", "Python бағдарламалау тілі"),
         ("node", "Node.js — JavaScript орындау ортасы"), ("git", "Git — код нұсқаларын басқару"), ("docker", "Docker — контейнерлер (көп орын алады)"),
         ("chrome", "Google Chrome браузері"), ("edge", "Microsoft Edge браузері"), ("firefox", "Firefox браузері"), ("office", "Офис бағдарламасы (құжат, кесте, презентация)"), ("obsidian", "Obsidian — жазбалар"), ("photos", "Windows Фотосуреттер"),
         ("teams", "Microsoft Teams"), ("onedrive", "OneDrive бұлт синхрондау"), ("steam", "Steam ойын дүкені"), ("epic", "Epic Games ойын дүкені"),
         ("visual studio code", "VS Code — код редакторы"), ("visual studio", "Visual Studio — IDE"), ("android studio", "Android Studio — мобильді IDE"),
         ("acer", "Acer ноутбук құралы"), ("copilot", "Microsoft Copilot ЖИ көмекшісі"), ("telegram", "Telegram мессенджер"), ("discord", "Discord чат"),
         ("zoom", "Zoom бейнеқоңырау"), ("obs studio", "OBS — экран жазу/стрим"), ("capcut", "CapCut — бейне монтаж"), ("figma", "Figma — дизайн"),
         ("windows sdk", "Windows әзірлеу құралдары"), ("webview2", "Edge WebView2 — көп қосымша керек етеді, жоймаңыз"), ("update", "Жаңарту қызметі"),
         ("anti", "Антивирус"), ("vpn", "VPN"), ("winrar", "WinRAR мұрағаттаушы"), ("7-zip", "7-Zip мұрағаттаушы"), ("java", "Java орындау ортасы")]


def program_hint(name, publisher=""):
    n = (name or "").lower()
    for k, v in HINTS:   # тек атауынан, тұтас сөз бойынша (obs ≠ obsidian)
        if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", n):
            return v
    return None


def uninstall(key):
    a = next((x for x in _apps_raw() if x["key"] == key), None)
    if not a:
        return {"ok": False, "error": "бағдарлама табылмады"}
    try:
        subprocess.Popen(a["uninstall"], shell=True)   # бағдарламаның өз жою терезесі ашылады
        return {"ok": True}
    except OSError as ex:
        return {"ok": False, "error": str(ex)}


def open_in_explorer(path):
    if not path or not os.path.exists(path):
        return {"ok": False}
    subprocess.Popen(["explorer", "/select,", os.path.abspath(path)] if os.path.isfile(path) else ["explorer", os.path.abspath(path)])
    return {"ok": True}


# ---------------------------------------------------------------- «бұл не?» түсіндірмелері
KNOWN = {
    # папкалар
    "windows": "Windows жүйесі — тимеңіз", "program files": "64-биттік бағдарламалар орнатылған жер",
    "program files (x86)": "32-биттік бағдарламалар орнатылған жер", "programdata": "Бағдарламалардың ортақ деректері мен баптаулары",
    "users": "Пайдаланушылар профильдері", "appdata": "Бағдарламалардың баптаулары, кэші, деректері (жасырын)",
    "local": "Осы компьютерге ғана тән деректер мен кэштер", "roaming": "Бағдарлама баптаулары (профильмен бірге көшеді)",
    "locallow": "Шектеулі режимдегі бағдарламалар деректері", "temp": "Уақытша файлдар — тазалауға болады",
    "downloads": "Жүктелген файлдар", "documents": "Құжаттар", "desktop": "Жұмыс үстелі", "pictures": "Суреттер",
    "videos": "Бейнелер", "music": "Музыка", "onedrive": "OneDrive бұлтымен синхрондалатын файлдар",
    "node_modules": "JavaScript жобасының пакеттері — `npm install` қайта жүктейді", ".git": "Git тарихы (жобаның барлық нұсқалары)",
    "__pycache__": "Python-ның уақытша компиляция файлдары — жоюға болады", ".venv": "Python виртуал ортасы (пакеттер)",
    "venv": "Python виртуал ортасы (пакеттер)", "dist": "Жиналған нұсқа (build нәтижесі)", "build": "Жинау кезіндегі аралық файлдар",
    ".next": "Next.js жинау кэші — қайта жасалады", ".cache": "Кэш — әдетте жоюға болады", "cache": "Кэш — әдетте жоюға болады",
    "code cache": "Браузер/Electron код кэші", "gpucache": "GPU кэші", "crashdumps": "Апат есептері — жоюға болады",
    ".claude": "Claude Code баптаулары, сессиялар, жад — тимеңіз", ".npm": "npm кэші", ".nuget": "NuGet (.NET) пакеттері кэші",
    ".gradle": "Gradle (Android/Java) кэші", ".android": "Android SDK баптаулары/эмулятор", ".vscode": "VS Code баптаулары",
    "$recycle.bin": "Себет", "system volume information": "Windows қалпына келтіру нүктелері — тимеңіз",
    "recovery": "Windows қалпына келтіру бөлімі", "perflogs": "Windows өнімділік журналдары", "softwaredistribution": "Windows Update файлдары",
    "winsxs": "Windows компоненттері қоймасы — қолмен тимеңіз", "system32": "Windows жүйелік файлдары — тимеңіз",
    "google": "Google бағдарламалары (Chrome т.б.)", "microsoft": "Microsoft бағдарламаларының деректері", "nvidia": "NVIDIA драйвер/кэш",
    "nvidia corporation": "NVIDIA драйвер файлдары", "docker": "Docker деректері (образдар, контейнерлер)", "packages": "Microsoft Store қосымшаларының деректері",
    "jetbrains": "JetBrains IDE деректері", "steamapps": "Steam ойындары", "steam": "Steam және ойындар", "epic games": "Epic Games ойындары",
    "obsidian": "Obsidian жазбалары/қосымшасы", "code": "Код жобалары", "telegram desktop": "Telegram файлдары мен кэші",
    "discord": "Discord қосымшасы", "spotify": "Spotify (офлайн музыка кэші)", "zoom": "Zoom қосымшасы",
    "pip": "Python pip кэші", "npm-cache": "npm кэші", "yarn": "Yarn кэші", "d3dscache": "DirectX шейдер кэші — тазалауға болады",
}
FILES = {"pagefile.sys": "Виртуал жады файлы — Windows басқарады", "hiberfil.sys": "Ұйқы режимі файлы — `powercfg /h off` өшіреді",
         "swapfile.sys": "Windows қосымшаларының своп файлы", "ntuser.dat": "Сіздің профиль тізілімі — тимеңіз", "desktop.ini": "Папка баптауы (жасырын)",
         "thumbs.db": "Эскиз кэші", "package-lock.json": "npm пакет нұсқалары"}
EXT = {".exe": "Бағдарлама", ".msi": "Орнату файлы", ".zip": "Мұрағат", ".rar": "Мұрағат", ".7z": "Мұрағат", ".iso": "Диск бейнесі",
       ".mp4": "Бейне", ".mkv": "Бейне", ".mov": "Бейне", ".avi": "Бейне", ".mp3": "Аудио", ".wav": "Аудио", ".jpg": "Сурет", ".jpeg": "Сурет",
       ".png": "Сурет", ".webp": "Сурет", ".gif": "Анимация", ".psd": "Photoshop файлы", ".pdf": "PDF құжат", ".docx": "Word құжат",
       ".xlsx": "Excel кесте", ".pptx": "Презентация", ".txt": "Мәтін", ".md": "Markdown жазба", ".json": "Деректер (JSON)", ".log": "Журнал — әдетте жоюға болады",
       ".tmp": "Уақытша файл — жоюға болады", ".dmp": "Апат дампы — жоюға болады", ".vhdx": "Виртуал диск (WSL/Docker/Hyper-V) — көп орын алады",
       ".vmdk": "Виртуал машина дискі", ".apk": "Android қосымшасы", ".dll": "Бағдарлама кітапханасы", ".sys": "Жүйелік драйвер", ".py": "Python коды",
       ".js": "JavaScript коды", ".ts": "TypeScript коды", ".html": "Веб-бет", ".db": "Дерекқор", ".sqlite": "Дерекқор", ".bak": "Сақтық көшірме",
       ".torrent": "Торрент файлы", ".ttf": "Қаріп", ".otf": "Қаріп", ".blend": "Blender жобасы", ".capcut": "CapCut жобасы"}


def exe_description(path):
    """exe/dll файлының өз сипаттамасы (FileDescription)."""
    try:
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return None
        lp, ln = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(lp), ctypes.byref(ln)) or not ln.value:
            return None
        lang = ctypes.cast(lp, ctypes.POINTER(ctypes.c_ushort * 2)).contents
        sub = f"\\StringFileInfo\\{lang[0]:04x}{lang[1]:04x}\\FileDescription"
        if ver.VerQueryValueW(buf, sub, ctypes.byref(lp), ctypes.byref(ln)) and ln.value:
            return ctypes.wstring_at(lp, ln.value).rstrip("\0").strip() or None
    except Exception:
        return None
    return None


def describe(name, path=None, isdir=False):
    n = (name or "").lower()
    if isdir:
        if n in KNOWN:
            return KNOWN[n]
        if path:
            # папка ішіндегі негізгі exe-нің сипаттамасы (бағдарлама папкасы болса)
            low = _norm(path)
            if "\\program files" in low or "\\programs\\" in low:
                try:
                    exes = [e for e in os.scandir(path) if e.name.lower().endswith(".exe") and "unins" not in e.name.lower()]
                    if exes:
                        d = exe_description(max(exes, key=lambda e: e.stat().st_size).path)
                        if d:
                            return f"Бағдарлама: {d}"
                except OSError:
                    pass
        return None
    if n in FILES:
        return FILES[n]
    ext = os.path.splitext(n)[1]
    if ext in (".exe", ".dll") and path:
        d = exe_description(path)
        if d:
            return f"{EXT[ext]}: {d}"
    return EXT.get(ext)

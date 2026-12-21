"""organize.py — «Файлдар» бөлімі: Downloads реттеу, ноутбук картасы (~/КАРТА.md), жылдам іздеу индексі.

Мақсат — AI (және адам) файлды `find`-пен ұзақ іздемей, бірден табуы:
  * plan()/apply()/undo()  — Downloads түбіндегі шашыраңқы файлдарды санат папкаларына бөлу (қайтаруға болады)
  * build_map()            — ~/КАРТА.md: жобалар (топпен, жазбадағы сипаттамасымен), құжаттар, Downloads санаттары, медиа
  * build_index()/find()   — пайдаланушы папкаларының жеңіл индексі (`lamo find <сөз>`)
Тек stdlib. Деректер: %LOCALAPPDATA%\\Lamo\\organize_*.json, files_index.json.gz
"""
import gzip
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

HOME = Path.home()
DATA = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local")) / "Lamo"
RULES = DATA / "organize_rules.json"
HISTORY = DATA / "organize_history.json"
INDEX = DATA / "files_index.json.gz"
MAP = HOME / "КАРТА.md"
CODE = Path(os.environ.get("LAMO_CODE") or HOME / "code")
VAULT = Path(os.environ.get("LAMO_VAULT") or _default_vault())
MANUAL = "<!-- lamo:manual -->"

IMG = ["png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "svg", "ico", "tif", "tiff"]
ARCH = ["zip", "rar", "7z", "tar", "gz", "exe", "msi", "apk", "iso", "dmg", "msix", "appx"]
MEDIA = ["mp4", "mov", "mkv", "avi", "webm", "mp3", "wav", "m4a", "ogg", "flac", "aac"]
DOCS = ["pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "csv", "txt", "rtf", "odt", "ods", "odp"]

# Ретімен тексеріледі: алдымен атындағы сөз, сосын кеңейтім. Ешқайсысы сай келмесе — fallback.
DEFAULT_RULES = {
    "roots": ["~/Downloads"],
    "auto": False,          # true → фонда, 10 мин тыныш тұрған жаңа файлдарды өзі бөледі
    "fallback": "07 Әртүрлі",
    "categories": [
        {"name": "01 Оқу", "words": ["пж", "пз", "соөж", "срс", "срсп", "курстық", "курсов", "assessment", "topic_",
                                       "лаборатор", "лекция", "бақылау", "реферат", "homework", "силлабус", "syllabus"]},
        {"name": "03 Банер мен логотип", "words": ["banner", "банер", "logo", "логотип", "эмблема", "emblem"]},
        {"name": "04 Жұмыс құжаттары", "words": ["контрагент", "договор", "келісімшарт", "положение", "invoice",
                                                  "contract", "счет", "шот-фактура", "telegram desktop"]},
        {"name": "05 Фото мен сурет", "words": ["photo_", "whatsapp image", "chatgpt", "screenshot", "скриншот"], "ext": IMG},
        {"name": "06 Бағдарлама мен архив", "ext": ARCH},
        {"name": "08 Видео мен аудио", "ext": MEDIA},
        {"name": "09 Құжаттар", "ext": DOCS},
    ],
    # Атында осы сөз болса — жылжытпаймыз, «құпия» деп белгілейміз (оны қолмен қауіпсіз жерге қою керек)
    "secret_words": ["backup-code", "backup code", "recovery", "password", "пароль", "secret", "seed", "private key", ".pem", ".kdbx"],
}
SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
PARTIAL = (".crdownload", ".part", ".tmp", ".download", ".partial")
SETTLE = 120            # жаңа файл: соңғы 2 мин ішінде өзгерсе — әлі жүктеліп жатыр деп аламыз
AUTO_SETTLE = 600

_lock = threading.RLock()


# ---------------------------------------------------------------- ережелер
def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path, data):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def rules():
    r = _read(RULES, None)
    if not isinstance(r, dict) or not isinstance(r.get("categories"), list):
        r = json.loads(json.dumps(DEFAULT_RULES))
        _write(RULES, r)
    for k, v in DEFAULT_RULES.items():
        r.setdefault(k, v)
    return r


def save_rules(r):
    if not isinstance(r, dict) or not isinstance(r.get("categories"), list):
        return {"ok": False, "error": "categories тізімі керек"}
    for c in r["categories"]:
        if not isinstance(c, dict) or not str(c.get("name") or "").strip():
            return {"ok": False, "error": "әр санатта name болуы керек"}
        if re.search(r'[\\/:*?"<>|]', c["name"]):
            return {"ok": False, "error": f"папка атында рұқсат етілмеген таңба: {c['name']}"}
    _write(RULES, r)
    return {"ok": True}


def _roots(r=None):
    out = []
    for x in (r or rules())["roots"]:
        p = Path(os.path.expanduser(os.path.expandvars(str(x))))
        if p.is_dir():
            out.append(p)
    return out


def _cat_names(r):
    return {c["name"] for c in r["categories"]} | {r["fallback"]}


def classify(name, is_dir, r):
    """→ (санат | None, құпия ма)"""
    low = name.lower()
    if any(w in low for w in r.get("secret_words") or []):
        return None, True
    ext = low.rsplit(".", 1)[-1] if "." in low and not is_dir else ""
    for c in r["categories"]:
        if any(w.lower() in low for w in c.get("words") or []):
            return c["name"], False
    if is_dir:
        return None, False          # белгісіз папка: өзі таңдасын
    for c in r["categories"]:
        if ext and ext in (c.get("ext") or []):
            return c["name"], False
    return r["fallback"], False


# ---------------------------------------------------------------- Downloads реттеу
def _size(p):
    try:
        if p.is_file():
            return p.stat().st_size
        total = 0
        for dp, _, fs in os.walk(p):
            for f in fs:
                try:
                    total += os.path.getsize(os.path.join(dp, f))
                except OSError:
                    pass
        return total
    except OSError:
        return 0


def plan(settle=SETTLE):
    r = rules()
    cats = _cat_names(r)
    now = time.time()
    items = []
    for root in _roots(r):
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for e in entries:
            name = e.name
            if name in cats or name.lower() in SKIP_NAMES or name.startswith(".") or name.startswith("MicrosoftWindows."):
                continue
            if name.lower().endswith(PARTIAL):
                continue
            try:
                st = e.stat()
                is_dir = e.is_dir()
            except OSError:
                continue
            if is_dir and _is_project(e.path):
                continue            # код жобасы — Downloads санатына емес, ~/code-қа өзің көшір
            fresh = now - st.st_mtime < settle
            cat, secret = classify(name, is_dir, r)
            items.append({"path": e.path, "root": str(root), "name": name, "dir": is_dir,
                          "size": None if is_dir else st.st_size, "mtime": st.st_mtime,
                          "cat": cat, "secret": secret, "fresh": fresh})
    items.sort(key=lambda i: (i["cat"] is None, i["cat"] or "", i["name"].lower()))
    folders = []
    for root in _roots(r):
        for c in sorted(cats):
            d = root / c
            if d.is_dir():
                try:
                    n = sum(1 for _ in os.scandir(d))
                except OSError:
                    n = 0
                folders.append({"root": str(root), "name": c, "count": n})
    return {"items": items, "categories": [c["name"] for c in r["categories"]] + [r["fallback"]],
            "folders": folders, "auto": bool(r.get("auto")), "roots": [str(p) for p in _roots(r)],
            "can_undo": bool(_read(HISTORY, [])), "map": str(MAP), "map_time": MAP.stat().st_mtime if MAP.exists() else None}


def _free(dst):
    if not dst.exists():
        return dst
    stem, suf = (dst.stem, dst.suffix) if dst.is_file() or "." in dst.name else (dst.name, "")
    for i in range(2, 1000):
        cand = dst.with_name(f"{stem} ({i}){suf}")
        if not cand.exists():
            return cand
    raise OSError("бос ат табылмады")


def apply(moves, source="қолмен"):
    """moves: [{path, cat}] — тек roots ішіндегі тікелей элементтер, cat — белгілі санат."""
    r = rules()
    cats = _cat_names(r)
    roots = {str(p).lower(): p for p in _roots(r)}
    done, errors = [], []
    with _lock:
        for m in moves:
            src = Path(str(m.get("path") or ""))
            cat = str(m.get("cat") or "")
            if cat not in cats or str(src.parent).lower() not in roots or not src.exists() or src.name in cats:
                errors.append({"path": str(src), "error": "рұқсат жоқ немесе табылмады"})
                continue
            try:
                folder = src.parent / cat
                folder.mkdir(exist_ok=True)
                dst = _free(folder / src.name)
                shutil.move(str(src), str(dst))
                done.append([str(src), str(dst)])
            except Exception as ex:
                errors.append({"path": str(src), "error": str(ex)})
        if done:
            hist = _read(HISTORY, [])
            hist.append({"time": time.time(), "source": source, "moves": done})
            _write(HISTORY, hist[-30:])
    if done:
        threading.Thread(target=refresh_all, daemon=True).start()
    return {"ok": not errors, "moved": len(done), "errors": errors}


def undo():
    with _lock:
        hist = _read(HISTORY, [])
        if not hist:
            return {"ok": False, "error": "қайтаратын ештеңе жоқ"}
        last = hist.pop()
        back, errors = 0, []
        for src, dst in reversed(last["moves"]):
            s, d = Path(src), Path(dst)
            try:
                if d.exists() and not s.exists():
                    shutil.move(str(d), str(s))
                    back += 1
                    try:
                        d.parent.rmdir()        # бос қалса ғана өшеді
                    except OSError:
                        pass
                else:
                    errors.append(src)
            except Exception:
                errors.append(src)
        _write(HISTORY, hist)
    threading.Thread(target=refresh_all, daemon=True).start()
    return {"ok": not errors, "back": back, "errors": errors}


def set_auto(on):
    r = rules()
    r["auto"] = bool(on)
    _write(RULES, r)
    return {"ok": True, "auto": r["auto"]}


# ---------------------------------------------------------------- карта
MARKERS = ("package.json", "pyproject.toml", "requirements.txt", "setup.py", "build.gradle", "build.gradle.kts",
           "settings.gradle", "settings.gradle.kts", "go.mod", "Cargo.toml", "pom.xml", "composer.json", ".git",
           "main.py", "app.py", "server.py", "index.html", "Dockerfile", "docker-compose.yml", "manage.py")


def _is_project(p):
    try:
        names = {e.name for e in os.scandir(p)}
    except OSError:
        return False
    return bool(names & set(MARKERS)) or any(n.endswith((".sln", ".csproj", ".py", ".ipynb")) for n in names)


def _stack(p):
    out = []
    pkg = p / "package.json"
    if pkg.exists():
        try:
            j = json.loads(pkg.read_text(encoding="utf-8"))
            deps = {**(j.get("dependencies") or {}), **(j.get("devDependencies") or {})}
            for k, label in (("next", "Next.js"), ("expo", "Expo"), ("react-native", "React Native"), ("react", "React"),
                             ("vue", "Vue"), ("svelte", "Svelte"), ("electron", "Electron"), ("express", "Express"),
                             ("fastify", "Fastify"), ("vite", "Vite")):
                if k in deps and not (label == "React" and ("next" in deps or "expo" in deps)):
                    out.append(label)
            if not out:
                out.append("Node")
        except Exception:
            out.append("Node")
    if any((p / n).exists() for n in ("build.gradle.kts", "build.gradle", "settings.gradle.kts")):
        out.append("Android/Gradle")
    if any((p / n).exists() for n in ("pyproject.toml", "requirements.txt", "setup.py", "manage.py")) or list(p.glob("*.py"))[:1]:
        out.append("Python")
    if list(p.glob("*.sln"))[:1] or list(p.glob("*.csproj"))[:1]:
        out.append(".NET")
    return out[:3]


def _notes():
    """Жоба жазбалары: path → (атауы, сипаттама, status)"""
    out = {}
    root = VAULT / "Жобалар"
    if not root.is_dir():
        return out
    for md in root.rglob("*.md"):
        if "Құжаттар" in md.parts:
            continue
        try:
            text = md.read_text(encoding="utf-8")[:3000]
        except Exception:
            continue
        m = re.search(r'^path:\s*"?([^"\n]+)"?\s*$', text, re.M)
        if not m:
            continue
        desc = re.search(r"^>\s*(.+)$", text, re.M)
        st = re.search(r"^status:\s*(\S+)", text, re.M)
        key = os.path.normcase(os.path.normpath(m.group(1).strip()))
        out[key] = (md.stem, desc.group(1).strip() if desc else "", st.group(1) if st else "")
    return out


INNER = {"src", "lib", "app", "docs", "assets", "tests", "test", "dist", "public", "scripts", "static", "config", "data"}


def _projects(notes=None):
    """code/ ішіндегі жобалар. Контейнер папка (мыс. python/p2pchat) — тек жазбасы жоқ, ішкі папкалары жобаға
    ұқсайтын және src/docs секілді «жоба ішкі» папкалары жоқ болса ашылады."""
    if not CODE.is_dir():
        return []
    notes = notes if notes is not None else _notes()
    out = []
    for e in sorted(os.scandir(CODE), key=lambda e: e.name.lower()):
        if not e.is_dir() or e.name.startswith((".", "__")) or e.name in ("node_modules", "venv", ".venv"):
            continue
        p = Path(e.path)
        subs = [Path(x.path) for x in os.scandir(p) if x.is_dir() and not x.name.startswith((".", "__"))]
        container = (not _is_project(p) and os.path.normcase(os.path.normpath(str(p))) not in notes
                     and subs and not any(x.name.lower() in INNER for x in subs) and any(_is_project(x) for x in subs))
        out.extend(sorted(subs, key=lambda x: x.name.lower()) if container else [p])
    return out


def _group_key(p):
    rel = p.relative_to(CODE)
    if len(rel.parts) > 1:
        return rel.parts[0].lower()
    return re.split(r"[-_ .]", rel.parts[0].lower())[0]


def _ls(p, limit=20, dirs_only=False):
    try:
        es = [e for e in os.scandir(p) if not e.name.startswith(".") and e.name.lower() not in SKIP_NAMES
              and (e.is_dir() or not dirs_only)]
    except OSError:
        return []
    es.sort(key=lambda e: (not e.is_dir(), e.name.lower()))
    return es[:limit], len(es)


def build_map():
    notes = _notes()
    projs = _projects(notes)
    groups = {}
    for p in projs:
        groups.setdefault(_group_key(p), []).append(p)
    big = {k: v for k, v in groups.items() if len(v) > 1}
    rest = [p for k, v in groups.items() if len(v) == 1 for p in v]

    def line(p):
        rel = str(p.relative_to(CODE)).replace("\\", "/")
        n = notes.get(os.path.normcase(os.path.normpath(str(p))))
        bits = []
        if n:
            if n[1] and not n[1].startswith("("):
                bits.append(n[1] if len(n[1]) <= 140 else n[1][:137] + "…")
            if n[2] and n[2] not in ("active",):
                bits.append(n[2])
        st = _stack(p)
        if st:
            bits.append(", ".join(st))
        return f"- `{rel}`" + (f" — {' · '.join(bits)}" if bits else "")

    L = ["# Ноутбук картасы", "",
         "> Lamo автомат жасайды (Lamo → Файлдар). Файл/жоба іздемес бұрын осыны оқы. Тереңірек: `lamo find <сөз>`.",
         f"> Жаңартылды: {time.strftime('%Y-%m-%d %H:%M')}. Қолмен жазба — ең соңғы бөлімге (ол сақталады).", ""]
    L += [f"## Жобалар — `{CODE}`", ""]
    for k in sorted(big):
        L.append(f"### {k}")
        L += [line(p) for p in big[k]]
        L.append("")
    if rest:
        L.append("### Басқа")
        L += [line(p) for p in rest]
        L.append("")

    def section(title, p, depth2=True, limit=25):
        if not p.is_dir():
            return
        r = _ls(p, limit)
        if not r or not r[1]:
            return
        es, total = r
        L.append(f"## {title} — `{p}`")
        for e in es:
            if e.is_dir():
                sub = _ls(e.path, 8, dirs_only=True) if depth2 else None
                tail = f": {', '.join(s.name for s in sub[0])}" + (" …" if sub[1] > 8 else "") if sub and sub[1] else ""
                L.append(f"- `{e.name}/`{tail}")
            else:
                L.append(f"- `{e.name}`")
        if total > limit:
            L.append(f"- … тағы {total - limit}")
        L.append("")

    r = rules()
    cats = _cat_names(r)
    for root in _roots(r):
        L.append(f"## {root.name} (санаттар) — `{root}`")
        loose = 0
        for e in sorted(os.scandir(root), key=lambda e: e.name.lower()):
            if e.name in cats and e.is_dir():
                try:
                    es = sorted(os.scandir(e.path), key=lambda x: -x.stat().st_mtime)
                except OSError:
                    es = []
                sample = ", ".join(x.name for x in es[:4])
                L.append(f"- `{e.name}/` ({len(es)}): {sample}" + (" …" if len(es) > 4 else ""))
            elif e.name.lower() not in SKIP_NAMES and not e.name.startswith((".", "MicrosoftWindows.")):
                loose += 1
        if loose:
            L.append(f"- түбінде әлі бөлінбеген: {loose} (Lamo → Файлдар → Реттеу)")
        L.append("- Жаңа файлды түбіне емес, сай санатқа сал.")
        L.append("")
    rootset = {str(p).lower() for p in _roots(r)}
    for title, p in (("Құжаттар", HOME / "Documents"), ("Жұмыс үстелі", HOME / "Desktop"), ("Видео", HOME / "Videos"),
                     ("Музыка", HOME / "Music"), ("Суреттер", HOME / "Pictures")):
        if str(p).lower() not in rootset:
            section(title, p)
    if VAULT.is_dir():
        L += [f"## Жазбалар (Lamo) — `{VAULT}`", "- `Home.md`, `Жобалар/` (әр жобаның жазбасы, `path:`), `Сессиялар/`", ""]

    old = MAP.read_text(encoding="utf-8") if MAP.exists() else ""
    manual = old.split(MANUAL, 1)[1].strip("\n") if MANUAL in old else "## Қолмен жазылған\n- (мұнда өз ескертпеңді жаз — Lamo оны өшірмейді)"
    L += [MANUAL, manual, ""]
    text = "\n".join(L)
    if text.split("\n", 4)[4:] != old.split("\n", 4)[4:] or not old:     # тек уақыт өзгерсе — қайта жазбаймыз
        MAP.write_text(text, encoding="utf-8", newline="\n")
    return {"ok": True, "path": str(MAP), "projects": len(projs)}


def read_map():
    try:
        return {"text": MAP.read_text(encoding="utf-8"), "path": str(MAP), "mtime": MAP.stat().st_mtime}
    except OSError:
        return {"text": "", "path": str(MAP), "mtime": None}


# ---------------------------------------------------------------- іздеу индексі
SKIP_DIRS = {"node_modules", ".git", "venv", ".venv", "env", "__pycache__", "build", "dist", ".gradle", ".next", ".expo",
             ".idea", ".vscode", "target", "obj", "bin", ".cache", ".pytest_cache", ".mypy_cache", "site-packages",
             "Pods", ".dart_tool", ".turbo", "coverage", ".svelte-kit", ".nuxt", "out", "logs", ".obsidian", ".trash"}
MAX_DEPTH = 7
MAX_ITEMS = 400_000


def index_roots():
    roots = [HOME / n for n in ("Desktop", "Documents", "Downloads", "Videos", "Music", "Pictures")]
    roots += [CODE, VAULT, HOME / "OneDrive"]
    seen, out = set(), []
    for p in roots:
        k = str(p).lower()
        if p.is_dir() and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def build_index():
    items = []
    for root in index_roots():
        stack = [(str(root), 0)]
        while stack and len(items) < MAX_ITEMS:
            d, depth = stack.pop()
            try:
                es = list(os.scandir(d))
            except OSError:
                continue
            for e in es:
                n = e.name
                if n.lower() in SKIP_NAMES:
                    continue
                try:
                    isd = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if isd:
                    if n in SKIP_DIRS or n.startswith("."):
                        continue
                    items.append([e.path, 1, 0])
                    if depth < MAX_DEPTH:
                        stack.append((e.path, depth + 1))
                else:
                    try:
                        items.append([e.path, 0, int(e.stat().st_mtime)])
                    except OSError:
                        pass
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump({"time": time.time(), "items": items}, f, ensure_ascii=False)
    os.replace(tmp, INDEX)
    return {"ok": True, "count": len(items)}


def _load_index(max_age=600):
    try:
        if time.time() - INDEX.stat().st_mtime < max_age:
            with gzip.open(INDEX, "rt", encoding="utf-8") as f:
                return json.load(f)["items"]
    except Exception:
        pass
    build_index()
    with gzip.open(INDEX, "rt", encoding="utf-8") as f:
        return json.load(f)["items"]


def find(q, n=30, max_age=600):
    words = [w for w in q.lower().replace("\\", "/").split() if w]
    if not words:
        return []
    res = []
    for path, isd, mt in _load_index(max_age):
        low = path.lower().replace("\\", "/")
        if not all(w in low for w in words):
            continue
        name = low.rsplit("/", 1)[-1]
        in_name = sum(w in name for w in words)
        score = in_name * 10 + (5 if isd else 0) - low.count("/") * 0.3 + (3 if name == " ".join(words) else 0)
        res.append((score, mt, path, isd))
    res.sort(key=lambda x: (-x[0], -x[1]))
    # бір папканың ішіндегілерін қайталамау: папка табылса, оның ішіндегі сай файлдарды қыстыру
    out, dirs = [], []
    for s, mt, path, isd in res:
        pl = path.lower()
        if any(pl.startswith(d + os.sep) for d in dirs):
            continue
        out.append({"path": path, "dir": bool(isd), "mtime": mt})
        if isd:
            dirs.append(pl)
        if len(out) >= n:
            break
    return out


# ---------------------------------------------------------------- фон
def refresh_all():
    with _lock:
        try:
            build_map()
        except Exception:
            pass
        try:
            build_index()
        except Exception:
            pass


def _sig():
    """Карта керек ететін папкалардың қолтаңбасы (жаңа жоба/папка пайда болса өзгереді)."""
    parts = []
    for p in [CODE, HOME / "Documents", HOME / "Desktop"] + _roots():
        try:
            parts.append(str(p) + "|" + ",".join(sorted(e.name for e in os.scandir(p))))
        except OSError:
            pass
    return hash("\n".join(parts))


_started = False


def start():
    """Сервер қосылғанда: картаны жаңарту + әр 60 с: өзгеріс болса карта, auto болса Downloads реттеу."""
    global _started
    if _started:
        return
    _started = True

    def loop():
        last = None
        while True:
            try:
                if rules().get("auto"):
                    p = plan(settle=AUTO_SETTLE)
                    mv = [{"path": i["path"], "cat": i["cat"]} for i in p["items"]
                          if i["cat"] and not i["secret"] and not i["fresh"] and not i["dir"]]
                    if mv:
                        apply(mv, source="автомат")
                s = _sig()
                if s != last:
                    last = s
                    refresh_all()
            except Exception:
                pass
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="organize").start()

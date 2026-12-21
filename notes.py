"""Lamo «Жазбалар» — markdown жазбалар папкасы (тек stdlib).

Папка: ~/Lamo/Жазбалар (LAMO_VAULT) — hook-тар (notes_sync, session_memory, work_state) сонда жазады,
сондықтан файлдар сол жерде қалады; Lamo оларды оқиды/өңдейді. Барлық жол vault ішінде болуы тексеріледі.
Жойылған жазба vault/.trash/ ішіне көшеді (Obsidian сияқты).
"""
import datetime as dt
import re
import shutil
import os
from pathlib import Path


def _default_vault():
    """Жазбалар папкасы: ~/Lamo/Жазбалар. Ескі ~/Obsidian/Projects әлі көшірілмесе — сол."""
    new, old = Path.home() / "Lamo" / "Жазбалар", Path.home() / "Obsidian" / "Projects"
    return old if old.is_dir() and not new.is_dir() else new

VAULT = Path(os.environ.get("LAMO_VAULT") or _default_vault())   # кез келген компьютерде өз профилінен
TRASH = VAULT / ".trash"
SKIP = {".obsidian", ".trash", ".git"}
TEXT_EXT = {".md", ".txt", ".canvas", ".json", ".css"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]')
WIKI = re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


class NoteError(Exception):
    pass


def safe(rel, must_exist=True):
    """Салыстырмалы жолды vault ішіндегі абсолют жолға айналдырады."""
    rel = str(rel or "").replace("\\", "/").strip("/")
    if not rel or any(p in ("", ".", "..") for p in rel.split("/")) or BAD_NAME.search(rel):
        raise NoteError("жол дұрыс емес")
    p = (VAULT / rel).resolve()
    if VAULT.resolve() not in p.parents:
        raise NoteError("vault-тан тыс")
    if any(part in SKIP for part in p.relative_to(VAULT.resolve()).parts):
        raise NoteError("жүйелік папка")
    if must_exist and not p.exists():
        raise NoteError("табылмады")
    return p


def rel(p):
    return p.resolve().relative_to(VAULT.resolve()).as_posix()


def _walk():
    for p in VAULT.rglob("*"):
        if any(part in SKIP for part in p.relative_to(VAULT).parts):
            continue
        yield p


def tree():
    """Барлық папка мен файл: [{path, dir, mtime, size}] — фронт ағашқа өзі құрады."""
    out = []
    for p in _walk():
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({"path": rel(p), "dir": p.is_dir(), "mtime": st.st_mtime, "size": st.st_size})
    out.sort(key=lambda x: x["path"].lower())
    return {"vault": str(VAULT), "items": out}


def read(path):
    p = safe(path)
    if p.is_dir() or p.suffix.lower() not in TEXT_EXT:
        raise NoteError("мәтін файлы емес")
    return {"path": rel(p), "text": p.read_text(encoding="utf-8", errors="replace"), "mtime": p.stat().st_mtime}


def write(path, text, mtime=None):
    """Сақтау. mtime берілсе және файл одан кейін (мысалы hook) өзгерсе — қақтығыс қайтарады."""
    p = safe(path, must_exist=False)
    if p.suffix.lower() not in TEXT_EXT:
        raise NoteError("тек .md/.txt")
    if mtime is not None and p.exists() and abs(p.stat().st_mtime - float(mtime)) > 0.001:
        return {"ok": False, "conflict": True, **read(path)}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".lamo-tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    tmp.replace(p)
    return {"ok": True, "path": rel(p), "mtime": p.stat().st_mtime}


def create(folder, name, template=None):
    name = (name or "").strip()
    if not name:
        name = "Жаңа жазба"
    if not name.lower().endswith(".md"):
        name += ".md"
    base = f"{folder.strip('/')}/{name}" if folder and folder.strip("/") else name
    p = safe(base, must_exist=False)
    stem, i = p.stem, 1
    while p.exists():
        i += 1
        p = p.with_name(f"{stem} {i}.md")
    text = ""
    if template:
        t = safe(template)
        today = dt.date.today().isoformat()
        text = t.read_text(encoding="utf-8").replace("{{date}}", today).replace("{{title}}", p.stem)
    return write(rel(p), text)


def daily():
    """Бүгінгі күнделік жазба (Daily/YYYY-MM-DD.md), жоқ болса үлгіден жасайды."""
    today = dt.date.today().isoformat()
    path = f"Daily/{today}.md"
    p = safe(path, must_exist=False)
    if not p.exists():
        tpl = VAULT / "Templates" / "Daily.md"
        return create("Daily", today, "Templates/Daily.md" if tpl.exists() else None)
    return {"ok": True, "path": path}


def mkdir(path):
    p = safe(path, must_exist=False)
    p.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": rel(p)}


def rename(path, new_path):
    """Атын/орнын өзгертеді және басқа жазбалардағы [[ескі]] сілтемелерін жаңартады."""
    src, dst = safe(path), safe(new_path, must_exist=False)
    if src.is_file() and src.suffix and dst.suffix.lower() != src.suffix.lower():
        dst = dst.with_name(dst.name + src.suffix)
    if dst.exists():
        raise NoteError("бұл атпен файл бар")
    dst.parent.mkdir(parents=True, exist_ok=True)
    old_stem, new_stem = src.stem, dst.stem
    src.rename(dst)
    changed = 0
    if src.suffix.lower() == ".md" and old_stem != new_stem:
        pat = re.compile(r"(!?\[\[)" + re.escape(old_stem) + r"(?=[\]|#])")
        for f in _walk():
            if f.suffix.lower() != ".md" or not f.is_file():
                continue
            t = f.read_text(encoding="utf-8", errors="replace")
            n = pat.sub(lambda m: m.group(1) + new_stem, t)
            if n != t:
                f.write_text(n, encoding="utf-8", newline="")
                changed += 1
    return {"ok": True, "path": rel(dst), "links_updated": changed}


def delete(path):
    p = safe(path)
    TRASH.mkdir(exist_ok=True)
    target = TRASH / p.name
    if target.exists():
        target = TRASH / f"{p.stem} {dt.datetime.now():%Y%m%d-%H%M%S}{p.suffix}"
    shutil.move(str(p), str(target))
    return {"ok": True}


def _md_files():
    for f in _walk():
        if f.is_file() and f.suffix.lower() == ".md":
            yield f


def search(q, limit=60):
    q = (q or "").strip().lower()
    if not q:
        return {"results": []}
    res = []
    for f in _md_files():
        r = rel(f)
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        in_name = q in f.stem.lower()
        low = text.lower()
        i = low.find(q)
        if not in_name and i < 0:
            continue
        snip = ""
        if i >= 0:
            a = max(0, i - 50)
            snip = ("…" if a else "") + text[a:i + len(q) + 80].replace("\n", " ")
        res.append({"path": r, "snippet": snip, "score": (2 if in_name else 0) + low.count(q) * 0.01,
                    "mtime": f.stat().st_mtime})
    res.sort(key=lambda x: (-x["score"], -x["mtime"]))
    return {"results": res[:limit]}


def backlinks(path):
    stem = Path(path).stem.lower()
    out = []
    for f in _md_files():
        if rel(f) == path:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if any(Path(m.group(1).strip()).stem.lower() == stem or m.group(1).strip().lower() == stem
                   for m in WIKI.finditer(line)):
                out.append({"path": rel(f), "line": line.strip()[:200]})
                break
    return {"backlinks": out}


def tags():
    """#тег және frontmatter tags: [..] — {тег: [жолдар]}."""
    out = {}
    tag_re = re.compile(r"(?<![\w/#&])#([\w\-/]+)", re.UNICODE)
    fm_re = re.compile(r"^tags:\s*\[(.*?)\]", re.M)
    for f in _md_files():
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = set()
        m = fm_re.search(text[:1000]) if text.startswith("---") else None
        if m:
            found |= {t.strip().strip("'\"") for t in m.group(1).split(",") if t.strip()}
        body = re.sub(r"```.*?```", "", text, flags=re.S)
        found |= {t for t in tag_re.findall(body) if not t.isdigit()}
        for t in found:
            out.setdefault(t, []).append(rel(f))
    return {"tags": dict(sorted(out.items(), key=lambda kv: -len(kv[1])))}


def file_bytes(path):
    p = safe(path)
    if p.suffix.lower() not in IMG_EXT:
        raise NoteError("сурет емес")
    ctype = {".svg": "image/svg+xml", ".jpg": "image/jpeg"}.get(p.suffix.lower(), "image/" + p.suffix.lower()[1:])
    return p.read_bytes(), ctype


def save_image(name, data):
    """Қойылған (paste) суретті Attachments/ ішіне сақтайды."""
    name = BAD_NAME.sub("", Path(name or "").name) or f"Pasted {dt.datetime.now():%Y%m%d%H%M%S}.png"
    p = safe(f"Attachments/{name}", must_exist=False)
    stem, i = p.stem, 1
    while p.exists():
        i += 1
        p = p.with_name(f"{stem} {i}{p.suffix}")
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(data)
    return {"ok": True, "path": rel(p), "name": p.name}

"""static/*.html, *.js ішіндегі қазақша UI мәтіндерін жинайды → i18n/kk_keys.json (кілттер тізімі).
Шаблон ішіндегі ${...} → {0},{1}…; HTML тегтері бойынша бөлінеді; title/placeholder/aria-label атрибуттары да алынады.
Іске қосу: python tools/i18n_extract.py  (жаңа мәтін қосылса — қайта жүргізіп, жоқ аудармаларды толтыр)."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CYR = re.compile(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
ATTR = re.compile(r'\b(?:title|placeholder|aria-label|data-tip|alt)\s*=\s*(["\'])(.*?)\1', re.S)
TAG = re.compile(r"<[^<>]*>")


def js_literals(src):
    """JS көзінен жол литералдарын қайтарады (шаблонда ${…} → {n})."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i); i = n if j < 0 else j; continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        if c == "/" and re.search(r"[(,=:\[!&|?{};]\s*$|^\s*$|\breturn\s*$", src[max(0, i - 40):i].split("\n")[-1]):
            j, cls = i + 1, False   # regex литералы
            while j < n and src[j] != "\n" and (src[j] != "/" or cls):
                if src[j] == "\\": j += 1
                elif src[j] == "[": cls = True
                elif src[j] == "]": cls = False
                j += 1
            i = j + 1; continue
        if c in "'\"":
            j, buf = i + 1, []
            while j < n and src[j] != c and src[j] != "\n":
                if src[j] == "\\" and j + 1 < n:
                    buf.append(src[j:j + 2]); j += 2; continue
                buf.append(src[j]); j += 1
            out.append(unescape("".join(buf))); i = j + 1; continue
        if c == "`":
            i = template(src, i + 1, out); continue
        i += 1
    return out


def template(src, i, out):
    buf, k, n = [], 0, len(src)
    while i < n and src[i] != "`":
        if src[i] == "\\" and i + 1 < n:
            buf.append(src[i:i + 2]); i += 2; continue
        if src.startswith("${", i):
            depth, j = 1, i + 2
            start = j
            while j < n and depth:
                ch = src[j]
                if ch == "`":
                    j = template(src, j + 1, out); continue
                if ch in "'\"":
                    q, j = ch, j + 1
                    while j < n and src[j] != q:
                        j += 2 if src[j] == "\\" else 1
                    j += 1; continue
                if ch == "{": depth += 1
                elif ch == "}": depth -= 1
                j += 1
            inner = src[start:j - 1]
            out.extend(js_literals(inner))
            buf.append("{%d}" % k); k += 1
            i = j; continue
        buf.append(src[i]); i += 1
    out.append(unescape("".join(buf)))
    return i + 1


def unescape(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def renumber(s):
    k = iter(range(100))
    return re.sub(r"\{\d+\}", lambda m: "{%d}" % next(k), s)


def pieces(text):
    """HTML-ді тегтер бойынша бөледі: мәтін бөліктері + атрибут мәндері."""
    res = [m.group(2) for t in TAG.findall(text) for m in ATTR.finditer(t)]
    res += TAG.split(text)
    out = []
    for p in res:
        for line in re.split(r"\n", p):
            line = renumber(line.strip())
            if CYR.search(line) and len(line) < 400:
                out.append(line)
    return out


def html_parts(src):
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", src, re.S)
    styles = r"<style[^>]*>.*?</style>"
    markup = re.sub(r"<script[^>]*>.*?</script>", "", src, flags=re.S)
    markup = re.sub(styles, "", markup, flags=re.S)
    markup = re.sub(r"<!--.*?-->", "", markup, flags=re.S)
    return markup, "\n".join(scripts)


def main():
    keys = {}
    for f in sorted((ROOT / "static").glob("*.*")):
        if f.suffix not in (".html", ".js"):
            continue
        src = f.read_text(encoding="utf-8")
        markup, js = html_parts(src) if f.suffix == ".html" else ("", src)
        found = pieces(markup)
        for lit in js_literals(js):
            found += pieces(lit)
        for s in found:
            keys.setdefault(s, f.name)
    out = ROOT / "i18n" / "kk_keys.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(keys, ensure_ascii=False, indent=0), encoding="utf-8")
    print(len(keys), "кілт →", out)
    if "-v" in sys.argv:
        for k, v in keys.items():
            print(v, "|", k)


if __name__ == "__main__":
    main()

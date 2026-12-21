"""i18n/kk_keys.json + i18n/tr1.txt (N<TAB>ru<TAB>en, N — kk_keys ретімен) → i18n/ru.json, en.json.
Бар аудармалар сақталады; жаңа кілттер жетіспесе тізімін шығарады. '-' — аудармау."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "i18n"
keys = list(json.loads((ROOT / "kk_keys.json").read_text(encoding="utf-8")))
out = {l: {} for l in ("ru", "en")}
for l in out:
    p = ROOT / f"{l}.json"
    if p.exists():
        out[l] = json.loads(p.read_text(encoding="utf-8"))
src = ROOT / "tr1.txt"
if src.exists():
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        n, ru, en = line.split("\t")
        k = keys[int(n) - 1]
        for l, v in (("ru", ru), ("en", en)):
            if v != "-":
                out[l][k] = v
src2 = ROOT / "tr2.txt"   # kk<TAB>ru<TAB>en — Python жағынан келетін мәтіндер, қолмен қосылғандар
if src2.exists():
    for line in src2.read_text(encoding="utf-8").splitlines():
        if line.strip():
            kk, ru, en = line.split("\t")
            out["ru"][kk], out["en"][kk] = ru, en
for l, d in out.items():
    (ROOT / f"{l}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    miss = [k for k in keys if k not in d]
    print(l, len(d), "аударма, жоқ:", len(miss), miss[:20])

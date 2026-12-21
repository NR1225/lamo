"""i18n/tr1.txt, tr2.txt (kk<TAB>ru<TAB>en) → i18n/ru.json, en.json. kk_keys.json-дағы аударылмағандарды тізіп шығарады."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "i18n"
keys = list(json.loads((ROOT / "kk_keys.json").read_text(encoding="utf-8")))
out = {l: {} for l in ("ru", "en")}
for l in out:
    p = ROOT / f"{l}.json"
    if p.exists():
        out[l] = json.loads(p.read_text(encoding="utf-8"))
for src2 in (ROOT / "tr1.txt", ROOT / "tr2.txt"):   # kk<TAB>ru<TAB>en (tr1 — беттер, tr2 — Python жағы)
    if not src2.exists():
        continue
    for line in src2.read_text(encoding="utf-8").splitlines():
        if line.strip():
            kk, ru, en = line.split("\t")
            out["ru"][kk], out["en"][kk] = ru, en
for l, d in out.items():
    (ROOT / f"{l}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    miss = [k for k in keys if k not in d]
    print(l, len(d), "аударма, жоқ:", len(miss), miss[:20])

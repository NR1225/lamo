"""Токен аналитикасы («Токендер» бөлімі).

~/.claude/projects/**/*.jsonl транскрипттеріндегі usage өрістерінен есептейді.
Бір хабар бірнеше жазбаға бөлінеді (бір message.id) — әр id бір рет саналады.
Файлдар mtime бойынша кэштеледі, сондықтан тек өзгергендері қайта оқылады.

«Құнға шаққандағы токен» = input + 1.25·cache_write + 0.1·cache_read + 5·output —
Anthropic бағасындағы арақатынас (кэштен оқу ~10 есе арзан, шығыс ~5 есе қымбат).
Бұл нақты доллар емес, күндерді әділ салыстыруға арналған бір сан.
Беттегі негізгі сан — output токен: Claude Code терминалда жауап кезінде «↓ N tokens» деп көрсететін сан.
"""
import datetime as dt
import json
import re
import threading
from collections import defaultdict
from pathlib import Path

PROJECTS = Path.home() / ".claude" / "projects"
SYSTEM_START = "2026-12-03"   # автосақтау (session memory + ws) іске қосылған күн
WS_RE = re.compile(r'(^|[;&\s"])ws (start|step|done|log|block|next|resume|pause)\b')
W = {"in": 1, "cw": 1.25, "cr": 0.1, "out": 5}

_cache = {}   # path -> (mtime, stats)
_lock = threading.Lock()


def weighted(c):
    return sum(c.get(k, 0) * w for k, w in W.items())


def _day(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date().isoformat()


def _parse(path, is_sub):
    msgs = {}
    title = None
    # ішкі агенттің файлы: <сессия>/subagents/agent-*.jsonl — шығынын ата-сессиясына жазамыз
    sid = path.parent.parent.name if is_sub else path.stem
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") == "ai-title":
                title = d.get("aiTitle") or d.get("title") or title
                continue
            if d.get("type") != "assistant" or not d.get("timestamp"):
                continue
            m = d.get("message") or {}
            mid = m.get("id") or id(d)
            g = msgs.get(mid)
            if g is None:
                u = m.get("usage") or {}
                lt = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone()
                g = msgs[mid] = {"day": lt.date().isoformat(), "hour": lt.hour, "tools": [],
                                 "in": u.get("input_tokens", 0), "cw": u.get("cache_creation_input_tokens", 0),
                                 "cr": u.get("cache_read_input_tokens", 0), "out": u.get("output_tokens", 0)}
                if not is_sub and not d.get("isSidechain") and d.get("sessionId"):
                    sid = d["sessionId"]
            for x in m.get("content") or []:
                if x.get("type") == "tool_use":
                    g["tools"].append(json.dumps(x.get("input") or {}, ensure_ascii=False))
    days = defaultdict(lambda: defaultdict(float))
    hours = defaultdict(lambda: defaultdict(float))   # күн -> сағат -> output
    for g in msgs.values():
        hours[g["day"]][g["hour"]] += g["out"]
        c = days[g["day"]]
        for k in W:
            c[k] += g[k]
        c["calls"] += 1
        if is_sub:
            c["sub_calls"] += 1
        hit = [t for t in g["tools"] if WS_RE.search(t)]
        if hit and len(hit) == len(g["tools"]):          # тек ws жазу үшін жасалған сұрау
            c["ws_calls"] += 1
            c["ws_weighted"] += weighted(g)
            c["ws_raw"] += g["in"] + g["cw"] + g["cr"] + g["out"]
            c["ws_out"] += g["out"]
    first = next(iter(msgs.values()), None)
    return {"sid": sid, "sub": is_sub, "title": title,
            "days": {k: dict(v) for k, v in days.items()},
            "hours": {k: dict(v) for k, v in hours.items()},
            "first_ctx": (first["in"] + first["cw"] + first["cr"]) if first else 0,
            "first_day": first["day"] if first else None}


def _all():
    files = list(PROJECTS.glob("*/*.jsonl")) + list(PROJECTS.glob("**/subagents/*.jsonl"))
    out = []
    with _lock:
        live = set()
        for f in files:
            key = str(f)
            live.add(key)
            try:
                mt = f.stat().st_mtime
            except OSError:
                continue
            hit = _cache.get(key)
            if not hit or hit[0] != mt:
                try:
                    hit = _cache[key] = (mt, _parse(f, "subagents" in f.parts))
                except Exception:
                    continue
            out.append(hit[1])
        for k in list(_cache):
            if k not in live:
                del _cache[k]
    return out


def report(days_back=30, titles=None, projects=None):
    """titles/projects: {session_id: ...} — серверден (сессия атауы мен жобасы)."""
    stats = _all()
    today = dt.date.today()
    tkey = today.isoformat()
    keys = [(today - dt.timedelta(days=i)).isoformat() for i in range(days_back - 1, -1, -1)]
    k7 = set(keys[-7:])
    daily = {k: defaultdict(float) for k in keys}
    sess_days = defaultdict(set)
    per = {"today": defaultdict(lambda: defaultdict(float)), "7": defaultdict(lambda: defaultdict(float)),
           "30": defaultdict(lambda: defaultdict(float))}
    names = {}
    hours = [0.0] * 24
    for s in stats:
        if not s["sub"] and s["title"]:
            names[s["sid"]] = s["title"]
        for h, v in (s.get("hours") or {}).get(tkey, {}).items():
            hours[int(h)] += v
        for day, c in s["days"].items():
            if day not in daily:
                continue
            for k, v in c.items():
                daily[day][k] += v
            if not s["sub"]:
                sess_days[day].add(s["sid"])
            for period, ok in (("today", day == tkey), ("7", day in k7), ("30", True)):
                if ok:
                    p = per[period][s["sid"]]
                    for k, v in c.items():
                        p[k] += v
    rows = []
    for k in keys:
        c = daily[k]
        rows.append({"day": k, "sessions": len(sess_days[k]), "calls": int(c["calls"]),
                     "sub_calls": int(c["sub_calls"]), "in": int(c["in"]), "cw": int(c["cw"]),
                     "cr": int(c["cr"]), "out": int(c["out"]), "raw": int(c["in"] + c["cw"] + c["cr"] + c["out"]),
                     "weighted": round(weighted(c)), "ws_calls": int(c["ws_calls"]),
                     "ws_weighted": round(c["ws_weighted"]), "ws_raw": int(c["ws_raw"]), "ws_out": int(c["ws_out"])})

    def sess_list(d):
        return sorted(({"id": sid, "title": (titles or {}).get(sid) or names.get(sid) or sid[:8],
                        "project": (projects or {}).get(sid) or "",
                        "calls": int(v["calls"]), "weighted": round(weighted(v)), "cr": int(v["cr"]),
                        "raw": int(v["in"] + v["cw"] + v["cr"] + v["out"]), "out": int(v["out"]), "sub_calls": int(v["sub_calls"])}
                       for sid, v in d.items()), key=lambda x: -x["out"])
    periods = {k: sess_list(v) for k, v in per.items()}

    def by_project(lst):
        agg = defaultdict(lambda: {"out": 0, "raw": 0, "sessions": 0})
        for x in lst:
            a = agg[x["project"] or "басқа"]
            a["out"] += x["out"]
            a["raw"] += x["raw"]
            a["sessions"] += 1
        return sorted(({"project": k, **v} for k, v in agg.items()), key=lambda x: -x["out"])
    firsts = [(s["first_day"], s["first_ctx"]) for s in stats if not s["sub"] and s["first_day"]]

    def med(a):
        a = sorted(a)
        return a[len(a) // 2] if a else 0
    return {"days": rows, "today_sessions": periods["today"][:12], "system_start": SYSTEM_START,
            "sessions": {k: v[:40] for k, v in periods.items()},
            "projects": {k: by_project(v) for k, v in periods.items()},
            "hours": [int(x) for x in hours],
            "first_ctx_before": med([c for d, c in firsts if d < SYSTEM_START]),
            "first_ctx_after": med([c for d, c in firsts if d >= SYSTEM_START]),
            "weights": W}

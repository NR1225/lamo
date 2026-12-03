"""Токен аналитикасы («Токендер» бөлімі).

~/.claude/projects/**/*.jsonl транскрипттеріндегі usage өрістерінен есептейді.
Бір хабар бірнеше жазбаға бөлінеді (бір message.id) — әр id бір рет саналады.
Файлдар mtime бойынша кэштеледі, сондықтан тек өзгергендері қайта оқылады.

«Құнға шаққандағы токен» = input + 1.25·cache_write + 0.1·cache_read + 5·output —
Anthropic бағасындағы арақатынас (кэштен оқу ~10 есе арзан, шығыс ~5 есе қымбат).
Бұл нақты доллар емес, күндерді әділ салыстыруға арналған бір сан.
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
                g = msgs[mid] = {"day": _day(d["timestamp"]), "tools": [],
                                 "in": u.get("input_tokens", 0), "cw": u.get("cache_creation_input_tokens", 0),
                                 "cr": u.get("cache_read_input_tokens", 0), "out": u.get("output_tokens", 0)}
                if not is_sub and not d.get("isSidechain") and d.get("sessionId"):
                    sid = d["sessionId"]
            for x in m.get("content") or []:
                if x.get("type") == "tool_use":
                    g["tools"].append(json.dumps(x.get("input") or {}, ensure_ascii=False))
    days = defaultdict(lambda: defaultdict(float))
    for g in msgs.values():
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
    first = next(iter(msgs.values()), None)
    return {"sid": sid, "sub": is_sub, "title": title,
            "days": {k: dict(v) for k, v in days.items()},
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


def report(days_back=30, titles=None):
    stats = _all()
    today = dt.date.today()
    keys = [(today - dt.timedelta(days=i)).isoformat() for i in range(days_back - 1, -1, -1)]
    daily = {k: defaultdict(float) for k in keys}
    sess_days = defaultdict(set)
    per_sess = defaultdict(lambda: defaultdict(float))
    for s in stats:
        for day, c in s["days"].items():
            if day in daily:
                for k, v in c.items():
                    daily[day][k] += v
                if not s["sub"]:
                    sess_days[day].add(s["sid"])
            if day == today.isoformat():
                p = per_sess[s["sid"]]
                for k, v in c.items():
                    p[k] += v
                if not s["sub"] and s["title"]:
                    p["title"] = s["title"]
    rows = []
    for k in keys:
        c = daily[k]
        rows.append({"day": k, "sessions": len(sess_days[k]), "calls": int(c["calls"]),
                     "sub_calls": int(c["sub_calls"]), "in": int(c["in"]), "cw": int(c["cw"]),
                     "cr": int(c["cr"]), "out": int(c["out"]), "raw": int(c["in"] + c["cw"] + c["cr"] + c["out"]),
                     "weighted": round(weighted(c)), "ws_calls": int(c["ws_calls"]),
                     "ws_weighted": round(c["ws_weighted"])})
    sessions = sorted(({"id": sid, "title": (titles or {}).get(sid) or v.get("title") or sid[:8],
                        "calls": int(v["calls"]), "weighted": round(weighted(v)),
                        "raw": int(v["in"] + v["cw"] + v["cr"] + v["out"]), "sub_calls": int(v["sub_calls"])}
                       for sid, v in per_sess.items()), key=lambda x: -x["weighted"])
    firsts = [(s["first_day"], s["first_ctx"]) for s in stats if not s["sub"] and s["first_day"]]

    def med(a):
        a = sorted(a)
        return a[len(a) // 2] if a else 0
    return {"days": rows, "today_sessions": sessions[:12], "system_start": SYSTEM_START,
            "first_ctx_before": med([c for d, c in firsts if d < SYSTEM_START]),
            "first_ctx_after": med([c for d, c in firsts if d >= SYSTEM_START]),
            "weights": W}

"""Басқа AI құралдарының сессияларын оқу: Codex және Cursor.

Әр сессия Claude сессиясымен бірдей пішінде қайтарылады (server.Store және lamo CLI қолданады):
  session_id, ai, title, cwd, start, end, finished, turns, prompts[{time,text}], files, last_reply, transcript, mtime
Тек stdlib. Тек оқиды — ешқандай файлға жазбайды.

Codex:  $CODEX_HOME/sessions/**/rollout-*.jsonl  (әдепкі ~/.codex)
Cursor: %APPDATA%/Cursor/User/globalStorage/state.vscdb  (cursorDiskKV: composerData:<id>, bubbleId:<id>:<bubble>)
"""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

AIS = {"claude": "Claude", "codex": "Codex", "cursor": "Cursor"}


def _clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def _iso_ms(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return None


# ---------------------------------------------------------------- Codex

def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _codex_text(content):
    if isinstance(content, str):
        return content
    out = []
    for x in content or []:
        if isinstance(x, dict) and x.get("type") in ("input_text", "output_text", "text"):
            out.append(x.get("text") or "")
    return "\n".join(out)


def _codex_injected(text):
    t = (text or "").lstrip()
    return t.startswith("<environment_context") or t.startswith("<user_instructions") or t.startswith("# AGENTS.md")


def _codex_items(path):
    """Rollout файлын (жаңа және ескі пішімдер) біркелкі жазбалар тізбегіне айналдырады."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            ts = d.get("timestamp")
            if "payload" in d and isinstance(d.get("payload"), dict):
                yield d.get("type"), d["payload"], ts
            elif d.get("type") in ("message", "function_call", "function_call_output", "local_shell_call",
                                   "custom_tool_call", "custom_tool_call_output", "reasoning"):
                yield "response_item", d, ts
            elif "instructions" in d and "id" in d:   # ескі пішімнің бірінші жолы
                yield "session_meta", d, d.get("timestamp")


def _codex_call_summary(p):
    name = p.get("name") or p.get("type")
    args = p.get("arguments") or p.get("input") or p.get("action") or ""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            pass
    if isinstance(args, dict):
        cmd = args.get("command") or args.get("cmd")
        if isinstance(cmd, list):
            cmd = " ".join(str(c) for c in cmd)
        txt = cmd or args.get("path") or args.get("file_path") or json.dumps(args, ensure_ascii=False)
    else:
        txt = str(args)
    return name, _clip(str(txt).replace("\n", " ⏎ "), 300)


def codex_parse(path):
    info = {"session_id": None, "ai": "codex", "title": None, "cwd": None, "start": None, "end": None,
            "prompts": [], "files": [], "last_reply": "", "finished": True, "turns": 0}
    ev_prompts, rsp_prompts = [], []
    last_kind = None
    for kind, p, ts in _codex_items(path):
        if ts:
            info["start"] = info["start"] or ts
            info["end"] = ts
        if kind == "session_meta":
            info["session_id"] = info["session_id"] or p.get("id")
            info["cwd"] = info["cwd"] or p.get("cwd")
            info["start"] = p.get("timestamp") or info["start"]
        elif kind == "turn_context":
            info["cwd"] = info["cwd"] or p.get("cwd")
        elif kind == "event_msg":
            t = p.get("type")
            if t == "user_message" and (p.get("message") or "").strip() and not _codex_injected(p.get("message")):
                ev_prompts.append({"time": ts, "text": p["message"].strip()})
                last_kind = "user"
            elif t == "agent_message" and (p.get("message") or "").strip():
                info["last_reply"] = p["message"].strip()
                last_kind = "text"
        elif kind == "response_item":
            t = p.get("type")
            if t == "message":
                txt = _codex_text(p.get("content")).strip()
                if not txt:
                    continue
                if p.get("role") == "user" and not _codex_injected(txt):
                    rsp_prompts.append({"time": ts, "text": txt})
                    last_kind = "user"
                elif p.get("role") == "assistant":
                    info["last_reply"] = txt
                    last_kind = "text"
            elif t in ("function_call", "local_shell_call", "custom_tool_call"):
                last_kind = "tool"
                name, txt = _codex_call_summary(p)
                if name in ("apply_patch",) or "apply_patch" in txt:
                    for ln in str(p.get("input") or p.get("arguments") or "").splitlines():
                        for tag in ("*** Update File: ", "*** Add File: "):
                            if tag in ln:
                                fp = ln.split(tag, 1)[1].strip().strip('"\\,')
                                if fp and fp not in info["files"]:
                                    info["files"].append(fp)
    info["prompts"] = ev_prompts or rsp_prompts
    info["turns"] = len(info["prompts"])
    info["finished"] = last_kind == "text"
    if not info["session_id"]:   # rollout-2025-...-<uuid>.jsonl
        info["session_id"] = Path(path).stem[-36:]
    return info


def codex_conversation(path, limit=4000):
    items = []
    seen_user = False
    for kind, p, ts in _codex_items(path):
        if kind == "event_msg" and p.get("type") == "user_message":
            seen_user = True
    for kind, p, ts in _codex_items(path):
        if kind == "event_msg":
            t = p.get("type")
            if t == "user_message" and (p.get("message") or "").strip() and not _codex_injected(p["message"]):
                items.append({"k": "user", "time": ts, "text": p["message"].strip()})
        elif kind == "response_item":
            t = p.get("type")
            if t == "message":
                txt = _codex_text(p.get("content")).strip()
                if not txt:
                    continue
                if p.get("role") == "user" and not seen_user and not _codex_injected(txt):
                    items.append({"k": "user", "time": ts, "text": txt})
                elif p.get("role") == "assistant":
                    items.append({"k": "assistant", "time": ts, "text": txt})
            elif t in ("function_call", "local_shell_call", "custom_tool_call"):
                name, txt = _codex_call_summary(p)
                items.append({"k": "tool", "time": ts, "name": name, "text": txt})
            elif t in ("function_call_output", "custom_tool_call_output"):
                out = p.get("output")
                if isinstance(out, dict):
                    out = out.get("output") or json.dumps(out, ensure_ascii=False)
                elif isinstance(out, str):
                    try:
                        j = json.loads(out)
                        if isinstance(j, dict) and "output" in j:
                            out = j["output"]
                    except Exception:
                        pass
                out = str(out or "")
                items.append({"k": "result", "time": ts, "error": False,
                              "text": out if len(out) <= 4000 else out[:4000] + "\n… (қысқартылды)"})
    total = len(items)
    return {"items": items[-limit:], "total": total, "truncated": total > limit}


def codex_sessions(cache):
    """{id: entry}. cache — бұрынғы нәтиже (mtime өзгермесе қайта оқылмайды)."""
    root = codex_home() / "sessions"
    out = {}
    if not root.is_dir():
        return out
    by_file = {e.get("transcript"): e for e in cache.values() if e.get("ai") == "codex"}
    for f in root.rglob("rollout-*.jsonl"):
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        old = by_file.get(str(f))
        if old and old.get("mtime") == mtime:
            out[old["session_id"]] = old
            continue
        try:
            info = codex_parse(f)
        except Exception:
            continue
        if not info["prompts"]:
            continue
        info.update(transcript=str(f), mtime=mtime)
        out[info["session_id"]] = info
    return out


# ---------------------------------------------------------------- Cursor

def cursor_user_dir():
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / "Cursor" / "User"
    if os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
        return Path.home() / "Library" / "Application Support" / "Cursor" / "User"
    return Path.home() / ".config" / "Cursor" / "User"


def _ro(db):
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True, timeout=2)
    return con


def _uri_to_path(uri):
    from urllib.parse import unquote, urlparse
    if not uri:
        return None
    u = urlparse(uri)
    if u.scheme != "file":
        return None
    p = unquote(u.path)
    if len(p) > 2 and p[0] == "/" and p[2] == ":":
        p = p[1:]
    return str(Path(p))


def _cursor_workspaces():
    """composerId -> жоба папкасы (workspaceStorage/*/state.vscdb ішіндегі composer.composerData)."""
    m = {}
    root = cursor_user_dir() / "workspaceStorage"
    if not root.is_dir():
        return m
    for d in root.iterdir():
        try:
            ws = json.loads((d / "workspace.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        folder = _uri_to_path(ws.get("folder"))
        if not folder or not (d / "state.vscdb").exists():
            continue
        try:
            con = _ro(d / "state.vscdb")
            r = con.execute("select value from ItemTable where key='composer.composerData'").fetchone()
            con.close()
        except Exception:
            continue
        if not r:
            continue
        try:
            for c in json.loads(r[0]).get("allComposers", []):
                if c.get("composerId"):
                    m[c["composerId"]] = folder
        except Exception:
            pass
    return m


def _bubble(con, cid, bid):
    r = con.execute("select value from cursorDiskKV where key=?", (f"bubbleId:{cid}:{bid}",)).fetchone()
    if not r or not r[0]:
        return None
    try:
        return json.loads(r[0])
    except Exception:
        return None


def _cursor_headers(con, cid):
    r = con.execute("select value from cursorDiskKV where key=?", (f"composerData:{cid}",)).fetchone()
    if not r or not r[0]:
        return None, []
    d = json.loads(r[0])
    hs = d.get("fullConversationHeadersOnly")
    if not hs and d.get("conversation"):   # ескі пішім: бабблдар composerData ішінде
        return d, [dict(x, _inline=True) for x in d["conversation"]]
    return d, hs or []


def cursor_db():
    return cursor_user_dir() / "globalStorage" / "state.vscdb"


def cursor_sessions(cache):
    db = cursor_db()
    out = {}
    if not db.exists():
        return out
    old = {k: v for k, v in cache.items() if v.get("ai") == "cursor"}
    try:
        con = _ro(db)
        rows = con.execute(
            "select substr(key, 14), json_extract(value,'$.name'), json_extract(value,'$.createdAt'),"
            " json_extract(value,'$.lastUpdatedAt'), json_extract(value,'$.workspaceIdentifier.uri.fsPath'),"
            " json_extract(value,'$.status'), coalesce(json_array_length(json_extract(value,'$.fullConversationHeadersOnly')),"
            " json_array_length(json_extract(value,'$.conversation')), 0)"
            " from cursorDiskKV where key like 'composerData:%'").fetchall()
    except Exception:
        return out
    wsmap = None
    for cid, name, created, updated, fs, status, n in rows:
        if not n:
            continue
        stamp = f"{updated or created}:{n}"
        o = old.get(cid)
        if o and o.get("mtime") == stamp:
            out[cid] = o
            continue
        if wsmap is None:
            wsmap = _cursor_workspaces()
        try:
            info = _cursor_parse(con, cid)
        except Exception:
            continue
        if not info or not info["prompts"]:
            continue
        info.update(title=name or info.get("title"), cwd=fs or wsmap.get(cid),
                    start=_iso_ms(created) or info["start"], end=_iso_ms(updated or created) or info["end"],
                    transcript=f"cursor:{cid}", mtime=stamp)
        if status in ("generating",):
            info["finished"] = False
        out[cid] = info
    con.close()
    return out


def _cursor_iter(con, cid):
    """(kind, time, text, name) — user / assistant / tool."""
    d, hs = _cursor_headers(con, cid)
    for h in hs:
        b = h if h.get("_inline") else _bubble(con, cid, h.get("bubbleId"))
        if not b:
            continue
        ts = b.get("createdAt")
        if isinstance(ts, (int, float)):
            ts = _iso_ms(ts)
        txt = (b.get("text") or "").strip()
        if b.get("type") == 1:
            if txt:
                yield "user", ts, txt, None, b
        else:
            tf = b.get("toolFormerData")
            if isinstance(tf, dict) and tf.get("name"):
                yield "tool", ts, tf.get("rawArgs") or tf.get("params") or "", tf.get("name"), b
            if txt:
                yield "assistant", ts, txt, None, b


def _cursor_parse(con, cid):
    info = {"session_id": cid, "ai": "cursor", "title": None, "cwd": None, "start": None, "end": None,
            "prompts": [], "files": [], "last_reply": "", "finished": True, "turns": 0}
    last_kind = None
    for kind, ts, txt, name, b in _cursor_iter(con, cid):
        if ts:
            info["start"] = info["start"] or ts
            info["end"] = ts
        if kind == "user":
            info["prompts"].append({"time": ts, "text": txt})
            last_kind = "user"
        elif kind == "assistant":
            info["last_reply"] = txt
            last_kind = "text"
        else:
            last_kind = "tool"
            if name in ("edit_file", "search_replace", "write", "edit_file_v2", "apply_patch", "MultiEdit"):
                try:
                    a = json.loads(txt)
                    fp = a.get("target_file") or a.get("file_path") or a.get("relativeWorkspacePath")
                    if fp and fp not in info["files"]:
                        info["files"].append(fp)
                except Exception:
                    pass
    info["turns"] = len(info["prompts"])
    info["finished"] = last_kind == "text"
    return info


def cursor_conversation(cid, limit=4000):
    items = []
    con = _ro(cursor_db())
    try:
        for kind, ts, txt, name, b in _cursor_iter(con, cid):
            if kind == "tool":
                items.append({"k": "tool", "time": ts, "name": name, "text": _clip(str(txt).replace("\n", " ⏎ "), 300)})
            else:
                items.append({"k": kind, "time": ts, "text": txt})
    finally:
        con.close()
    total = len(items)
    return {"items": items[-limit:], "total": total, "truncated": total > limit}


# ---------------------------------------------------------------- жалпы

def other_sessions(cache):
    """Claude-тан басқа барлық AI сессиялары {id: entry}."""
    out = {}
    for fn in (codex_sessions, cursor_sessions):
        try:
            out.update(fn(cache))
        except Exception:
            pass
    return out


def conversation(e, limit=4000):
    if e.get("ai") == "codex":
        return codex_conversation(e["transcript"], limit)
    if e.get("ai") == "cursor":
        return cursor_conversation(e["session_id"], limit)
    return None


def resume_cmd(e, full=False):
    """Сессияны өз құралында жалғастыру командасы (Windows Terminal-да ашылады)."""
    if e.get("ai") == "codex":
        return ["codex", "resume", e["session_id"]]
    if e.get("ai") == "cursor":
        return ["cursor", e.get("cwd") or "."]
    return None

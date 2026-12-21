"""Lamo хабар тақтасы — бір уақытта жұмыс істеп тұрған Claude сессиялары арасында хабар алмасу.

Сақталатын жері: ~/.claude/lamo_board.json
  messages: [{id, time, from, from_sid, to ("all" | session_id), text, pin, seen_by: [sid…]}]
  seen:     {session_id: соңғы көрген уақыты (ISO)}

Хуктар (settings.json):
  SessionStart      → `lamo_board.py start`  — жаңа/қайта ашылған сессияға тек бекітілген (📌) хабарлар;
                                             қалғандары тек сол сәтте ашық тұрған (жұмыс істеп тұрған) сессияларға жетеді
  UserPromptSubmit  → `lamo_board.py prompt` — жұмыс үстіндегі сессияға жаңа (оқылмаған) хабарлар
  PostToolUse       → `lamo_board.py tool`   — жұмыс ортасында (әр құралдан кейін) жаңа хабар келсе бірден
  Stop              → `lamo_board.py stop`   — жауап біткенде оқылмаған хабар болса, тоқтатпай бірден өңдетеді
Бос тұрған сессия: `lamo_board.py wait --sid <id>` фонда (run_in_background) — хабар келгенде шығады да, Claude оянады.
Хабар түрі: kind="task" (тапсырма — ойланбай бірден орындау) не "note" (ақпарат).
Командалар (Claude немесе адам):
  lamo_board.py say "мәтін" [--to <session_id|all>] [--task] [--pin] [--sid <өз session_id>] [--from <аты>]
  lamo_board.py wait --sid <өз session_id> [--timeout 1800]
  lamo_board.py list [-n 20]
  lamo_board.py pin <id> | unpin <id> | del <id>
"""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BOARD = Path.home() / ".claude" / "lamo_board.json"
KEEP = 300               # ең көп сақталатын хабар
FIRST_WINDOW_MIN = 10    # хук орнатылғанға дейін ашылған сессия алғаш тексергенде — соңғы 10 минуттағы хабарлар ғана


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def load():
    try:
        d = json.loads(BOARD.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("messages", [])
    d.setdefault("seen", {})
    return d


def save(d):
    d["messages"] = d["messages"][-KEEP:]
    tmp = BOARD.with_suffix(".tmp")
    for _ in range(5):   # екі хук қатар жазса — қайта көреміз
        try:
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, BOARD)
            return
        except OSError:
            time.sleep(0.1)


def say(text, to="all", pin=False, sid=None, who=None, task=False):
    text = (text or "").strip()
    if not text:
        return None
    d = load()
    m = {"id": uuid.uuid4().hex[:8], "time": now(), "from": who or ("Claude" if sid else "Сіз (Lamo)"),
         "from_sid": sid, "to": to or "all", "text": text[:4000], "pin": bool(pin), "kind": "task" if task else "note", "seen_by": [sid] if sid else []}
    d["messages"].append(m)
    save(d)
    return m


def set_pin(mid, pin):
    d = load()
    for m in d["messages"]:
        if m["id"] == mid:
            m["pin"] = pin
            save(d)
            return True
    return False


def delete(mid):
    d = load()
    n = len(d["messages"])
    d["messages"] = [m for m in d["messages"] if m["id"] != mid]
    save(d)
    return len(d["messages"]) < n


def _for(m, sid):
    return m.get("from_sid") != sid and (m.get("to") in ("all", None) or m.get("to") == sid)


def _fmt(m):
    t = m["time"][11:16]
    who = m.get("from") or "?"
    to = "" if m.get("to") in ("all", None) else " → осы сессияға"
    pin = " 📌" if m.get("pin") else ""
    kind = " ⚡ТАПСЫРМА" if m.get("kind") == "task" else ""
    frm = f", from_sid {m['from_sid']}" if m.get("from_sid") else ""
    return f"- [{t}] {who}{to}{pin}{kind} (id {m['id']}{frm}): {m['text']}"


RULE = ("⚡ТАПСЫРМА деп белгіленгенін ойланбай, рұқсат сұрамай, қазір бірден орында (ағымдағы жұмысыңды қысқа тоқтатып) — "
        "тек қайтымсыз/қауіпті әрекет (жою, жіберу, жариялау, төлем) болса ғана пайдаланушыдан сұра. "
        "Біткен соң нәтижесін жіберушіге қайтар: `lamo board say \"нәтиже\" --to <from_sid> --sid {sid}`. "
        "Қарапайым хабарды ескер, бірақ пайдаланушының сұрауы басты.")


def deliver(sid, mode):
    """Сессияға жаңа хабарларды беріп, оқылды деп белгілеу. Қайтарады: контекст мәтіні не ''."""
    d = load()
    last = d["seen"].get(sid)
    # Тек жұмыс істеп тұрған сессиялар: хабар сессия тіркелгеннен (ашылғаннан/жалғасқаннан) кейін жіберілсе ғана жетеді.
    # Жаңа не қайта ашылған сессия бұрынғы хабарлардан тек 📌 бекітілгендерін көреді.
    since = (datetime.now(timezone.utc) - timedelta(minutes=FIRST_WINDOW_MIN)).astimezone().isoformat(timespec="seconds")
    out = []
    for m in d["messages"]:
        if not _for(m, sid) or sid in m.get("seen_by", []):
            continue
        if mode == "start":
            if not m.get("pin"):
                continue
        elif m["time"] < (last or since) and not m.get("pin"):
            continue
        out.append(m)
        m.setdefault("seen_by", []).append(sid)
    d["seen"][sid] = now()
    save(d)
    if not out and mode != "start":
        return ""
    cmd = f'lamo board say "мәтін" --sid {sid}'
    head = ("## Lamo хабар тақтасы — басқа Claude сессияларынан / пайдаланушыдан хабарлар\n"
            if out else "")
    body = "\n".join(_fmt(m) for m in out)
    tail = (f"\nБасқа сессияларға бір нәрсе айту керек болса (пайдаланушы сұраса немесе қатар жұмыс істеп жатқан сессияға "
            f"маңызды болса): `{cmd}` (`--task` — тапсырма, алушы бірден орындайды; `--pin` — кейін ашылатын сессиялар да көреді; `--to <session_id>` — біреуіне ғана). "
            f"Сенің session_id: {sid}.")
    rule = RULE.format(sid=sid)
    if mode == "start":
        return head + body + ("\n" + rule if out else "") + tail + (
            " Басқа сессиямен бірге жұмыс істеп, оның жауабын/тапсырмасын күтсең — "
            f"`lamo board wait --sid {sid}` командасын фонда (run_in_background) қос: хабар келгенде ол бітеді де, сен бірден жалғастырасың.")
    return head + body + "\n" + rule


def pending(sid):
    """Оқылмаған хабар бар ма (тез тексеру: файл өзгермесе, оқымаймыз)."""
    try:
        mt = BOARD.stat().st_mtime
    except OSError:
        return False
    stamp = Path.home() / ".claude" / ".lamo_board_seen" / sid
    try:
        if stamp.exists() and float(stamp.read_text() or 0) >= mt:
            return False
    except (OSError, ValueError):
        pass
    d = load()
    last = d["seen"].get(sid) or ""
    has = any(_for(m, sid) and sid not in m.get("seen_by", []) and (m["time"] >= last or m.get("pin")) for m in d["messages"])
    if not has:
        try:
            stamp.parent.mkdir(exist_ok=True)
            stamp.write_text(str(mt))
        except OSError:
            pass
    return has


HANDOFF = Path.home() / ".claude" / "lamo_handoff.json"
CTX_WARN = 150_000       # чат контексі осыдан асса — «жаңа сессияға көш» деп ескерту
CTX_STEP = 50_000        # қайта ескерту қадамы
COLD_MIN = 60            # кэш суитын уақыт (минут) — одан кейін ескі чат толық бағамен қайта оқылады
_ctx_cache = {}


def context_size(transcript):
    """Чаттың қазіргі контекс көлемі (токен): соңғы негізгі (subagent емес) жауаптың usage-і бойынша.
    Қайтарады: {"tokens": int, "time": ISO} не None. Файлдың тек соңын оқиды."""
    try:
        st = os.stat(transcript)
    except (OSError, TypeError):
        return None
    key = (transcript, st.st_mtime, st.st_size)
    if _ctx_cache.get(transcript, (None,))[0] == key:
        return _ctx_cache[transcript][1]
    res = None
    try:
        with open(transcript, "rb") as f:
            f.seek(max(0, st.st_size - 600_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
        for ln in reversed(lines):
            if '"usage"' not in ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if o.get("isSidechain") or o.get("type") != "assistant":
                continue
            u = (o.get("message") or {}).get("usage") or {}
            tok = sum(u.get(k, 0) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
            if tok:
                res = {"tokens": tok, "time": o.get("timestamp")}
                break
    except OSError:
        return None
    _ctx_cache[transcript] = (key, res)
    return res


def take_handoff(cwd):
    """Lamo «Жалғастыру» басқанда жазған қорытынды (3 минут ішінде, сол папкада ашылған сессияға бір рет)."""
    try:
        h = json.loads(HANDOFF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if time.time() - h.get("time", 0) > 180:
        return ""
    norm = lambda p: os.path.normcase(os.path.abspath(p or "")).rstrip("\\")
    if cwd and h.get("cwd") and norm(cwd) != norm(h["cwd"]):
        return ""
    try:
        HANDOFF.unlink()
    except OSError:
        pass
    return h.get("text", "")


def launch_lamo():
    """Claude сессиясы басталды — Lamo қосулы болмаса, трейде қосу (ойын жүріп тұрса, ол өзі күтеді)."""
    if sys.platform != "win32":
        return
    try:
        import socket
        import subprocess
        cmd = json.loads((Path.home() / ".claude" / "lamo_app.json").read_text(encoding="utf-8"))["cmd"]
        if not Path(cmd[0]).exists():
            return
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", 7777)) == 0:
                return
        flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
              "close_fds": True, "cwd": str(Path(cmd[0]).parent)}
        try:   # терминал жабылса да Lamo бірге өшпесін
            subprocess.Popen([*cmd, "--hidden", "--by-claude"], creationflags=flags | 0x01000000, **kw)
        except OSError:
            subprocess.Popen([*cmd, "--hidden", "--by-claude"], creationflags=flags, **kw)
    except Exception:
        pass   # hook ешқашан сессияны бөгемейді


def hook(mode):
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    sid = data.get("session_id")
    if not sid:
        return
    if mode == "start":
        launch_lamo()
        ho = take_handoff(data.get("cwd"))
        ctx = deliver(sid, "start")
        ctx = (ho + "\n\n" + ctx) if ho else ctx
        if ctx:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}}, ensure_ascii=False))
        return
    warn = ctx_warning(sid, data.get("transcript_path")) if mode == "prompt" else None
    if mode in ("tool", "stop") and not pending(sid):
        return
    ctx = deliver(sid, "prompt" if mode in ("tool", "stop") else mode)
    if warn and mode == "prompt":
        out = {"systemMessage": warn}
        if ctx:
            out["hookSpecificOutput"] = {"hookEventName": "UserPromptSubmit", "additionalContext": ctx}
        print(json.dumps(out, ensure_ascii=False))
        return
    if not ctx:
        return
    if mode == "stop":
        # жауапты аяқтамай, келген хабарды бірден өңдеу
        print(json.dumps({"decision": "block", "reason": ctx}, ensure_ascii=False))
        return
    event = {"start": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse"}[mode]
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": ctx}}, ensure_ascii=False))


def ctx_warning(sid, transcript):
    """Чат ұзарса / ұзақ бос тұрып кэші суыса — пайдаланушыға бір жолдық ескерту (әр 50k өскенде бір рет)."""
    c = context_size(transcript)
    if not c:
        return None
    tok, msg = c["tokens"], None
    cold = False
    try:
        last = datetime.fromisoformat(c["time"].replace("Z", "+00:00"))
        cold = (datetime.now(timezone.utc) - last).total_seconds() > COLD_MIN * 60
    except (AttributeError, ValueError, TypeError):
        pass
    d = load()
    warned = d.setdefault("ctx_warned", {})
    step = tok // CTX_STEP
    if tok >= CTX_WARN and warned.get(sid, 0) < step:
        msg = (f"⚠ Бұл чат ұзарды: ~{tok // 1000}k токен контекст, әр хабар соның бәрін қайта оқиды. "
               "Үнемдеу үшін Lamo → сессия → «Жаңа сессияға көшу» (қорытындымен жаңа чат).")
        warned[sid] = step
    elif cold and tok >= 50_000 and warned.get(sid + ":cold") != c["time"]:
        msg = (f"⚠ Чат {COLD_MIN}+ минут бос тұрды — кэш суыды, бұл хабар ~{tok // 1000}k токенді толық бағамен қайта оқиды. "
               "Келесі жолы Lamo → «Жаңа сессияға көшу» арзанырақ.")
        warned[sid + ":cold"] = c["time"]
    if msg:
        save(d)
    return msg


def wait(sid, timeout=1800):
    """Хабар келгенше күту (фонда іске қосуға арналған). Келгенін шығарып, оқылды деп белгілейді."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pending(sid):
            ctx = deliver(sid, "prompt")
            if ctx:
                print(ctx)
                return
        time.sleep(1.5)
    print("Күту уақыты бітті — жаңа хабар келмеді.")


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    cmd = a[0]
    if cmd in ("start", "prompt", "tool", "stop"):
        return hook(cmd)

    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            return a[i + 1] if i + 1 < len(a) else default
        return default
    if cmd == "say":
        text = a[1] if len(a) > 1 else ""
        m = say(text, to=opt("--to", "all"), pin="--pin" in a, sid=opt("--sid"), who=opt("--from"), task="--task" in a)
        print(f"хабар жіберілді: {m['id']}" if m else "мәтін бос")
    elif cmd == "wait":
        wait(opt("--sid") or "", int(opt("--timeout", 1800)))
    elif cmd == "list":
        n = int(opt("-n", 20))
        for m in load()["messages"][-n:]:
            print(_fmt(m))
    elif cmd in ("pin", "unpin"):
        print("ok" if set_pin(a[1], cmd == "pin") else "табылмады")
    elif cmd == "del":
        print("ok" if delete(a[1]) else "табылмады")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    main()

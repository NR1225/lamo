"""lamo — терминалдан Lamo: AI-лар бір-бірінің сессияларын оқиды (Claude ↔ Codex ↔ Cursor).

  lamo list [-a claude|codex|cursor] [-q сөз] [-n 20] [--json]   соңғы сессиялар
  lamo show <id> [--full] [--json]                             бір сессия: мақсаты, соңғы сұраулар, файлдар, соңғы жауап
  lamo find <сөз...> [-n 30] [--fresh]                          файл/папка іздеу (индекс, find-тан әлдеқайда жылдам)
  lamo map [--build]                                           ноутбук картасы (~/КАРТА.md): жобалар, құжаттар, Downloads
  lamo tidy [--apply]                                          Downloads реттеу жоспары (--apply — орындау)
  lamo ws ...                                                  жұмыс жағдайы (work_state.py)
  lamo board ...                                               хабар тақтасы (lamo_board.py)
  lamo hook <аты> [режим]                                      ~/.claude/hooks/<аты>.py (Claude Code hook-тары үшін)
  lamo setup                                                   осы компьютерге орнату/жөндеу (hook-тар, ws, нұсқаулар)

Lamo қосылмаса да жұмыс істейді: деректерді дискіден өзі оқиды. Тек оқиды, ештеңе жібермейді.
"""
import importlib.util
import json
import runpy
import sys
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HOOKS = Path.home() / ".claude" / "hooks"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _utf8():
    for st in ("stdout", "stderr"):
        s = getattr(sys, st)
        if s is not None and hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _store():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    server = _load("server", HERE / "server.py")
    server.store.refresh()
    return server


def _local(iso):
    from datetime import datetime
    if not iso:
        return "—"
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso[:16]


def _clip(s, n):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def cmd_list(args):
    ai = q = None
    n, as_json = 20, False
    it = iter(args)
    for a in it:
        if a in ("-a", "--ai"):
            ai = next(it, None)
        elif a in ("-q", "--query"):
            q = (next(it, "") or "").lower()
        elif a == "-n":
            n = int(next(it, 20))
        elif a == "--json":
            as_json = True
        else:
            q = ((q or "") + " " + a.lower()).strip()
    server = _store()
    rows = server.store.summaries()
    if ai:
        rows = [r for r in rows if r["ai"] == ai.lower()]
    if q:
        rows = [r for r in rows if all(w in r["search"] for w in q.split())]
    rows = rows[:n]
    if as_json:
        print(json.dumps([{k: r[k] for k in ("id", "ai", "title", "project", "cwd", "start", "end", "finished", "turns")}
                          for r in rows], ensure_ascii=False, indent=1))
        return 0
    if not rows:
        print("Сессия табылмады.")
        return 0
    for r in rows:
        st = "✓" if r["finished"] else "…"
        print(f"{r['id'][:8]}  {_local(r['end'])}  {r['ai']:<6} {st} {_clip(r['title'], 60)}"
              + (f"  [{r['project']}]" if r.get("project") else ""))
    print(f"\nТолығы: lamo show <id>   (барлығы {len(server.store.sessions)} сессия)")
    return 0


def _find(server, prefix):
    hits = [e for sid, e in server.store.sessions.items() if sid.startswith(prefix)]
    return hits[0] if len(hits) == 1 else (None if not hits else hits)


def cmd_show(args):
    if not args:
        print("lamo show <id>")
        return 2
    full, as_json = "--full" in args, "--json" in args
    prefix = next(a for a in args if not a.startswith("--"))
    server = _store()
    e = _find(server, prefix)
    if isinstance(e, list):
        print("Бірнеше сессия сәйкес келді, ұзынырақ id жаз: " + ", ".join(x["session_id"] for x in e[:8]))
        return 2
    if not e:
        print("Табылмады:", prefix)
        return 1
    if as_json:
        out = {k: v for k, v in e.items() if k not in ("touched",)}
        if full:
            out["conversation"] = _conv(server, e)["items"]
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    AI = server.agents.AIS.get(e.get("ai") or "claude", "AI")
    print(f"# {e.get('title') or 'сессия'}")
    print(f"{AI} · {e['session_id']} · {_local(e.get('start'))} → {_local(e.get('end'))} · "
          f"{'аяқталған' if e.get('finished') else 'ортада үзілген'}")
    if e.get("cwd"):
        print("Папка:", e["cwd"])
    if full:
        for i in _conv(server, e)["items"]:
            who = {"user": "Пайдаланушы", "assistant": AI, "tool": "құрал", "result": "нәтиже"}[i["k"]]
            body = i["text"] if i["k"] in ("user", "assistant") else _clip(i["text"], 300)
            print(f"\n[{_local(i.get('time'))}] {who}{' ' + i['name'] if i.get('name') else ''}:\n{body}")
        return 0
    ps = [p["text"] for p in e.get("prompts") or []]
    if ps:
        print("\n## Мақсаты (бірінші сұрау)\n" + _clip(ps[0], 800))
        if len(ps) > 1:
            print("\n## Соңғы сұраулар")
            for p in ps[-5:]:
                if p != ps[0]:
                    print("- " + _clip(p, 300))
    if e.get("files"):
        print("\n## Өзгерген файлдар\n" + "\n".join("- " + f for f in e["files"][:30]))
    if e.get("last_reply"):
        print(f"\n## {AI}-дың соңғы жауабы\n" + e["last_reply"][:3000])
    print(f"\nТолық әңгіме: lamo show {e['session_id'][:8]} --full")
    return 0


def _conv(server, e):
    c = server.agents.conversation(e)
    return c if c is not None else server.conversation(e["transcript"])


def _org():
    return _load("organize", HERE / "organize.py")


def cmd_find(args):
    n, fresh, words = 30, False, []
    it = iter(args)
    for a in it:
        if a == "-n":
            n = int(next(it, 30))
        elif a == "--fresh":
            fresh = True
        else:
            words.append(a)
    if not words:
        print("lamo find <сөз...>")
        return 2
    res = _org().find(" ".join(words), n, max_age=0 if fresh else 600)
    for r in res:
        print(("📁 " if r["dir"] else "   ") + r["path"])
    if not res:
        print("табылмады (индексте жоқ болса: lamo find --fresh ...)")
    return 0


def cmd_map(args):
    o = _org()
    if "--build" in args or not o.MAP.exists():
        o.build_map()
    print(o.read_map()["text"])
    return 0


def cmd_tidy(args):
    o = _org()
    p = o.plan()
    items = [i for i in p["items"] if i["cat"] and not i["secret"] and not i["fresh"]]
    for i in p["items"]:
        tag = "🔒 құпия, қолмен" if i["secret"] else "⏳ жаңа" if i["fresh"] else (i["cat"] or "? санаты жоқ")
        print(f"{tag:28} {i['name']}")
    if not p["items"]:
        print("Downloads таза.")
    if "--apply" in args and items:
        r = o.apply([{"path": i["path"], "cat": i["cat"]} for i in items], source="lamo tidy")
        print(f"жылжытылды: {r['moved']}, қате: {len(r['errors'])}")
    return 0


def run_hook(name, rest):
    name = {"obsidian_sync": "notes_sync"}.get(name, name)  # ескі атау
    path = HOOKS / f"{name}.py"
    if not path.exists():
        bundled = HERE / "hooks" / f"{name}.py"
        path = bundled if bundled.exists() else path
    if not path.exists():
        print(f"hook жоқ: {path}", file=sys.stderr)
        return 1
    sys.argv = [str(path), *rest]
    try:
        runpy.run_path(str(path), run_name="__main__")
    except SystemExit as ex:
        return ex.code if isinstance(ex.code, int) else (0 if ex.code is None else 1)
    return 0


def main(argv=None):
    _utf8()
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    c, rest = a[0], a[1:]
    if c == "list":
        return cmd_list(rest)
    if c == "show":
        return cmd_show(rest)
    if c == "find":
        return cmd_find(rest)
    if c == "map":
        return cmd_map(rest)
    if c == "tidy":
        return cmd_tidy(rest)
    if c == "ws":
        return run_hook("work_state", rest)
    if c == "board":
        return run_hook("lamo_board", rest)
    if c == "hook" and rest:
        return run_hook(rest[0], rest[1:])
    if c == "setup":
        setup = _load("lamo_setup", HERE / "lamo_setup.py")
        for line in setup.ensure(force="--force" in rest):
            print(line)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())

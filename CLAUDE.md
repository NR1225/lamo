# Lamo (Claude Sessions)

## Порт — іздеме, осы:
- **http://127.0.0.1:7777** (`server.py` → `PORT = 7777`). Басқа порт жоқ.
- Беттер: `/` (Басты/Сессиялар), `/tokens`, `/monitor`, `/disk`, `/files` (Файлдар), `/notes` (Жазбалар — Obsidian орнына, `notes.py`, папка: `C:\Users\nurda\Lamo\Жазбалар`)
- Жазбалар API: `/api/notes/{tree,read,search,backlinks,tags,file}` (GET), `/api/notes/{write,create,daily,mkdir,rename,delete,upload}` (POST)
- API: `/api/sessions`, `/api/tasks`, `/api/tokens`, `/api/stats`, `/api/task-status`,
  `/api/kill`, `/api/refresh`, `/api/resume`, `/api/open-note`, `/api/open-folder`,
  `/api/disk/{drives,status,ls?path=,big,caches,programs}` (GET), `/api/disk/{scan,delete,clean,empty-bin,uninstall,open}` (POST, `disk.py`)
- Диск индексі тұрақты: `%LOCALAPPDATA%\Lamo\disk_index.json.gz` (+ `programs.json` — бағдарлама ↔ папкалар байланысы).
  `disk.init()` (сервер қосылғанда): индекс бар → жүктейді (~1 с); жоқ (жаңа компьютер) → жүйелік дискіні өзі бір рет сканерлейді.
  `_watch` әр 60 с тізілімді тексереді: тек жаңа/жаңартылған бағдарламаның папкалары `scanner.refresh()` арқылы қайта саналады, жойылғаны алынады.
  Толық қайта сканер — тек «Толық қайта сканерлеу» батырмасы. Жазбалар жолы: `LAMO_VAULT` env немесе `~/Lamo/Жазбалар` (`_default_vault()`: ескі `~/Obsidian/Projects` көшірілмесе — сол; `lamo_setup.ensure_vault` бір рет көшіреді).
- Жою әрекеттері: `disk.delete` → Себетке (қорғалған жолдар `disk.protected`), `disk.clean` → кэш біржола, `monitor.kill` → `PROTECTED` процестерге тимейді
- Хабар тақтасы: `/api/board` (GET), `/api/board/{say,share,pin,del}` (POST) → `~/.claude/hooks/lamo_board.py` (`~/.claude/lamo_board.json`).
  Хуктар: SessionStart `start`, UserPromptSubmit `prompt`, PostToolUse `tool`, Stop `stop` (⚡ тапсырманы бірден өңдетеді); бос сессия — `lamo_board.py wait --sid <id>` фонда.
- Жалғастыру (`/api/resume`): әдепкі — жаңа сессия + `brief(e)` қорытындысы (`~/.claude/lamo_handoff.json` → SessionStart `lamo_board.py start` 3 мин ішінде береді), ескі чат жүктелмейді; `{full:true}` — `claude --resume`.
- POST сұраулары `X-Claude-Sessions: 1` заголовогын талап етеді; `Host` тексеріледі.

## Іске қосу / тексеру
- Сервер ғана: `python server.py` (немесе `start.vbs` — терезесіз)
- Десктоп: `pythonw desktop.py [monitor|tokens]` — 7777 бос емес болса, бар серверге қосылады
- Порт тексеру: `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:7777/`
- `server.py` өзгерсе — 7777-дегі ескі процесті өшіріп, қайта қос (әйтпесе ескі код жауап береді).
  Static (html/css/js) өзгерісі қайта қосуды керек етпейді.

## Жинау
- `build.cmd` → `Lamo.spec` → `dist/Lamo/Lamo.exe` + `lamoc.exe` + `dist/Lamo-portable.zip`

## Көп AI + портативті (2026-12-04)
- `agents.py` — Codex (`~/.codex/sessions/**/rollout-*.jsonl`, `CODEX_HOME`) және Cursor (`%APPDATA%/Cursor/User/globalStorage/state.vscdb`, тек оқу) сессиялары.
  Әр жазбада `ai`: claude|codex|cursor. Cursor кэші `mtime` = `lastUpdatedAt:бабблсаны`. Cursor CLI (`~/.cursor/chats`) әзірге жоқ.
- `lamo_cli.py` → `lamo list|show|ws|board|hook|setup` (AI-лар бір-бірінің сессиясын оқиды). Shim: `~/.local/bin/lamo.cmd`.
- `lamo_setup.py` — `desktop.py` іске қосылғанда `ensure()`: hook-тарды (жоқ болса) `_internal/hooks`-тан қояды, vault, settings.json hook-тары
  (бары өзгермейді), `ws.cmd`/`lamo.cmd` + PATH, `~/.claude/CLAUDE.md` және `~/.codex/AGENTS.md` ішінде `<!-- lamo:start -->` блогы.
- Hook-тардағы жол: `LAMO_VAULT` / `LAMO_CODE` env немесе `~/Lamo/Жазбалар`, `~/code`. SessionStart hook аты `notes_sync.py` (бұрын `obsidian_sync`; lamo_setup settings.json-ды өзі ауыстырады).
- Жинау: `Lamo.spec` → `dist/Lamo/{Lamo.exe, lamoc.exe}` + `dist/Lamo-portable.zip`. hook-тар `~/.claude/hooks`-тан бандлға көшеді.
- Тест порты: `LAMO_PORT=7778 python server.py --no-browser`.
- Real-time: `server.Live` әр 1 с mtime қолтаңбаларын тексереді (Claude jsonl, Codex, Cursor db+wal 3 с, ws state, board) →
  `store.refresh(others=...)` → `/api/events` (SSE: `{ver,kinds,ids}`); index.html `liveEvents()` тек өзгергенін жүктейді.
- `lamo.css` ішінде `prefers-reduced-motion` ережесі әдейі жоқ (Windows анимациясы өшік, бірақ пайдаланушы анимация қалайды).

## LAN тақта — басқа компьютер (Mac) (2026-12-07)
- `lan_relay.py` — тек хабар тақтасын желіге ашады: `0.0.0.0:7787`, `X-Lamo-Token` (`~/.claude/lamo_lan.json`). POST `/say /deliver /pending /list /ping` → `lamo_board.py`.
- Іске қосу: `start_lan.vbs` (терезесіз; автоқосу жоқ). `python lan_relay.py --info` — IP/порт/кілт.
- Файрвол: `Lamo LAN 7787` ережесі (LocalSubnet, админ керек). Mac пакеті: `dist/lamo-mac` (zip: `~/Downloads/06 Бағдарлама мен архив/lamo-mac.zip`) (`lamo` клиент, `install.sh`, `config.json`, `MAC_ORNATU.md`).
- Mac хуктары relay-ге сұрау жібереді; Windows өшік болса үнсіз өтеді. Windows IP өзгерсе — Mac-та `~/.lamo-lan/config.json` → `host`.

## Файлдар — реттеу, карта, іздеу (2026-12-08)
- `organize.py` (`server.load_org()`, сервер қосылғанда `start()` фон ағыны, әр 60 с):
  - **Реттеу**: `rules.roots` (әдепкі `~/Downloads`) түбіндегі элементтер → санат папкалары. Ереже `%LOCALAPPDATA%\Lamo\organize_rules.json`
    (`categories[{name,words,ext}]` ретімен: алдымен атындағы сөз, сосын кеңейтім; `fallback`; `secret_words` → жылжымайды).
    Тек root-тың тікелей элементі және белгілі санат қабылданады. Тарих `organize_history.json` (30) → `undo()` соңғысын қайтарады.
    `auto: true` → 10 мин тыныш тұрған файлдарды фонда өзі бөледі (папкаларды емес).
  - **Карта** `~/КАРТА.md`: `LAMO_CODE` жобалары (аты-префиксі бойынша топ, жоба жазбасының `path:` `> ` сипаттамасы, стек),
    Documents/Desktop/Videos/Music/Pictures, Downloads санаттары. `<!-- lamo:manual -->`-дан кейінгісі сақталады.
    Папкалар қолтаңбасы өзгерсе немесе реттеуден кейін қайта жасалады; тек уақыт өзгерсе файл қайта жазылмайды.
  - **Іздеу индексі** `files_index.json.gz`: пайдаланушы папкалары + code + vault, `SKIP_DIRS` (node_modules, .git, build…), тереңдік 7. 10 минуттан ескі болса `find()` қайта жасайды.
- API: `/api/files/{plan,map,rules,find?q=}` (GET), `/api/files/{apply,undo,auto,rules,map,reindex,open}` (POST).
- CLI: `lamo find <сөз...> [--fresh]`, `lamo map [--build]`, `lamo tidy [--apply]`.
- `lamo_setup`: CLAUDE/Codex блогында «алдымен КАРТА.md, сосын `lamo find`» ережесі; `~/.local/bin/{lamo,ws}` sh shim-дері (Git Bash `.cmd`-ті таппайды).

## Трей, Жобалар, Ctrl+K, жылдамдық (2026-12-08)
- `desktop.py`: жүйелік трей (`pystray`), терезені жабу = трейге кету (сервер жұмыс істей береді), «Шығу» тек трей мәзірінде.
  `--hidden` → тек трейде (Startup `Lamo.lnk` осымен). Екінші рет ашса → `POST /api/app/show {page}` бар терезені шығарады, жаңа процесс жоқ.
  pywebview: `hidden=True` қолданба (shown оқиғасы келмейді → show/load_url мәңгі күтеді), `on_top` ауыстыру тұйыққа әкеледі.
- Сервер: JSON > 32 КБ gzip-пен (`/api/sessions` 1.8 МБ → 0.3 МБ); `programs_cached()` — «Бағдарламалар» кэші (30 с, фонда жаңарады).
- `/projects` беті + `/api/projects` (`projects_list()`: code/ жобалары, жазба сипаттамасы, сессиялар, бітпеген ws тапсырмалары; 60 с кэш),
  `POST /api/projects/open {path, how: folder|code|claude}`.
- Ctrl+K (`nav.js` → `palette()`): әрекеттер + `/api/search?q=` (сессиялар, жобалар, жазбалар, файлдар). Жазбалар бетіндегі іздеу енді Ctrl+F.
  Хэштер: `/#s=<id>` — сессияны ашу, `/notes#new` — жаңа жазба, `/disk#progs`.
- Жазбалар беті ≤900px: ағаш (`#tpane`) сол жақтан шығатын панель, «☰ Тізім» (`#bTree`); сыртқы жаңартуда (`renderNote(true)`) view мен редактордың скроллы сақталады (`holdScroll`).

## Қашан қосулы тұрады — Claude және ойын (2026-12-14)
- `gamewatch.py`: Lamo тек Claude Code (CLI) ашық кезде қосулы. SessionStart hook-ы (`lamo_board.py` → `launch_lamo`) `Lamo.exe --hidden --by-claude` қосады
  (жолы `~/.claude/lamo_app.json`, оны Lamo.exe өзі жазады). Claude процесі 60 с болмаса және терезе трейде жасырын болса — өзі жабылады. Терезе ашық тұрса жабылмайды.
- Ойын (`cs2.exe`, `LAMO_GAMES` env) ашылса — жабылады, орнына ~40 МБ күтуші (`--hidden --after-game`) қалады; ойын біткенде Claude ашық болса ғана қайта қосылады.
- Ойын процесі ашылмайды (тек Toolhelp тізімі). Тест: `LAMO_PORT`, `LAMO_GAMES`, `LAMO_CLAUDE_EXE` env + жалған exe.
- Жасырын терезе `/api/stats?app=1` → `{"paused": true}` (`server.APP_HIDDEN`): бұрын ол процестерді тоқтаусыз санап, бір ядроның 30–70%-ын жейтін.

## Екі нұсқа: Lamo (жеңіл) және Lamo Pro (толық) (2026-12-21)
- Бір код. `server.LITE`: жиналғанда exe аты `LamoPro*` болмаса → жеңіл; көзден (`python server.py`) әдепкі Pro, `LAMO_LITE=1`/`--lite` → жеңіл, `LAMO_LITE=0`/`--pro` → Pro.
  `server.APP_NAME` = «Lamo» | «Lamo Pro» (терезе, трей). Жеңілде беттер: Басты, Сессиялар, Жобалар, Жүйе, Токендер, Жазбалар.
- Жеңілде: `/disk`, `/files` → 302 `/`; `/api/disk/*`, `/api/files/*` → 404 (тек `/api/files/open` `os.startfile`-мен); диск индексі, `organize.start()` (Downloads реттеу, КАРТА.md, файл индексі) қосылмайды; Ctrl+K файл іздемейді.
  `organize.py` бандлда қалады — `/projects` оның `_projects/_notes`-ын қолданады.
- Фронт: сервер `nav.js` басына `window.LAMO_LITE=true|false;` қосады → nav/Ctrl+K-дан Диск/Файлдар алынады, Pro-да логотипте «pro».
- Жинау: `build.cmd` (екеуі) | `build.cmd lamo` | `build.cmd pro` → `Lamo.spec`/`LamoPro.spec` → `dist/{Lamo,LamoPro}/` + `dist/{Lamo,LamoPro}-portable.zip`.
  `installer/*` (install.cmd, install.ps1, ORNATU.txt, LAMO.md — AI-ға анықтама, PROMPT.txt — Claude-қа қоятын дайын промпт) әр пакетке көшеді.
  `install.ps1` → `%LOCALAPPDATA%\Programs\<Lamo|LamoPro>`, жұмыс үстелі + Бастау белгішесі, іске қосады (қосулы Lamo/LamoPro-ны алдымен жабады). PS 5.1 үшін BOM-мен сақта.
- Орнатуда рұқсат: `~/.claude/lamo_consent.json` (`hooks`, `agents_md`, `commands`); жоқ болса жиналған exe бір рет MessageBox сұрайды (`lamo_setup.consent`).
- hook-тар репода `hooks/` (жұмыс нұсқасы `~/.claude/hooks`; build алдында `sync_hooks.cmd`). Құжат: README.md (en) / README.kk.md / README.ru.md, `installer/LAMO.md` (AI-ға, en).
- GitHub: https://github.com/NR1225/lamo (public, MIT), Release v1.0.0 — екі zip + `LamoSetup.exe`/`LamoProSetup.exe`. Жаңа нұсқа: `build.cmd` → `gh release create vX dist/*-portable.zip dist/*Setup.exe`.
- Бір файлдық орнатқыш: `Setup.spec` (+`installer_exe.py`, onefile, env `LAMO_SETUP_NAME`) `dist/<NAME>`-ді ішіне салады → уақытша папкада `install.ps1` жүреді. Lamo.exe жалғыз жұмыс істемейді (onedir, `_internal` + `lamoc.exe` керек).
- Осы компьютерде орнатылғаны: жеңіл Lamo, `%LOCALAPPDATA%\Programs\Lamo\Lamo.exe` (`lamo_app.json` соны көрсетеді).

## Интерфейс тілі kk/ru/en (2026-12-21)
- Код қазақша қалады. `static/i18n.js` (әр беттің `<head>`-інде) DOM мәтін түйіндерін, title/placeholder/aria-label, document.title, alert/confirm аударады:
  дәл сәйкестік → `{n}` үлгі → белгі (⚠▲●…) + мәтін → ` · `/`: ` бөліктері → жеке сөздер. Толық аударылмаса — тимейді (пайдаланушы мәтіні бүлінбейді).
  Өткізіледі: textarea/input мәні, `.md`, pre, code, contenteditable, `[data-noi18n]`.
- Сервер `/i18n.js` алдына `window.LAMO_LANG` + `LAMO_DICT` (`i18n/<lang>.json`) қосады; тіл `STORE/lang.json` (`GET/POST /api/lang`). Ауыстырғыш — nav оң жақ жоғарғы бұрышы (ҚАЗ/РУС/ENG), басқанда бет қайта жүктеледі.
- Жаңа мәтін қосылса: `python tools/i18n_extract.py` → `i18n/kk_keys.json`; аударма `i18n/tr1.txt` (N=кілт реті) немесе `i18n/tr2.txt` (kk⇥ru⇥en, Python жағының мәтіні) → `python tools/i18n_build.py` → ru.json/en.json. tr1 нөмірлері kk_keys ретіне байланған — extract-тан кейін жаңа жолдарды tr2-ге жаз.
- Әзірге аударылмаған: desktop.py трей мәзірі, lamo_setup MessageBox, server.py Claude-қа жазатын қорытынды (ол әдейі қазақша).

/* Lamo — барлық беттегі ортақ навигация: <nav class="nav" id="nav"></nav> дан кейін қосылады.
   Alt+1…7 — бетке ауысу (Жүйе мен Токендерде жай 1…5 те болады), Esc — Басты бетке. F1 / ? — пернелер анықтамасы. */
(() => {
const PAGES = [['home', 'Басты', '/#home'], ['sessions', 'Сессиялар', '/#sessions'], ['projects', 'Жобалар', '/projects'], ['monitor', 'Жүйе', '/monitor'], ['tokens', 'Токендер', '/tokens'], ['disk', 'Диск', '/disk'], ['files', 'Файлдар', '/files'], ['notes', 'Жазбалар', '/notes']]
  .filter(([k]) => !(window.LAMO_LITE && (k === 'disk' || k === 'files')));
const onIndex = location.pathname === '/';
const nav = document.getElementById('nav');
const LANGS = [['kk', 'ҚАЗ', 'Қазақша'], ['ru', 'РУС', 'Русский'], ['en', 'ENG', 'English']];
const curLang = window.LAMO_LANG || 'kk';
nav.innerHTML = `<a class="brand" href="/#home">LAMO${window.LAMO_LITE === false ? ' <small>pro</small>' : ''}</a>
  <div class="pages">${PAGES.map(([k, l, h], i) => `<a data-k="${k}" href="${h}" title="${l}  ·  Alt+${i + 1}">${l}</a>`).join('')}</div>
  <div class="tail"><div class="clock"><b class="num"></b><span></span></div>
  <span class="lng" data-noi18n>${LANGS.map(([k, s, full]) => `<button data-lang="${k}" title="${full}" class="${k === curLang ? 'on' : ''}">${s}</button>`).join('')}</span></div>`;
const MON = ['қаңтар','ақпан','наурыз','сәуір','мамыр','маусым','шілде','тамыз','қыркүйек','қазан','қараша','желтоқсан'];
const WD = ['жексенбі','дүйсенбі','сейсенбі','сәрсенбі','бейсенбі','жұма','сенбі'];
function tick() {
  const d = new Date(), p = n => String(n).padStart(2, '0');
  nav.querySelector('.clock b').textContent = `${p(d.getHours())}:${p(d.getMinutes())}`;
  nav.querySelector('.clock span').textContent = `${d.getDate()} ${MON[d.getMonth()]}, ${WD[d.getDay()]}`;
}
tick(); setInterval(tick, 10000);
nav.querySelector('.lng').addEventListener('click', e => {
  const k = e.target.dataset?.lang;
  if (!k || k === curLang) return;
  fetch('/api/lang', { method: 'POST', headers: { 'X-Claude-Sessions': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ lang: k }) })
    .then(r => r.ok && location.reload());
});
function setActive(k) { nav.querySelectorAll('[data-k]').forEach(a => a.classList.toggle('on', a.dataset.k === k)); }
setActive(location.pathname === '/projects' ? 'projects' : location.pathname === '/monitor' ? 'monitor' : location.pathname === '/tokens' ? 'tokens' : location.pathname === '/disk' ? 'disk' : location.pathname === '/files' ? 'files' : location.pathname === '/notes' ? 'notes'
  : location.hash === '#sessions' ? 'sessions' : 'home');
document.addEventListener('keydown', e => {
  const typing = ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName);
  const n = +e.key;
  if (n >= 1 && n <= PAGES.length && (e.altKey || (!onIndex && !typing && !e.ctrlKey && !e.metaKey))) {
    e.preventDefault(); location.href = PAGES[n - 1][2]; return;
  }
  if (!onIndex && e.key === 'Escape') location.href = '/#home';
});
// айналғанда навигацияның астына сызық пен көлеңке
const stuck = () => nav.classList.toggle('stuck', (document.scrollingElement?.scrollTop || 0) > 4);
addEventListener('scroll', stuck, { passive: true }); stuck();

/* ---------- пернетақта / Tab ----------
   Тінтуірмен ғана басылатын div-тер Tab-қа қосылады (tabindex=0), Enter/Space — әрекет,
   ↑/↓ (немесе ←/→ көлденең топта), Home/End — топ ішінде жылжу. ? — пернелер анықтамасы. */
const KF = [
  // [таңдаушы, Enter-де басылатын ішкі элемент (жоқ болса өзі), Enter = dblclick ме]
  ['#h-cont .it[data-sid]', '.play'],
  ['#flist .row.it.dir', '.nm'],
  ['.ag>.arow'],
  ['#tree .ti'], ['#tree .res'], ['#bl .bl'], ['#out a'], ['#tags .tag'],
  ['.md a.wl'], ['.md a.tag'],
  ['.row.head span[data-s]'],
];
const KF_SEL = KF.map(k => k[0]).join(',');
const kfOf = el => KF.find(k => el.matches(k[0]));
function markKF(root = document) {
  root.querySelectorAll?.(KF_SEL).forEach(el => {
    if (!el.hasAttribute('tabindex')) { el.tabIndex = 0; el.dataset.kf = ''; if (!el.getAttribute('role')) el.setAttribute('role', el.tagName === 'A' ? 'link' : 'button'); }
  });
}
// қайта салынған тізімде фокус жоғалмасын: сол элементті (data-* бойынша) қайта табамыз
const KEYS = ['f', 'dir', 'p', 'name', 'sid', 'i', 'to', 't', 's'];
let lastKey = null;
const keyOf = el => { for (const k of KEYS) if (el.dataset[k] != null) return `[data-${k}="${CSS.escape(el.dataset[k])}"]`; return null; };
document.addEventListener('focusin', e => { const el = e.target; lastKey = el.matches?.(KF_SEL) ? { k: keyOf(el), sel: kfOf(el)[0] } : null; });
document.addEventListener('focusout', e => { const el = e.target; setTimeout(() => { if (el.isConnected && document.activeElement !== el && !document.activeElement?.matches?.(KF_SEL)) lastKey = null; }); });
new MutationObserver(muts => {
  for (const m of muts) m.addedNodes.forEach(n => n.nodeType === 1 && (n.matches(KF_SEL) ? markKF(n.parentNode) : markKF(n)));
  if (lastKey?.k && (document.activeElement === document.body || !document.activeElement)) {
    const el = [...document.querySelectorAll(lastKey.sel)].find(x => x.matches(lastKey.k));
    if (el) el.focus({ preventScroll: true });
  }
}).observe(document.body, { childList: true, subtree: true });
markKF();

const visible = el => el.offsetParent !== null || el.getClientRects().length > 0;
document.addEventListener('keydown', e => {
  const el = document.activeElement;
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(el?.tagName) || el?.isContentEditable;
  if (e.key === 'F1' || (!typing && (e.key === '?' || (e.code === 'Slash' && e.shiftKey)))) { e.preventDefault(); help(); return; }
  if (!el?.matches?.(KF_SEL) || e.altKey || e.ctrlKey || e.metaKey) return;
  const [sel, inner, dbl] = kfOf(el);
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault(); e.stopImmediatePropagation();
    const t = (inner && el.querySelector(inner)) || el;
    t.dispatchEvent(new MouseEvent(dbl && e.key === 'Enter' ? 'dblclick' : 'click', { bubbles: true, cancelable: true }));
    return;
  }
  const horiz = sel.includes('.tag') || sel.includes('span[data-s]');
  const fwd = horiz ? 'ArrowRight' : 'ArrowDown', back = horiz ? 'ArrowLeft' : 'ArrowUp';
  if (![fwd, back, 'Home', 'End'].includes(e.key)) return;
  const all = [...document.querySelectorAll(sel)].filter(visible), i = all.indexOf(el);
  const j = e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : i + (e.key === fwd ? 1 : -1);
  if (all[j]) { e.preventDefault(); e.stopImmediatePropagation(); all[j].focus(); all[j].scrollIntoView({ block: 'nearest' }); }
}, true);
// навигация жолында ←/→ беттер арасында
nav.addEventListener('keydown', e => {
  const a = e.target.closest('.pages a'); if (!a || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
  e.preventDefault(); (e.key === 'ArrowRight' ? a.nextElementSibling || a.parentNode.firstElementChild : a.previousElementSibling || a.parentNode.lastElementChild).focus();
});

const HELP = {
  '*': [['Tab / Shift+Tab', 'келесі / алдыңғы элемент'], ['Enter / Space', 'таңдалғанды ашу / басу'], ['↑ ↓  Home End', 'тізім ішінде жылжу'],
        ['Ctrl+K', 'бәрін іздеу: жоба, сессия, жазба, файл, әрекет'], ['Alt+1…8', 'бетке өту (ішкі беттерде жай 1…8)'], ['← → (жоғарғы жолда)', 'беттер арасында'], ['Esc', 'артқа / Басты бетке'], ['F1  немесе  ?', 'осы анықтама']],
  '/': [['кез келген әріп', 'іздеуге'], ['↑ ↓', 'нәтижелер'], ['→ / ←', 'толығын ашу / жабу'], ['Enter', 'сессияны жалғастыру'], ['PageUp/Down', '8 жолға (Сессиялар)']],
  '/notes': [['Ctrl+O', 'жылдам ашу'], ['Ctrl+F', 'жазбалардан іздеу'], ['Ctrl+N', 'жаңа жазба'], ['Ctrl+E', 'көру ↔ өңдеу'], ['Ctrl+S', 'сақтау'],
             ['Esc (өңдеуде)', 'көру режиміне'], ['→ / ← (ағашта)', 'папканы ашу / жабу'], ['F2', 'атын өзгерту'], ['Delete', 'жою (екі рет)']],
  '/disk': [['Backspace', 'жоғары папкаға'], ['Enter (папкада)', 'ішіне кіру']],
  '/monitor': [['Enter (бағдарламада)', 'процестерін ашу / жабу']],
};
function help() {
  const old = document.getElementById('lamo-help'); if (old) return old.remove();
  const rows = (HELP[location.pathname] || []).concat(HELP['*']);
  const d = document.createElement('div'); d.id = 'lamo-help'; d.className = 'khelp'; d.tabIndex = -1;
  d.innerHTML = `<div class="kbox"><h3>Пернелер</h3>${rows.map(([k, v]) => `<div class="kr"><kbd>${k}</kbd><span>${v}</span></div>`).join('')}<p>Жабу — Esc немесе F1 · <a href="/notes#${encodeURIComponent('Lamo қолдану.md')}" style="color:var(--primary)">Толық нұсқаулық →</a></p></div>`;
  d.addEventListener('click', ev => ev.target === d && d.remove());
  d.addEventListener('keydown', ev => { if (ev.key === 'Escape' || ev.key === '?' || ev.key === 'F1') { ev.preventDefault(); ev.stopPropagation(); d.remove(); } });
  document.body.append(d); d.focus();
}
/* ---------- Ctrl+K — бәрін бір жерден іздеу ----------
   Әрекеттер мен беттер бірден (клиентте), жобалар/сессиялар/жазбалар/файлдар — /api/search. */
const ACTIONS = [
  ...PAGES.map(([k, l, h]) => ({ t: l, s: 'бет', go: h, kw: k })),
  { t: 'Downloads-ты реттеу', s: 'Файлдар', go: '/files', kw: 'tidy downloads реттеу тазалау' },
  { t: 'Файл іздеу', s: 'Файлдар', go: '/files', kw: 'find file файл' },
  { t: 'Жаңа жазба', s: 'Жазбалар', go: '/notes#new', kw: 'note new жазба' },
  { t: 'Дискіні тазалау', s: 'Диск', go: '/disk', kw: 'disk clean кэш орын' },
  { t: 'Бағдарламалар тізімі', s: 'Диск', go: '/disk#progs', kw: 'programs uninstall бағдарлама жою' },
  { t: 'Процестер / жүйе жүктемесі', s: 'Жүйе', go: '/monitor', kw: 'cpu ram process процесс' },
  { t: 'Пернелер анықтамасы', s: 'F1', run: () => help(), kw: 'help keys пернелер' },
].filter(a => !(window.LAMO_LITE && /^\/(disk|files)/.test(a.go || '')));
const esc = x => String(x ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const ago = iso => { if (!iso) return ''; const m = (Date.now() - new Date(iso)) / 6e4; return m < 60 ? Math.max(1, Math.round(m)) + ' мин' : m < 1440 ? Math.round(m / 60) + ' сағ' : Math.round(m / 1440) + ' күн'; };
const post = (u, b) => fetch(u, { method: 'POST', headers: { 'X-Claude-Sessions': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then(r => r.json());
let pal = null, palItems = [], palCur = 0, palSeq = 0, palTimer = 0;
function palette() {
  if (pal) { pal.remove(); pal = null; return; }
  pal = document.createElement('div'); pal.className = 'kpal';
  pal.innerHTML = `<div class="kp-box" role="dialog" aria-label="Іздеу"><label class="kp-in"><span>⌕</span><input placeholder="Жоба, сессия, жазба, файл немесе әрекет…" autocomplete="off" spellcheck="false"><kbd>Esc</kbd></label>
    <div class="kp-list" role="listbox"></div><div class="kp-foot"><span><kbd>↑↓</kbd> таңдау</span><span><kbd>Enter</kbd> ашу</span><span><kbd>Ctrl+Enter</kbd> жобада Claude / файлдың папкасы</span></div></div>`;
  document.body.append(pal);
  const inp = pal.querySelector('input');
  pal.addEventListener('mousedown', e => { if (e.target === pal) { pal.remove(); pal = null; } });
  inp.addEventListener('input', () => { clearTimeout(palTimer); palRender(inp.value, null); palTimer = setTimeout(() => palFetch(inp.value), 140); });
  inp.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); pal.remove(); pal = null; return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); palSel(palCur + (e.key === 'ArrowDown' ? 1 : -1)); return; }
    if (e.key === 'Enter') { e.preventDefault(); palGo(palItems[palCur], e.ctrlKey || e.metaKey); }
  });
  pal.querySelector('.kp-list').addEventListener('click', e => { const r = e.target.closest('[data-i]'); if (r) palGo(palItems[+r.dataset.i], e.ctrlKey); });
  pal.querySelector('.kp-list').addEventListener('mousemove', e => { const r = e.target.closest('[data-i]'); if (r && +r.dataset.i !== palCur) palSel(+r.dataset.i); });
  palRender('', null); inp.focus();
}
async function palFetch(q) {
  const my = ++palSeq; if (!q.trim()) return;
  try { const d = await fetch('/api/search?q=' + encodeURIComponent(q)).then(r => r.json()); if (my === palSeq && pal) palRender(q, d); } catch {}
}
function palRender(q, d) {
  const ql = q.trim().toLowerCase(), words = ql.split(/\s+/).filter(Boolean);
  const acts = ACTIONS.filter(a => words.every(w => (a.t + ' ' + a.s + ' ' + a.kw).toLowerCase().includes(w))).slice(0, ql ? 4 : 8);
  const groups = [['Әрекеттер', acts.map(a => ({ k: 'act', ...a }))]];
  if (d) {
    groups.push(['Жобалар', d.projects.map(p => ({ k: 'prj', t: p.title !== p.name ? `${p.title} · ${p.name}` : p.name, s: p.desc || p.path, p }))]);
    groups.push(['Сессиялар', d.sessions.map(x => ({ k: 'ses', t: x.title || x.preview || x.id.slice(0, 8), s: [x.ai !== 'claude' && x.ai, x.project, ago(x.end)].filter(Boolean).join(' · '), x }))]);
    groups.push(['Жазбалар', d.notes.map(n => ({ k: 'note', t: n.path.split('/').pop().replace(/\.md$/, ''), s: n.snippet || n.path, n }))]);
    groups.push(['Файлдар', d.files.map(f => ({ k: 'file', t: (f.dir ? '📁 ' : '') + f.path.split(/[\\/]/).pop(), s: f.path, f }))]);
  } else if (ql) groups.push(['', [{ k: 'wait', t: 'іздеп жатыр…', s: '' }]]);
  palItems = []; let h = '';
  for (const [g, arr] of groups) {
    if (!arr.length) continue;
    if (g) h += `<div class="kp-g">${g}</div>`;
    for (const it of arr) {
      if (it.k === 'wait') { h += `<div class="kp-wait">${it.t}</div>`; continue; }
      h += `<div class="kp-it" role="option" data-i="${palItems.length}"><b>${esc(it.t)}</b><small>${esc(it.s)}</small></div>`; palItems.push(it);
    }
  }
  if (d && !palItems.length) h += `<div class="kp-wait">«${esc(q)}» бойынша ештеңе табылмады</div>`;
  pal.querySelector('.kp-list').innerHTML = h; palSel(0);
}
function palSel(i) {
  if (!palItems.length) return; palCur = (i + palItems.length) % palItems.length;
  pal.querySelectorAll('.kp-it').forEach(r => r.classList.toggle('on', +r.dataset.i === palCur));
  pal.querySelector(`.kp-it[data-i="${palCur}"]`)?.scrollIntoView({ block: 'nearest' });
}
async function palGo(it, alt) {
  if (!it) return;
  const close = () => { pal?.remove(); pal = null; };
  if (it.k === 'act') { close(); return it.run ? it.run() : (location.href = it.go); }
  if (it.k === 'prj') {
    if (alt) { close(); return post('/api/projects/open', { path: it.p.path, how: 'claude' }); }
    close(); return location.href = '/projects#' + encodeURIComponent(it.p.name);
  }
  if (it.k === 'ses') { close(); return location.href = '/#s=' + it.x.id; }
  if (it.k === 'note') { close(); return location.href = '/notes#' + encodeURIComponent(it.n.path); }
  if (it.k === 'file') {
    close();
    const p = it.f.path, folder = alt && !it.f.dir ? p.replace(/[\\/][^\\/]+$/, '') : p;
    return post('/api/files/open', { path: folder });
  }
}
document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.code === 'KeyK') { e.preventDefault(); e.stopImmediatePropagation(); palette(); }
}, true);

window.LamoNav = { setActive, help, palette };
})();

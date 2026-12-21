/* Lamo — интерфейс тілі (kk / ru / en). Сервер /i18n.js алдына window.LAMO_LANG пен window.LAMO_DICT қосады.
   Беттердің коды қазақша жазылған күйі қалады: бұл модуль DOM-дағы мәтін түйіндерін, title/placeholder/aria-label
   атрибуттарын, document.title пен alert/confirm/prompt мәтіндерін сөздік бойынша аударады.
   Ретімен: дәл сәйкестік → {n} үлгілері (ұсталған мәнді де аударады) → ' · ' бойынша бөліктер → жеке сөздер.
   Пайдаланушы мәтіні аударылмайды: textarea, input, [contenteditable], .md, pre, code, [data-noi18n]. */
(() => {
const LANG = window.LAMO_LANG || 'kk';
const DICT = window.LAMO_DICT || {};
const T = s => s;
window.T = T;
document.documentElement.lang = LANG;
if (LANG === 'kk' || !Object.keys(DICT).length) return;

const CYR = /[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]/;
const KK = /[ӘәҒғҚқҢңӨөҰұҮүҺһІі]/;
const exact = new Map(), pats = [], words = new Map();
for (const [k, v] of Object.entries(DICT)) {
  if (!v) continue;
  if (/\{\d+\}/.test(k)) {
    const order = [];
    const re = k.split(/(\{\d+\})/).map(p => {
      const m = p.match(/^\{(\d+)\}$/);
      if (m) { order.push(+m[1]); return '(.+?)'; }
      return p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }).join('');
    pats.push({ re: new RegExp('^' + re + '$', 's'), order, v, len: k.length });
  } else {
    exact.set(k, v);
    if (!/\s/.test(k) && k.length <= 12) words.set(k, v);
  }
}
pats.sort((a, b) => b.len - a.len);   // ұзын (нақтырақ) үлгі алдымен
const wordRe = words.size ? new RegExp('(^|[^А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі])(' +
  [...words.keys()].sort((a, b) => b.length - a.length).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') +
  ')(?=$|[^А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі])', 'g') : null;

const cache = new Map();
// tr → толық аударылса жаңа жол, әйтпесе null (пайдаланушы мәтінін жартылай бүлдірмеу үшін)
function tr(s, depth = 0) {
  if (!s || !CYR.test(s)) return s;
  const hit = cache.get(s);
  if (hit !== undefined) return hit;
  const r = tr1(s, depth);
  if (cache.size > 5000) cache.clear();
  cache.set(s, r);
  return r;
}
const keep = s => tr(s) ?? s;   // ұсталған мән: аударылмаса — өзі
function tr1(s, depth) {
  const [, a, core, b] = s.match(/^(\s*)([\s\S]*?)(\s*)$/);
  if (exact.has(core)) return a + exact.get(core) + b;
  if (depth > 3) return null;
  const sym = core.match(/^([⚠▲●✓⏳🔒❄⚡↗↶▶⇢•·]\s*)(\S[\s\S]*)$/u);   // белгі + мәтін
  if (sym) { const t = tr(sym[2], depth + 1); if (t != null) return a + sym[1] + t + b; }
  for (const p of pats) {
    const x = core.match(p.re);
    if (!x) continue;
    const vals = [];
    p.order.forEach((n, i) => { vals[n] = keep(x[i + 1]); });
    return a + p.v.replace(/\{(\d+)\}/g, (_, n) => vals[+n] ?? '') + b;
  }
  for (const sep of [' · ', ' — ', ': ', ', ']) {
    if (!core.includes(sep)) continue;
    const out = core.split(sep).map(p => tr(p, depth + 1));
    if (out.every(o => o != null)) return a + out.join(sep) + b;
  }
  if (wordRe) {   // тек барлық қазақша сөзі белгілі болса (сан + бірлік, ай аты т.б.)
    const r = core.replace(wordRe, (_, pre, w) => pre + '\u0000' + words.get(w) + '\u0001');
    if (!CYR.test(r.replace(/\u0000[^\u0001]*\u0001/g, ''))) return a + r.replace(/[\u0000\u0001]/g, '') + b;
  }
  return null;
}
window.T = s => keep(s);

const SKIP = 'textarea,input,select option[data-raw],[contenteditable=""],[contenteditable="true"],.md,pre,code,script,style,[data-noi18n]';
const ATTRS = ['title', 'placeholder', 'aria-label', 'data-tip', 'alt'];
const skipped = el => el && el.closest && el.closest(SKIP);
const NOATTR = '.md,[data-noi18n]';
function doText(n) {
  if (skipped(n.parentElement)) return;
  const v = n.nodeValue, t = keep(v);
  if (t !== v) n.nodeValue = t;
}
function doAttrs(el) {
  if (el.closest(NOATTR)) return;
  for (const a of ATTRS) {
    const v = el.getAttribute(a);
    if (v && CYR.test(v)) { const t = keep(v); if (t !== v) el.setAttribute(a, t); }
  }
  if ((el.tagName === 'INPUT' && /^(button|submit)$/i.test(el.type)) && CYR.test(el.value)) el.value = keep(el.value);
}
function walk(root) {
  if (root.nodeType === 3) return doText(root);
  if (root.nodeType !== 1) return;
  if (skipped(root)) { if (!root.closest(NOATTR)) { doAttrs(root); root.querySelectorAll?.('[title],[placeholder],[aria-label]').forEach(doAttrs); } return; }
  doAttrs(root);
  const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode: n => { if (n.nodeType === 1 && n.matches(SKIP)) { if (!n.closest(NOATTR)) doAttrs(n); return NodeFilter.FILTER_REJECT; } return NodeFilter.FILTER_ACCEPT; },
  });
  let n;
  while ((n = w.nextNode())) n.nodeType === 3 ? (CYR.test(n.nodeValue) && doText(n)) : doAttrs(n);
}
let busy = false;
const mo = new MutationObserver(muts => {
  if (busy) return;
  busy = true;
  try {
    for (const m of muts) {
      if (m.type === 'childList') m.addedNodes.forEach(walk);
      else if (m.type === 'characterData') doText(m.target);
      else if (m.type === 'attributes') doAttrs(m.target);
    }
    if (CYR.test(document.title)) { const t = keep(document.title); if (t !== document.title) document.title = t; }
  } finally { mo.takeRecords(); busy = false; }
});
mo.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
if (document.body) walk(document.body);
document.addEventListener('DOMContentLoaded', () => walk(document.body));
if (document.title) document.title = keep(document.title);

for (const f of ['alert', 'confirm', 'prompt']) {
  const orig = window[f].bind(window);
  window[f] = (msg, ...rest) => orig(typeof msg === 'string' ? keep(msg) : msg, ...rest);
}
})();

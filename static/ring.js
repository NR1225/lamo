/* Lamo — барлық беттегі ортақ «өзек» шеңбері (Holo Core).
   LamoRing.draw(svg, {gauges, arcs, extra}) — сәндік сақиналар (толқын, айналу, радар) + деректер:
     gauges: [{v: 0–100, label, color?}] — концентрлі көрсеткіш доғалары (сырттан ішке)
     arcs:   [{v, title, hl?}]          — шеңбер бойымен тең бөліктер (мысалы 7 күн), биіктігі v-ға сай
     extra:  қосымша SVG (мысалы сағат шкаласы)
   viewBox 0 0 400 400, орталығы (200,200). */
(() => {
const C = '#ff3b4e', LIGHT = '#ffd0d5', rad = d => d * Math.PI / 180;
const pt = (r, deg) => [(200 + r * Math.cos(rad(deg))).toFixed(1), (200 + r * Math.sin(rad(deg))).toFixed(1)];
const arcPath = (r, a0, a1) => { const [x1, y1] = pt(r, a0), [x2, y2] = pt(r, a1); return `M${x1} ${y1} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x2} ${y2}`; };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function frame(inner) {
  return `<defs>
    <radialGradient id="lr-g"><stop offset="0" stop-color="${C}" stop-opacity=".18"/><stop offset="1" stop-color="${C}" stop-opacity="0"/></radialGradient>
    <linearGradient id="lr-r" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${C}" stop-opacity="0"/><stop offset="1" stop-color="${C}" stop-opacity=".35"/></linearGradient></defs>
  <circle cx="200" cy="200" r="190" fill="none" stroke="rgba(255,59,78,.12)"/>
  <circle class="lr-pulse" cx="200" cy="200" r="190" fill="none" stroke="${C}" stroke-width="1.5"/>
  <circle class="lr-pulse p2" cx="200" cy="200" r="190" fill="none" stroke="${C}" stroke-width="1.5"/>
  <g class="lr-spin"><circle cx="200" cy="200" r="178" fill="none" stroke="${C}" stroke-width="1" stroke-dasharray="2 10" opacity=".6"/><circle cx="200" cy="22" r="4" fill="${LIGHT}" style="filter:drop-shadow(0 0 6px ${C})"/></g>
  <g class="lr-data">${inner}</g>
  <g class="lr-spin2"><circle cx="200" cy="200" r="114" fill="none" stroke="${C}" stroke-width="1" stroke-dasharray="60 20 4 20" opacity=".45"/></g>
  <g class="lr-radar"><path d="M200 200 L200 92 A108 108 0 0 1 293.5 146 Z" fill="url(#lr-r)" opacity=".5"/></g>
  <circle cx="200" cy="200" r="108" fill="url(#lr-g)"/>
  <circle cx="200" cy="200" r="100" fill="rgba(50,10,18,.65)" stroke="rgba(255,59,78,.3)"/>`;
}

function gauges(list) {
  // әр көрсеткіш: 270° доға (төменгі ширек бос), сырттан ішке 15 px қадаммен; атауы мен мәні төменгі бос жерде
  return list.map((g, i) => {
    const r = 160 - i * 15, a0 = 135, span = 270, v = Math.max(0, Math.min(100, g.v ?? 0)), col = g.color || (i ? C : LIGHT);
    return `<path d="${arcPath(r, a0, a0 + span)}" fill="none" stroke="rgba(255,59,78,.12)" stroke-width="7" stroke-linecap="round"/>
      ${v > 0.5 ? `<path d="${arcPath(r, a0, a0 + span * v / 100)}" fill="none" stroke="${col}" stroke-width="7" stroke-linecap="round" style="filter:drop-shadow(0 0 6px ${C});transition:d .6s"><title>${esc(g.label)}: ${Math.round(v)}%</title></path>` : ''}
      <text x="200" y="${200 + r + 4}" text-anchor="middle" font-size="10.5" letter-spacing="1.5" fill="#e0b4b9">${esc(g.label)} <tspan fill="${LIGHT}">${g.v == null ? '—' : Math.round(g.v) + (g.unit || '%')}</tspan></text>`;
  }).join('');
}

function arcs(list) {
  const n = list.length; if (!n) return '';
  const mx = Math.max(1, ...list.map(a => a.v || 0)), sw = 360 / n;
  return list.map((a, i) => {
    const r = 132 + (a.v || 0) / mx * 28, a0 = -90 + i * sw + 2, hl = a.hl ?? i === n - 1;
    return `<path d="${arcPath(r, a0, a0 + sw - 4)}" fill="none" stroke="${hl ? LIGHT : C}" stroke-width="${hl ? 5 : 3}" opacity="${hl ? 1 : (.35 + i * .5 / n).toFixed(2)}" style="filter:drop-shadow(0 0 6px ${C})"><title>${esc(a.title)}</title></path>`;
  }).join('');
}

window.LamoRing = {
  // бірінші рет — толық сурет; кейін тек деректер тобы ауысады (анимациялар қайта басталмайды)
  draw(svg, o = {}) {
    const inner = (o.gauges ? gauges(o.gauges) : '') + (o.arcs ? arcs(o.arcs) : '') + (o.extra || '');
    const g = svg.querySelector('.lr-data');
    if (g) g.innerHTML = inner; else svg.innerHTML = frame(inner);
  },
  pt,
};
})();

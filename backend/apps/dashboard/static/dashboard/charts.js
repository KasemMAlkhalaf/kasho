// Single-series column charts in SVG: thin rounded columns from one
// baseline, hairline grid, compact ticks, the peak labelled, a tooltip on
// hover (and keyboard focus). Time runs left to right.
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const fmt = (n) => Math.round(n).toLocaleString('en-US');
  const compact = (n) => (n >= 1e6 ? +(n / 1e6).toFixed(1) + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : fmt(n));

  // A round step (1, 2, 2.5 or 5 × 10^n) so every tick is a clean number.
  function niceStep(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function columns(host) {
    const data = JSON.parse(document.getElementById(host.dataset.source).textContent);
    const key = host.dataset.value, labelKey = host.dataset.label, unit = host.dataset.unit || '';
    const tipLabel = host.dataset.tip || '';
    host.querySelectorAll('svg, .tip').forEach((e) => e.remove());
    const W = Math.max(300, Math.round(host.clientWidth)), H = 220, L = 46, R = 8, T = 20, B = 26;
    const step = niceStep(Math.max(...data.map((d) => d[key]), 0) / 4);
    const ticks = Math.max(1, Math.ceil(Math.max(...data.map((d) => d[key]), 0) / step));
    const max = step * ticks;
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': host.dataset.title || '' }, host);
    for (let i = 0; i <= ticks; i++) {
      const y = T + (H - T - B) * (1 - i / ticks);
      el('line', { x1: L, x2: W - R, y1: y, y2: y, class: i ? 'gridline' : 'baseline' }, svg);
      const t = el('text', { x: L - 6, y: y + 4, 'text-anchor': 'end', class: 'tick' }, svg);
      t.textContent = compact(step * i);
    }
    const n = data.length, slot = (W - L - R) / n, bw = Math.min(24, Math.max(2, slot - 2));
    const every = Math.ceil(n / Math.max(4, Math.floor(W / 56)));
    const tip = document.createElement('div');
    tip.className = 'tip';
    host.appendChild(tip);
    let peak = 0;
    data.forEach((d, i) => { if (d[key] > data[peak][key]) peak = i; });

    data.forEach((d, i) => {
      const v = d[key], h = ((H - T - B) * v) / max, x = L + slot * i + (slot - bw) / 2, y = H - B - h;
      const g = el('g', { tabindex: 0 }, svg);
      const hit = el('rect', { x: L + slot * i, y: T, width: slot, height: H - T - B, class: 'hit' }, g);
      if (h > 0) {
        const r = Math.min(4, h, bw / 2);
        el('path', {
          class: 'mark',
          d: `M${x},${H - B} V${y + r} Q${x},${y} ${x + r},${y} H${x + bw - r} Q${x + bw},${y} ${x + bw},${y + r} V${H - B} Z`,
        }, g);
      }
      if (i % every === 0) {
        const t = el('text', { x: x + bw / 2, y: H - 8, 'text-anchor': 'middle', class: 'tick' }, svg);
        t.textContent = d.short || d[labelKey];
      }
      if (i === peak && v > 0) {
        const t = el('text', { x: x + bw / 2, y: y - 5, 'text-anchor': 'middle', class: 'peak' }, svg);
        t.textContent = compact(v);
      }
      const show = () => {
        tip.innerHTML = `<b>${d[labelKey]}</b> · ${fmt(v)} ${unit}${d.orders !== undefined ? ` · ${d.orders} ${tipLabel}` : ''}`;
        const box = host.getBoundingClientRect(), sx = box.width / W;
        tip.style.left = (x + bw / 2) * sx + 'px';
        tip.style.top = Math.max(y, T) * (box.height / H) + 'px';
        tip.style.display = 'block';
        g.querySelector('.mark')?.classList.add('hover');
      };
      const hide = () => { tip.style.display = 'none'; g.querySelector('.mark')?.classList.remove('hover'); };
      g.addEventListener('mouseenter', show);
      g.addEventListener('focus', show);
      g.addEventListener('mouseleave', hide);
      g.addEventListener('blur', hide);
      hit.addEventListener('touchstart', show, { passive: true });
    });
  }

  const all = () => document.querySelectorAll('[data-chart=columns]').forEach(columns);
  all();
  let t;
  window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(all, 150); });
})();

// Shared client helpers for Peek.

// Theme: apply the saved preference as early as possible to avoid a flash.
(function () {
  try {
    if (localStorage.getItem('peek-theme') === 'light') {
      document.documentElement.setAttribute('data-theme', 'light');
    }
  } catch (e) {}
})();

var MOON_SVG = '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
var SUN_SVG = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4 12H2M22 12h-2M5 5l1.4 1.4M17.6 17.6L19 19M19 5l-1.4 1.4M6.4 17.6L5 19"/></svg>';

function applyThemeIcon() {
  var b = document.getElementById('theme-toggle');
  if (!b) return;
  var light = document.documentElement.getAttribute('data-theme') === 'light';
  b.innerHTML = light ? SUN_SVG : MOON_SVG;
  b.title = light ? 'Switch to dark theme' : 'Switch to light theme';
}

function toggleTheme() {
  var el = document.documentElement;
  var light = el.getAttribute('data-theme') === 'light';
  if (light) { el.removeAttribute('data-theme'); }
  else { el.setAttribute('data-theme', 'light'); }
  try { localStorage.setItem('peek-theme', light ? 'dark' : 'light'); } catch (e) {}
  applyThemeIcon();
}

// Pages register a callback to run when the tab becomes visible again, so
// polling can pause while hidden and refresh immediately on return.
document.addEventListener('visibilitychange', function () {
  if (!document.hidden && typeof window.__onVisible === 'function') {
    try { window.__onVisible(); } catch (e) {}
  }
});

document.addEventListener('DOMContentLoaded', function () {
  applyThemeIcon();
  // Buy me a coffee modal wiring.
  var fab = document.getElementById('coffee-fab');
  var modal = document.getElementById('coffee-modal');
  var close = document.getElementById('coffee-close');
  if (fab && modal) fab.addEventListener('click', function () { modal.classList.add('open'); });
  if (close && modal) close.addEventListener('click', function () { modal.classList.remove('open'); });
  if (modal) modal.addEventListener('click', function (e) { if (e.target === modal) modal.classList.remove('open'); });
});

// Themed confirmation dialog. Returns a promise resolving to true/false.
function confirmModal(opts) {
  opts = opts || {};
  return new Promise(function (resolve) {
    var overlay = document.getElementById('confirm-modal');
    if (!overlay) { resolve(window.confirm(opts.message || 'Are you sure?')); return; }
    overlay.querySelector('[data-confirm-title]').textContent = opts.title || 'Confirm';
    overlay.querySelector('[data-confirm-message]').textContent = opts.message || '';
    var ok = overlay.querySelector('[data-confirm-ok]');
    var cancel = overlay.querySelector('[data-confirm-cancel]');
    ok.textContent = opts.confirmText || 'Confirm';
    ok.className = (opts.danger ? 'danger' : 'btn');
    ok.style.width = '100%';
    function done(v) {
      overlay.classList.remove('open');
      ok.onclick = null; cancel.onclick = null; overlay.onclick = null;
      resolve(v);
    }
    ok.onclick = function () { done(true); };
    cancel.onclick = function () { done(false); };
    overlay.onclick = function (e) { if (e.target === overlay) done(false); };
    overlay.classList.add('open');
  });
}

function pad(n) { return String(n).padStart(2, '0'); }

function tickClock() {
  const el = document.getElementById('clock');
  if (!el) return;
  const d = new Date();
  el.textContent = pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}
setInterval(tickClock, 1000);
tickClock();

async function api(path, opts) {
  const res = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts));
  if (res.status === 401) { window.location = '/login'; return null; }
  if (!res.ok) {
    let msg = 'request failed';
    try { const j = await res.json(); msg = j.error || msg; } catch (e) {}
    throw new Error(msg);
  }
  if (res.status === 204) return null;
  return res.json();
}

let _toastTimer = null;
function toast(msg) {
  let el = document.querySelector('.toast');
  if (!el) {
    el = document.createElement('div');
    el.className = 'toast';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}

function copyText(text) {
  navigator.clipboard.writeText(text).then(() => toast('Copied to clipboard'));
}

function humanBytes(n) {
  if (n === null || n === undefined) return '-';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let i = 0;
  n = Number(n);
  while (Math.abs(n) >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return n.toFixed(1) + ' ' + units[i];
}

function barClass(pct) {
  if (pct >= 95) return 'warn';
  if (pct >= 75) return 'mid';
  return '';
}

function relTime(iso) {
  if (!iso) return 'never';
  const then = new Date(iso).getTime();
  const secs = Math.round((Date.now() - then) / 1000);
  if (secs < 5) return 'just now';
  if (secs < 60) return secs + 's ago';
  if (secs < 3600) return Math.round(secs / 60) + 'm ago';
  if (secs < 86400) return Math.round(secs / 3600) + 'h ago';
  return Math.round(secs / 86400) + 'd ago';
}

// Minimal dependency-free line chart on a canvas.
// series: array of {points: [{ts, v}], color}. yMax optional (auto if omitted).
function drawChart(canvas, series, opts) {
  opts = opts || {};
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(rect.width, 10);
  const h = Math.max(rect.height, 10);
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const padL = 4, padR = 4, padT = 8, padB = 8;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  // Gridlines (theme-aware)
  var gridColor = getComputedStyle(document.documentElement)
    .getPropertyValue('--chart-grid').trim() || '#141414';
  ctx.strokeStyle = gridColor;
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = padT + (plotH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(w - padR, y);
    ctx.stroke();
  }

  let allTs = [];
  series.forEach(s => s.points.forEach(p => allTs.push(p.ts)));
  if (allTs.length === 0) return;
  const tMin = Math.min.apply(null, allTs);
  const tMax = Math.max.apply(null, allTs);
  const tSpan = (tMax - tMin) || 1;

  let yMax = opts.yMax;
  if (!yMax) {
    let m = 0;
    series.forEach(s => s.points.forEach(p => { if (p.v > m) m = p.v; }));
    yMax = m * 1.15 || 1;
  }

  series.forEach(s => {
    if (s.points.length === 0) return;
    ctx.beginPath();
    s.points.forEach((p, idx) => {
      const x = padL + (plotW * (p.ts - tMin)) / tSpan;
      const y = padT + plotH - (plotH * Math.min(p.v, yMax)) / yMax;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 1.5;
    ctx.lineJoin = 'round';
    ctx.stroke();

    // Fill under the line.
    const last = s.points[s.points.length - 1];
    const lastX = padL + (plotW * (last.ts - tMin)) / tSpan;
    ctx.lineTo(lastX, padT + plotH);
    ctx.lineTo(padL + (plotW * (s.points[0].ts - tMin)) / tSpan, padT + plotH);
    ctx.closePath();
    ctx.fillStyle = s.fill || 'rgba(52,211,153,0.06)';
    ctx.fill();
  });

  // Optional y-axis value labels (peak at top, 0 at bottom).
  if (opts.fmt) {
    var lbl = getComputedStyle(document.documentElement)
      .getPropertyValue('--muted-2').trim() || '#545454';
    ctx.fillStyle = lbl;
    ctx.font = '9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.textBaseline = 'top';
    ctx.fillText(opts.fmt(yMax), padL + 2, padT + 1);
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(opts.fmt(0), padL + 2, h - padB + 1);
  }

  // Store plotting metadata for hover tooltips, then bind the handler once.
  canvas._chart = {
    series: series, fmt: opts.fmt,
    tMin: tMin, tSpan: tSpan, padL: padL, plotW: plotW,
  };
  setupChartHover(canvas);
}

function _chartTip() {
  var el = document.getElementById('__charttip');
  if (!el) {
    el = document.createElement('div');
    el.id = '__charttip';
    el.className = 'chart-tip';
    document.body.appendChild(el);
  }
  return el;
}

function setupChartHover(canvas) {
  if (canvas._hoverBound) return;
  canvas._hoverBound = true;
  canvas.style.cursor = 'crosshair';
  canvas.addEventListener('mousemove', function (e) {
    var m = canvas._chart;
    if (!m || !m.series.length) return;
    var prim = m.series[0].points || [];
    if (!prim.length) return;
    var rect = canvas.getBoundingClientRect();
    var mx = e.clientX - rect.left;
    var best = 0, bestd = Infinity;
    for (var i = 0; i < prim.length; i++) {
      var x = m.padL + (m.plotW * (prim[i].ts - m.tMin)) / m.tSpan;
      var d = Math.abs(x - mx);
      if (d < bestd) { bestd = d; best = i; }
    }
    var ts = prim[best].ts;
    var rows = ['<div class="ct-time">' + new Date(ts).toLocaleTimeString() + '</div>'];
    m.series.forEach(function (s) {
      var p = s.points[best];
      if (!p) return;
      var val = m.fmt ? m.fmt(p.v) : String(Math.round(p.v * 100) / 100);
      var name = s.label ? (String(s.label).replace(/[<>&]/g, '') + ': ') : '';
      rows.push('<div class="ct-row"><span class="ct-dot" style="background:' + s.color + '"></span>' + name + val + '</div>');
    });
    var tip = _chartTip();
    tip.innerHTML = rows.join('');
    tip.style.display = 'block';
    var tw = tip.offsetWidth;
    var left = e.clientX + 14;
    if (left + tw > window.innerWidth - 8) left = e.clientX - tw - 14;
    tip.style.left = left + 'px';
    tip.style.top = (e.clientY + 14) + 'px';
  });
  canvas.addEventListener('mouseleave', function () {
    var el = document.getElementById('__charttip');
    if (el) el.style.display = 'none';
  });
}

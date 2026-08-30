// Shared client helpers for Peek.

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

  // Gridlines
  ctx.strokeStyle = '#141414';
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
}

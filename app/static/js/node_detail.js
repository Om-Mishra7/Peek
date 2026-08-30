const SID = window.SERVER_ID;
let rangeMinutes = 60;
let histCache = [];
let allProcs = [];
let showAllProcs = false;
let scrubbing = false;

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function statCard(label, value, sub) {
  return '<div class="stat"><div class="label">' + label + '</div>' +
    '<div class="value">' + value + (sub ? ' <small>' + sub + '</small>' : '') + '</div></div>';
}

function pct(v) { return (v == null ? 0 : Math.round(v * 10) / 10); }

function kvRows(pairs) {
  return pairs.map(p => '<div class="k">' + esc(p[0]) + '</div><div class="v">' + esc(p[1]) + '</div>').join('');
}

function tsMs(iso) { return new Date(iso).getTime(); }

// Integrate a per-second rate series over time to get a total (bytes).
// Skips large gaps (node offline) so they don't inflate the total.
function integrate(hist, key) {
  let total = 0;
  for (let i = 1; i < hist.length; i++) {
    const dt = (tsMs(hist[i].ts) - tsMs(hist[i - 1].ts)) / 1000;
    if (dt > 0 && dt < 3600) total += (hist[i][key] || 0) * dt;
  }
  return total;
}

const GREEN = '#34d399', RED = '#ff4d4f', BLUE = '#3b82f6', AMBER = '#f5a623';

function procTable(procs) {
  if (!procs || !procs.length) return '<div class="mono-muted">No process data.</div>';
  return '<table><thead><tr><th>pid</th><th>name</th><th>user</th><th>cpu%</th><th>mem%</th></tr></thead><tbody>' +
    procs.map(p =>
      '<tr><td class="mono-muted">' + p.pid + '</td><td>' + esc(p.name) + '</td><td class="mono-muted">' + esc(p.user || '-') + '</td>' +
      '<td>' + pct(p.cpu) + '</td><td>' + pct(p.mem) + '</td></tr>'
    ).join('') + '</tbody></table>';
}

function renderProcs() {
  const shown = showAllProcs ? allProcs : allProcs.slice(0, 10);
  document.getElementById('procs').innerHTML = procTable(shown);
  const btn = document.getElementById('procs-toggle');
  const count = document.getElementById('procs-count');
  if (allProcs.length > 10) {
    btn.style.display = '';
    btn.textContent = showAllProcs ? 'show top 10' : ('show all (' + allProcs.length + ')');
  } else {
    btn.style.display = 'none';
  }
  count.textContent = allProcs.length + ' processes';
}

function render(data) {
  document.getElementById('node-name').textContent = data.name;
  const sv = data.static_view;
  document.getElementById('node-host').textContent =
    data.hostname + '  ' + (sv.ip ? '(' + sv.ip + ')  ' : '') + (sv.os || '');
  const stateEl = document.getElementById('node-state');
  stateEl.className = 'badge ' + data.state;
  stateEl.innerHTML = '<span class="dot ' + data.state + '"></span> ' + data.state;

  const l = data.latest || {};
  const warn = data.warn_threshold;
  const cpuWarn = (l.cpu_percent || 0) >= warn;
  const memWarn = (l.mem_percent || 0) >= warn;

  document.getElementById('live-stats').innerHTML =
    statCard('cpu', '<span class="' + (cpuWarn ? 'warn-text' : '') + '">' + pct(l.cpu_percent) + '%</span>', (sv.cpu_cores || '?') + ' vcpu') +
    statCard('memory', '<span class="' + (memWarn ? 'warn-text' : '') + '">' + pct(l.mem_percent) + '%</span>', data.helpers.mem_total_h) +
    statCard('disk', pct(l.disk_percent) + '%', humanBytes(l.disk_total)) +
    statCard('net', humanBytes(l.net_recv_rate) + '/s', 'in / ' + humanBytes(l.net_sent_rate) + '/s out') +
    statCard('disk i/o', humanBytes(l.disk_read_rate) + '/s', 'r / ' + humanBytes(l.disk_write_rate) + '/s w') +
    statCard('uptime', data.helpers.uptime_h, 'procs ' + (l.process_count || 0));

  // History-driven charts.
  const hist = data.history || [];
  histCache = hist;
  const at = (k) => hist.map(h => ({ ts: tsMs(h.ts), v: h[k] || 0 }));
  const fpct = v => Math.round(v) + '%';
  const fbps = v => humanBytes(v) + '/s';
  const fnum = v => (Math.round(v * 100) / 100).toString();
  drawChart(document.getElementById('cpu-chart'), [{ points: at('cpu_percent'), color: cpuWarn ? RED : GREEN }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('mem-chart'), [{ points: at('mem_percent'), color: memWarn ? RED : GREEN }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('disk-chart'), [{ points: at('disk_percent'), color: AMBER, fill: 'rgba(245,166,35,0.06)' }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('net-chart'), [
    { points: at('net_recv_rate'), color: GREEN }, { points: at('net_sent_rate'), color: BLUE, fill: 'rgba(59,130,246,0.06)' }], { fmt: fbps });
  drawChart(document.getElementById('diskio-chart'), [
    { points: at('disk_read_rate'), color: GREEN }, { points: at('disk_write_rate'), color: BLUE, fill: 'rgba(59,130,246,0.06)' }], { fmt: fbps });
  drawChart(document.getElementById('load-chart'), [{ points: at('load1'), color: BLUE, fill: 'rgba(59,130,246,0.06)' }], { fmt: fnum });

  document.getElementById('cpu-cur').textContent = pct(l.cpu_percent) + '%';
  document.getElementById('mem-cur').textContent = pct(l.mem_percent) + '%';
  document.getElementById('disk-cur').textContent = pct(l.disk_percent) + '%';
  document.getElementById('net-cur').textContent = humanBytes(l.net_recv_rate) + '/s in  ' + humanBytes(l.net_sent_rate) + '/s out';
  document.getElementById('diskio-cur').textContent = humanBytes(l.disk_read_rate) + '/s r  ' + humanBytes(l.disk_write_rate) + '/s w';
  document.getElementById('load-cur').textContent = (l.load || []).map(x => x.toFixed(2)).join('  ');

  // Total transferred over the selected range (integrate the rates over time).
  const totIn = integrate(hist, 'net_recv_rate'), totOut = integrate(hist, 'net_sent_rate');
  const totR = integrate(hist, 'disk_read_rate'), totW = integrate(hist, 'disk_write_rate');
  document.getElementById('net-total').textContent =
    'total this range: ' + humanBytes(totIn) + ' in  /  ' + humanBytes(totOut) + ' out';
  document.getElementById('diskio-total').textContent =
    'total this range: ' + humanBytes(totR) + ' read  /  ' + humanBytes(totW) + ' written';

  // Hardware.
  document.getElementById('hw').innerHTML = kvRows([
    ['hostname', data.hostname],
    ['ip address', sv.ip || '-'],
    ['os', sv.os],
    ['kernel', sv.kernel],
    ['architecture', sv.arch],
    ['cpu model', sv.cpu_model],
    ['logical cores', sv.cpu_cores],
    ['physical cores', sv.cpu_physical],
    ['memory', sv.memory],
    ['swap', sv.swap],
    ['python', sv.python],
    ['first seen', data.first_seen ? new Date(data.first_seen).toLocaleString() : '-'],
    ['last seen', data.last_seen ? new Date(data.last_seen).toLocaleString() : '-'],
  ]);

  const disks = l.disks || [];
  document.getElementById('disks').innerHTML = disks.length ?
    '<table><thead><tr><th>mount</th><th>device</th><th>fs</th><th>used</th><th>total</th><th>use%</th></tr></thead><tbody>' +
    disks.map(d =>
      '<tr><td>' + esc(d.mount) + '</td><td class="mono-muted">' + esc(d.device) + '</td><td>' + esc(d.fstype) + '</td>' +
      '<td>' + humanBytes(d.used) + '</td><td>' + humanBytes(d.total) + '</td>' +
      '<td><span class="' + (d.percent >= 95 ? 'warn-text' : '') + '">' + pct(d.percent) + '%</span></td></tr>'
    ).join('') + '</tbody></table>' : '<div class="mono-muted">No disk data.</div>';

  const nics = l.net_interfaces || [];
  document.getElementById('nics').innerHTML = nics.length ?
    '<table><thead><tr><th>interface</th><th>addresses</th><th>up</th><th>speed</th><th>mtu</th></tr></thead><tbody>' +
    nics.map(n =>
      '<tr><td>' + esc(n.name) + '</td><td class="mono-muted">' + esc((n.addresses || []).join(', ')) + '</td>' +
      '<td>' + (n.is_up ? 'yes' : 'no') + '</td><td>' + (n.speed ? n.speed + ' Mb' : '-') + '</td><td>' + (n.mtu || '-') + '</td></tr>'
    ).join('') + '</tbody></table>' : '<div class="mono-muted">No interface data.</div>';

  allProcs = l.top_processes || [];
  renderProcs();

  const temps = l.temps || [];
  document.getElementById('temps').innerHTML = temps.length ?
    '<table><thead><tr><th>sensor</th><th>label</th><th>current</th><th>high</th><th>critical</th></tr></thead><tbody>' +
    temps.map(t =>
      '<tr><td>' + esc(t.chip) + '</td><td>' + esc(t.label || '-') + '</td>' +
      '<td>' + (t.current != null ? t.current + ' C' : '-') + '</td>' +
      '<td>' + (t.high != null ? t.high + ' C' : '-') + '</td>' +
      '<td>' + (t.critical != null ? t.critical + ' C' : '-') + '</td></tr>'
    ).join('') + '</tbody></table>' : '<div class="mono-muted">No temperature sensors reported by this host.</div>';
}

// Process history graph (one coloured line per process) with brush-to-zoom.
const PH_COLORS = ['#34d399', '#3b82f6', '#f5a623', '#ff4d4f', '#a78bfa', '#22d3ee'];
let phSeries = [];
let phZoom = null;

async function loadPH() {
  let data;
  try { data = await api('/api/ui/nodes/' + SID + '/process_history?minutes=' + rangeMinutes); }
  catch (e) { return; }
  if (!data) return;
  phSeries = (data.series || []).map((s, i) => ({
    name: s.name,
    color: PH_COLORS[i % PH_COLORS.length],
    points: (s.points || []).map(p => ({ ts: new Date(p.ts).getTime(), v: p.cpu })),
  }));
  drawPH();
  document.getElementById('ph-legend').innerHTML = phSeries.map(s =>
    '<span class="row" style="gap:6px;font-size:11px;"><span style="width:9px;height:9px;border-radius:2px;background:' +
    s.color + ';display:inline-block;"></span>' + esc(s.name) + '</span>').join('') ||
    '<span class="mono-muted" style="font-size:11px;">No process history yet.</span>';
}

function drawPH() {
  const vs = (phZoom
    ? phSeries.map(s => ({ ...s, points: s.points.filter(p => p.ts >= phZoom.start && p.ts <= phZoom.end) }))
    : phSeries).filter(s => s.points.length);
  drawChart(document.getElementById('ph-chart'),
    vs.map(s => ({ points: s.points, color: s.color, label: s.name })),
    { fmt: v => Math.round(v) + '%' });
}

async function phInspect(tsMs) {
  const q = tsMs ? ('?ts=' + encodeURIComponent(new Date(tsMs).toISOString())) : '';
  try {
    const snap = await api('/api/ui/nodes/' + SID + '/snapshot' + q);
    if (!snap) return;
    document.getElementById('scrub-metrics').textContent =
      'at ' + (snap.ts ? new Date(snap.ts).toLocaleString() : 'latest') +
      '  —  cpu ' + pct(snap.cpu_percent) + '%   memory ' + pct(snap.mem_percent) + '%';
    document.getElementById('scrub-procs').innerHTML = procTable(snap.processes);
  } catch (e) {}
}

(function () {
  const canvas = document.getElementById('ph-chart');
  const brush = document.getElementById('ph-brush');
  const wrap = canvas.parentElement;
  let dragging = false, startX = 0, moved = false;

  function xToTs(clientX) {
    const m = canvas._chart;
    if (!m) return null;
    const rect = canvas.getBoundingClientRect();
    const frac = (clientX - rect.left - m.padL) / m.plotW;
    return m.tMin + Math.max(0, Math.min(1, frac)) * m.tSpan;
  }
  canvas.addEventListener('mousedown', e => { dragging = true; moved = false; startX = e.clientX; });
  canvas.addEventListener('mousemove', e => {
    if (!dragging) return;
    moved = true;
    const wrapRect = wrap.getBoundingClientRect();
    const a = Math.min(startX, e.clientX), b = Math.max(startX, e.clientX);
    brush.style.display = 'block';
    brush.style.left = (a - wrapRect.left) + 'px';
    brush.style.width = (b - a) + 'px';
  });
  window.addEventListener('mouseup', e => {
    if (!dragging) return;
    dragging = false;
    brush.style.display = 'none';
    if (moved && Math.abs(e.clientX - startX) > 6) {
      const t1 = xToTs(startX), t2 = xToTs(e.clientX);
      if (t1 != null && t2 != null) {
        phZoom = { start: Math.min(t1, t2), end: Math.max(t1, t2) };
        drawPH();
        document.getElementById('ph-reset').style.display = '';
        document.getElementById('ph-window').textContent =
          new Date(phZoom.start).toLocaleTimeString() + ' – ' + new Date(phZoom.end).toLocaleTimeString();
        phInspect(phZoom.end);
      }
    } else {
      const ts = xToTs(startX);
      if (ts != null) phInspect(ts);
    }
  });
  document.getElementById('ph-reset').addEventListener('click', () => {
    phZoom = null;
    drawPH();
    document.getElementById('ph-reset').style.display = 'none';
    document.getElementById('ph-window').textContent = 'full range';
    phInspect(null);
  });
})();

document.getElementById('procs-toggle').addEventListener('click', () => {
  showAllProcs = !showAllProcs;
  renderProcs();
});

async function refresh() {
  if (document.hidden) return;
  let data;
  try { data = await api('/api/ui/nodes/' + SID + '?minutes=' + rangeMinutes); } catch (e) { return; }
  if (data) render(data);
}
window.__onVisible = function () { refresh(); loadPH(); };

document.getElementById('range').addEventListener('change', e => {
  rangeMinutes = parseInt(e.target.value, 10);
  phZoom = null;
  document.getElementById('ph-reset').style.display = 'none';
  document.getElementById('ph-window').textContent = 'full range';
  refresh();
  loadPH();
});

document.getElementById('rename-node').addEventListener('click', async () => {
  const current = document.getElementById('node-name').textContent;
  const name = prompt('Rename this node:', current);
  if (name === null) return;
  const trimmed = name.trim();
  if (!trimmed) { toast('Name cannot be empty'); return; }
  try {
    await api('/api/ui/nodes/' + SID + '/rename', { method: 'POST', body: JSON.stringify({ name: trimmed }) });
    toast('Node renamed');
    refresh();
  } catch (e) { toast(e.message); }
});

document.getElementById('delete-node').addEventListener('click', async () => {
  const ok = await confirmModal({
    title: 'Delete node',
    message: 'Delete this node and all its history? The agent on the host must be uninstalled separately or it will reappear.',
    confirmText: 'Delete node', danger: true,
  });
  if (!ok) return;
  await api('/api/ui/nodes/' + SID, { method: 'DELETE' });
  location = '/nodes';
});

refresh();
loadPH();
phInspect(null);
setInterval(refresh, 3000);
setInterval(loadPH, 30000);
window.addEventListener('resize', () => { refresh(); drawPH(); });

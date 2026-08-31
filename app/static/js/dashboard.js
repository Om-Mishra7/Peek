function statCard(label, value, sub) {
  return '<div class="stat"><div class="label">' + label + '</div>' +
    '<div class="value">' + value + (sub ? ' <small>' + sub + '</small>' : '') + '</div></div>';
}

function nodeCard(n, warn) {
  const cpuCls = barClass(n.cpu_percent);
  const memCls = barClass(n.mem_percent);
  const warning = n.state === 'warning';
  const meta = [
    n.ip ? escapeHtml(n.ip) : escapeHtml(n.hostname || ''),
    (n.cores || '?') + ' vCPU',
    humanBytes(n.mem_total)
  ].join(' &middot; ');
  return '' +
    '<div class="node-card ' + (warning ? 'warning' : '') + '" onclick="location=\'/nodes/' + n.server_id + '\'">' +
      '<div class="nc-head">' +
        '<span class="nc-name">' + escapeHtml(n.name) + '</span>' +
        '<span class="row" style="gap:8px;">' +
          '<button class="ghost small" title="Rename" onclick="event.stopPropagation();renameNode(\'' + n.server_id + '\',\'' + escapeAttr(n.name) + '\')">rename</button>' +
          '<span class="badge ' + n.state + '"><span class="dot ' + n.state + '"></span> ' + n.state + '</span>' +
        '</span>' +
      '</div>' +
      '<div class="nc-host">' + meta + '</div>' +
      '<div class="nc-metrics">' +
        metric('cpu', n.cpu_percent, cpuCls) +
        metric('mem', n.mem_percent, memCls) +
      '</div>' +
      (warning ? '<div class="warn-text" style="margin-top:12px;font-size:11px;">! resource above ' + warn + '%</div>' : '') +
    '</div>';
}

function metric(label, pct, cls) {
  return '<div class="metric">' +
    '<div class="m-top"><span>' + label + '</span><span class="m-val">' + pct + '%</span></div>' +
    '<div class="bar"><span class="' + cls + '" style="width:' + Math.min(pct, 100) + '%"></span></div>' +
    '</div>';
}

function escapeHtml(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}
function escapeAttr(s) { return String(s == null ? '' : s).replace(/'/g, "\\'").replace(/"/g, '&quot;'); }

async function renameNode(id, current) {
  const name = prompt('Rename this node:', current);
  if (name === null) return;
  const trimmed = name.trim();
  if (!trimmed) { toast('Name cannot be empty'); return; }
  try {
    await api('/api/ui/nodes/' + id + '/rename', { method: 'POST', body: JSON.stringify({ name: trimmed }) });
    toast('Node renamed');
    refresh();
  } catch (e) { toast(e.message); }
}

// ---- Filter/view state (persisted) ----------------------------------------
const LS_KEY = 'peek.dash.filters';
function loadFilters() { try { return JSON.parse(localStorage.getItem(LS_KEY)) || {}; } catch (e) { return {}; } }
const filters = Object.assign(
  { range: 60, view: 'aggregate', state: 'all', q: '', sort: 'default', hidden: [],
    refresh: 3000, density: false, layout: null },
  loadFilters());
function saveFilters() { try { localStorage.setItem(LS_KEY, JSON.stringify(filters)); } catch (e) {} }

let ovRange = filters.range || 60;
let lastNodes = [];        // node summaries from /overview
let lastWarn = 75;         // warn threshold
const nodeMeta = {};       // server_id -> {name, hostname, ip, state}
const hidden = new Set(filters.hidden || []);

const G = '#34d399', B = '#3b82f6';
const PALETTE = ['#34d399', '#3b82f6', '#f5a623', '#ef4444', '#a855f7', '#ec4899',
  '#14b8a6', '#eab308', '#8b5cf6', '#f97316', '#06b6d4', '#84cc16'];
function colorFor(id) {
  let h = 0; const s = String(id);
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}
function tsMs2(iso) { return new Date(iso).getTime(); }
function nodeName(s) { return (nodeMeta[s.server_id] && nodeMeta[s.server_id].name) || s.name || s.server_id; }

// Does a node pass the active state/search filter? (independent of legend hide)
function nodeVisible(m) {
  if (!m) return false;
  if (filters.state !== 'all' && m.state !== filters.state) return false;
  const q = (filters.q || '').trim().toLowerCase();
  if (q) {
    const hay = ((m.name || '') + ' ' + (m.hostname || '') + ' ' + (m.ip || '')).toLowerCase();
    if (hay.indexOf(q) < 0) return false;
  }
  return true;
}

function sortNodes(ns) {
  const c = ns.slice();
  const s = filters.sort;
  if (s === 'cpu') c.sort((a, b) => b.cpu_percent - a.cpu_percent);
  else if (s === 'mem') c.sort((a, b) => b.mem_percent - a.mem_percent);
  else if (s === 'name') c.sort((a, b) => String(a.name).localeCompare(String(b.name)));
  else if (s === 'state') { const o = { warning: 0, online: 1, offline: 2 }; c.sort((a, b) => (o[a.state] - o[b.state])); }
  return c;
}

function renderNodes() {
  const grid = document.getElementById('node-grid');
  const cnt = document.getElementById('node-count');
  if (lastNodes.length === 0) {
    if (cnt) cnt.textContent = '';
    grid.innerHTML = '<div class="empty">No nodes yet. Create a token and run the install command on a Linux server.</div>';
    return;
  }
  let ns = sortNodes(lastNodes.filter(n => nodeVisible(nodeMeta[n.server_id])));
  if (cnt) cnt.textContent = ns.length + ' / ' + lastNodes.length;
  grid.innerHTML = ns.length
    ? ns.map(n => nodeCard(n, lastWarn)).join('')
    : '<div class="empty">No nodes match your filters.</div>';
}

function renderOverview(data) {
  if (!data) return;
  const t = data.totals;
  lastWarn = data.warn_threshold;
  document.getElementById('stats').innerHTML =
    statCard('nodes', t.online_nodes + ' <small>/ ' + t.total_nodes + ' online</small>', '') +
    statCard('total vcpu', t.total_cores, 'cores') +
    statCard('total memory', t.total_memory_h, '') +
    statCard('available storage', t.total_disk_free_h, 'of ' + t.total_disk_h) +
    statCard('agg cpu', t.agg_cpu + '%', 'across online') +
    statCard('agg memory', t.agg_mem + '%', t.used_memory_h) +
    statCard('bandwidth', t.net_in_h + ' <small>in</small>', t.net_out_h + ' out') +
    statCard('disk i/o', t.disk_read_h + ' <small>read</small>', t.disk_write_h + ' write');

  lastNodes = data.nodes || [];
  lastNodes.forEach(n => { nodeMeta[n.server_id] = { name: n.name, hostname: n.hostname, ip: n.ip, state: n.state }; });
  renderNodes();
  document.getElementById('last-update').textContent = 'updated just now';
}

async function refresh() {
  if (document.hidden) return;
  let data;
  try { data = await api('/api/ui/overview'); } catch (e) { return; }
  renderOverview(data);
}

// Optional Server-Sent Events push (opt-in server-side). Polling stays as a
// fallback so a dropped stream or an SSE-disabled server keeps working.
function initStream() {
  if (!window.__SSE_ENABLED || typeof EventSource === 'undefined') return;
  try {
    const es = new EventSource('/api/ui/stream');
    es.onmessage = ev => { try { renderOverview(JSON.parse(ev.data)); } catch (e) {} };
  } catch (e) { /* fall back to polling */ }
}

// ---- Fleet trend charts ----------------------------------------------------
async function refreshCharts() {
  if (document.hidden) return;
  if (filters.view === 'per-node') return refreshChartsByNode();
  let data;
  try { data = await api('/api/ui/overview/history?minutes=' + ovRange); } catch (e) { return; }
  if (!data) return;
  const legend = document.getElementById('node-legend');
  if (legend) { legend.style.display = 'none'; legend.innerHTML = ''; }
  const h = data.history || [];
  const at = (k) => h.map(p => ({ ts: tsMs2(p.ts), v: p[k] || 0 }));
  const fpct = v => Math.round(v) + '%';
  const fbps = v => humanBytes(v) + '/s';
  const fnum = v => (Math.round(v * 100) / 100).toString();
  const fint = v => Math.round(v).toString();
  drawChart(document.getElementById('ov-hb'), [{ points: at('nodes'), color: '#f5a623', label: 'nodes', fill: 'rgba(245,166,35,0.08)' }], { fmt: fint });
  drawChart(document.getElementById('ov-cpu'), [{ points: at('cpu'), color: G, label: 'cpu' }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-mem'), [{ points: at('mem'), color: G, label: 'mem' }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-net'), [
    { points: at('net_in'), color: G, label: 'in' }, { points: at('net_out'), color: B, label: 'out', fill: 'rgba(59,130,246,0.06)' }], { fmt: fbps });
  drawChart(document.getElementById('ov-diskio'), [
    { points: at('disk_read'), color: G, label: 'read' }, { points: at('disk_write'), color: B, label: 'write', fill: 'rgba(59,130,246,0.06)' }], { fmt: fbps });
  drawChart(document.getElementById('ov-disk'), [{ points: at('disk'), color: '#f5a623', label: 'disk', fill: 'rgba(245,166,35,0.06)' }], { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-load'), [{ points: at('load'), color: B, label: 'load', fill: 'rgba(59,130,246,0.06)' }], { fmt: fnum });
  const last = h[h.length - 1] || {};
  document.getElementById('ov-hb-cur').textContent = (last.nodes || 0) + ' nodes';
  document.getElementById('ov-cpu-cur').textContent = (last.cpu || 0) + '%';
  document.getElementById('ov-mem-cur').textContent = (last.mem || 0) + '%';
  document.getElementById('ov-net-cur').textContent = humanBytes(last.net_in) + '/s in  ' + humanBytes(last.net_out) + '/s out';
  document.getElementById('ov-diskio-cur').textContent = humanBytes(last.disk_read) + '/s r  ' + humanBytes(last.disk_write) + '/s w';
  document.getElementById('ov-disk-cur').textContent = (last.disk || 0) + '%';
  document.getElementById('ov-load-cur').textContent = fnum(last.load || 0);
}

async function refreshChartsByNode() {
  let data;
  try { data = await api('/api/ui/overview/history_by_node?minutes=' + ovRange); } catch (e) { return; }
  if (!data) return;
  const all = data.series || [];
  // Learn names for nodes we haven't seen via /overview yet.
  all.forEach(s => { if (!nodeMeta[s.server_id]) nodeMeta[s.server_id] = { name: s.name, hostname: '', ip: '', state: 'online' }; });

  const shown = all.filter(s => nodeVisible(nodeMeta[s.server_id]) && !hidden.has(s.server_id));
  const fpct = v => Math.round(v) + '%';
  const fbps = v => humanBytes(v) + '/s';
  const fnum = v => (Math.round(v * 100) / 100).toString();
  const fint = v => Math.round(v).toString();
  const build = (key) => shown.map(s => ({
    points: s.points.map(p => ({ ts: tsMs2(p.ts), v: p[key] || 0 })),
    color: colorFor(s.server_id), label: nodeName(s), fill: 'transparent',
  }));
  const buildSum = (k1, k2) => shown.map(s => ({
    points: s.points.map(p => ({ ts: tsMs2(p.ts), v: (p[k1] || 0) + (p[k2] || 0) })),
    color: colorFor(s.server_id), label: nodeName(s), fill: 'transparent',
  }));

  // Heartbeat stays a fleet metric: count nodes reporting per bucket (unfiltered).
  const counts = {};
  all.forEach(s => s.points.forEach(p => { counts[p.ts] = (counts[p.ts] || 0) + 1; }));
  const hbPts = Object.keys(counts).sort().map(ts => ({ ts: tsMs2(ts), v: counts[ts] }));
  drawChart(document.getElementById('ov-hb'), [{ points: hbPts, color: '#f5a623', label: 'nodes', fill: 'rgba(245,166,35,0.08)' }], { fmt: fint });

  drawChart(document.getElementById('ov-cpu'), build('cpu'), { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-mem'), build('mem'), { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-net'), buildSum('net_in', 'net_out'), { fmt: fbps });
  drawChart(document.getElementById('ov-diskio'), buildSum('disk_read', 'disk_write'), { fmt: fbps });
  drawChart(document.getElementById('ov-disk'), build('disk'), { yMax: 100, fmt: fpct });
  drawChart(document.getElementById('ov-load'), build('load'), { fmt: fnum });

  const n = shown.length;
  const hbLast = hbPts.length ? hbPts[hbPts.length - 1].v : 0;
  document.getElementById('ov-hb-cur').textContent = hbLast + ' nodes';
  ['ov-cpu-cur', 'ov-mem-cur', 'ov-net-cur', 'ov-diskio-cur', 'ov-disk-cur', 'ov-load-cur']
    .forEach(id => { document.getElementById(id).textContent = n + (n === 1 ? ' node' : ' nodes'); });

  renderLegend(all);
}

function renderLegend(all) {
  const el = document.getElementById('node-legend');
  if (!el) return;
  if (filters.view !== 'per-node') { el.style.display = 'none'; el.innerHTML = ''; return; }
  const items = all.filter(s => nodeVisible(nodeMeta[s.server_id]));
  el.style.display = items.length ? 'flex' : 'none';
  el.innerHTML = items.map(s => {
    const off = hidden.has(s.server_id);
    return '<button class="legend-chip' + (off ? ' off' : '') + '" ' +
      'onclick="toggleNode(\'' + s.server_id + '\')" ' +
      'ondblclick="openNode(\'' + s.server_id + '\')" title="click: show/hide line · double-click: open node">' +
      '<span class="lg-dot" style="background:' + colorFor(s.server_id) + '"></span>' +
      escapeHtml(nodeName(s)) + '</button>';
  }).join('');
}

window.toggleNode = function (id) {
  if (hidden.has(id)) hidden.delete(id); else hidden.add(id);
  filters.hidden = Array.from(hidden); saveFilters();
  refreshChartsByNode();
};
window.openNode = function (id) { location = '/nodes/' + id; };

// ---- Toolbar wiring --------------------------------------------------------
function initToolbar() {
  const seg = document.getElementById('view-seg');
  if (seg) {
    seg.querySelectorAll('button').forEach(b => {
      b.classList.toggle('active', b.dataset.view === filters.view);
      b.addEventListener('click', () => {
        filters.view = b.dataset.view; saveFilters();
        seg.querySelectorAll('button').forEach(x => x.classList.toggle('active', x.dataset.view === filters.view));
        refreshCharts();
      });
    });
  }
  const search = document.getElementById('f-search');
  if (search) {
    search.value = filters.q || '';
    search.addEventListener('input', () => {
      filters.q = search.value; saveFilters();
      renderNodes();
      if (filters.view === 'per-node') refreshChartsByNode();
    });
  }
  const st = document.getElementById('f-state');
  if (st) {
    st.value = filters.state;
    st.addEventListener('change', () => {
      filters.state = st.value; saveFilters();
      renderNodes();
      if (filters.view === 'per-node') refreshChartsByNode();
    });
  }
  const sort = document.getElementById('f-sort');
  if (sort) {
    sort.value = filters.sort;
    sort.addEventListener('change', () => { filters.sort = sort.value; saveFilters(); renderNodes(); });
  }
  const range = document.getElementById('ov-range');
  if (range) {
    range.value = String(ovRange);
    range.addEventListener('change', e => {
      ovRange = parseInt(e.target.value, 10); filters.range = ovRange; saveFilters();
      refreshCharts();
    });
  }
  const refreshSel = document.getElementById('ov-refresh');
  if (refreshSel) {
    refreshSel.value = String(filters.refresh);
    refreshSel.addEventListener('change', e => {
      filters.refresh = parseInt(e.target.value, 10) || 0; saveFilters();
      applyTimers();
      if (filters.refresh > 0) { refresh(); refreshCharts(); }
    });
  }
  const density = document.getElementById('density-toggle');
  if (density) {
    density.classList.toggle('active', !!filters.density);
    density.addEventListener('click', () => {
      filters.density = !filters.density; saveFilters();
      density.classList.toggle('active', filters.density);
      applyDensity();
      refreshCharts();
    });
  }
}

// ---- Density + refresh interval -------------------------------------------
function applyDensity() { document.body.classList.toggle('compact', !!filters.density); }

let _dataTimer = null, _chartTimer = null;
function applyTimers() {
  if (_dataTimer) clearInterval(_dataTimer);
  if (_chartTimer) clearInterval(_chartTimer);
  _dataTimer = _chartTimer = null;
  const ms = filters.refresh | 0;
  if (ms > 0) {
    _dataTimer = setInterval(refresh, ms);
    _chartTimer = setInterval(refreshCharts, Math.max(ms, 15000));
  }
}

// ---- Per-graph CSV / PNG export -------------------------------------------
const CHART_IDS = ['ov-hb', 'ov-cpu', 'ov-mem', 'ov-net', 'ov-diskio', 'ov-disk', 'ov-load'];

function _download(name, data, mime) {
  const blob = data instanceof Blob ? data : new Blob([data], { type: mime || 'text/plain' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvFromCanvas(canvas) {
  const m = canvas && canvas._chart;
  if (!m || !m.series.length) return '';
  const labels = m.series.map((s, i) => (s.label || ('series' + i)));
  const tsset = new Set();
  m.series.forEach(s => s.points.forEach(p => tsset.add(p.ts)));
  const ts = Array.from(tsset).sort((a, b) => a - b);
  const maps = m.series.map(s => { const mp = new Map(); s.points.forEach(p => mp.set(p.ts, p.v)); return mp; });
  let out = 'time,' + labels.map(l => '"' + String(l).replace(/"/g, '""') + '"').join(',') + '\n';
  ts.forEach(t => {
    const row = [new Date(t).toISOString()];
    maps.forEach(mp => row.push(mp.has(t) ? mp.get(t) : ''));
    out += row.join(',') + '\n';
  });
  return out;
}

function exportCanvasCSV(id) {
  const csv = csvFromCanvas(document.getElementById(id));
  if (!csv) { toast('No data yet'); return; }
  _download('peek-' + id + '-' + ovRange + 'm.csv', csv, 'text/csv');
}

function exportCanvasPNG(id) {
  const c = document.getElementById(id);
  if (!c || !c._chart) { toast('No data yet'); return; }
  // Composite onto an opaque background so the PNG is readable anywhere.
  const out = document.createElement('canvas');
  out.width = c.width; out.height = c.height;
  const ctx = out.getContext('2d');
  ctx.fillStyle = getComputedStyle(document.body).backgroundColor || '#000';
  ctx.fillRect(0, 0, out.width, out.height);
  ctx.drawImage(c, 0, 0);
  out.toBlob(b => { if (b) _download('peek-' + id + '.png', b); });
}

function initChartExports() {
  CHART_IDS.forEach(id => {
    const c = document.getElementById(id);
    if (!c) return;
    const card = c.closest('.card');
    if (!card || card.querySelector('.chart-actions')) return;
    card.classList.add('has-actions');
    const box = document.createElement('span');
    box.className = 'chart-actions';
    box.innerHTML =
      '<button class="ghost small" type="button" title="Download CSV" data-csv="' + id + '">csv</button>' +
      '<button class="ghost small" type="button" title="Download PNG" data-png="' + id + '">png</button>';
    card.appendChild(box);
  });
  document.addEventListener('click', e => {
    const cb = e.target.closest && e.target.closest('[data-csv]');
    if (cb) { exportCanvasCSV(cb.getAttribute('data-csv')); return; }
    const pb = e.target.closest && e.target.closest('[data-png]');
    if (pb) { exportCanvasPNG(pb.getAttribute('data-png')); }
  });
}

// ---- Editable dashboard layout -------------------------------------------
const DEFAULT_CARDS = ['hb', 'cpu', 'mem', 'net', 'diskio', 'disk', 'load'];
let layout = (filters.layout && Array.isArray(filters.layout.order))
  ? { order: filters.layout.order.slice(), hidden: (filters.layout.hidden || []).slice() }
  : { order: DEFAULT_CARDS.slice(), hidden: [] };

function saveLayout() { filters.layout = layout; saveFilters(); }

function cardMap() {
  const grid = document.getElementById('chart-grid');
  const m = {};
  if (grid) grid.querySelectorAll('.chart-card').forEach(c => { m[c.dataset.card] = c; });
  return m;
}

function applyLayout() {
  const grid = document.getElementById('chart-grid');
  if (!grid) return;
  const cards = cardMap();
  const order = (layout.order || DEFAULT_CARDS).filter(k => cards[k]);
  DEFAULT_CARDS.forEach(k => { if (order.indexOf(k) < 0 && cards[k]) order.push(k); });
  order.forEach(k => grid.appendChild(cards[k]));
  const hidden = new Set(layout.hidden || []);
  DEFAULT_CARDS.forEach(k => {
    const c = cards[k];
    if (!c) return;
    c.classList.toggle('hidden-card', hidden.has(k));
    const vb = c.querySelector('[data-vis]');
    if (vb) vb.textContent = hidden.has(k) ? 'show' : 'hide';
  });
}

function currentOrder() {
  const grid = document.getElementById('chart-grid');
  return grid ? Array.prototype.map.call(grid.querySelectorAll('.chart-card'), c => c.dataset.card) : [];
}

function moveCard(k, dir) {
  const ord = currentOrder();
  const i = ord.indexOf(k);
  if (i < 0) return;
  const j = dir === 'up' ? i - 1 : i + 1;
  if (j < 0 || j >= ord.length) return;
  ord.splice(i, 1); ord.splice(j, 0, k);
  layout.order = ord; saveLayout(); applyLayout(); refreshCharts();
}

function toggleHide(k) {
  const h = new Set(layout.hidden || []);
  if (h.has(k)) h.delete(k); else h.add(k);
  layout.hidden = Array.from(h); saveLayout(); applyLayout(); refreshCharts();
}

function setEditing(on) {
  const grid = document.getElementById('chart-grid');
  if (!grid) return;
  grid.classList.toggle('editing', on);
  const et = document.getElementById('edit-toggle');
  const er = document.getElementById('edit-reset');
  if (et) { et.classList.toggle('active', on); et.textContent = on ? 'done' : 'edit'; }
  if (er) er.style.display = on ? '' : 'none';
  applyLayout(); refreshCharts();
}

function initEditor() {
  const grid = document.getElementById('chart-grid');
  if (!grid) return;
  grid.querySelectorAll('.chart-card').forEach(card => {
    if (card.querySelector('.card-edit')) return;
    const bar = document.createElement('div');
    bar.className = 'card-edit';
    bar.innerHTML =
      '<button type="button" data-mv="up" title="Move up">↑</button>' +
      '<button type="button" data-mv="down" title="Move down">↓</button>' +
      '<button type="button" data-vis title="Hide / show">hide</button>';
    card.appendChild(bar);
  });
  grid.addEventListener('click', e => {
    if (!grid.classList.contains('editing')) return;
    const card = e.target.closest('.chart-card');
    if (!card) return;
    const k = card.dataset.card;
    const mv = e.target.closest('[data-mv]');
    if (mv) { moveCard(k, mv.getAttribute('data-mv')); return; }
    if (e.target.closest('[data-vis]')) { toggleHide(k); }
  });
  const et = document.getElementById('edit-toggle');
  if (et) et.addEventListener('click', () => setEditing(!grid.classList.contains('editing')));
  const er = document.getElementById('edit-reset');
  if (er) er.addEventListener('click', () => {
    layout = { order: DEFAULT_CARDS.slice(), hidden: [] };
    saveLayout(); applyLayout(); refreshCharts();
  });
}

window.addEventListener('resize', refreshCharts);
window.__onVisible = function () { refresh(); refreshCharts(); };

initToolbar();
initChartExports();
initEditor();
applyDensity();
applyLayout();
refresh();
refreshCharts();
applyTimers();
initStream();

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

async function refresh() {
  if (document.hidden) return;
  let data;
  try { data = await api('/api/ui/overview'); } catch (e) { return; }
  if (!data) return;
  const t = data.totals;
  document.getElementById('stats').innerHTML =
    statCard('nodes', t.online_nodes + ' <small>/ ' + t.total_nodes + ' online</small>', '') +
    statCard('total vcpu', t.total_cores, 'cores') +
    statCard('total memory', t.total_memory_h, '') +
    statCard('available storage', t.total_disk_free_h, 'of ' + t.total_disk_h) +
    statCard('agg cpu', t.agg_cpu + '%', 'across online') +
    statCard('agg memory', t.agg_mem + '%', t.used_memory_h) +
    statCard('bandwidth', t.net_in_h + ' <small>in</small>', t.net_out_h + ' out') +
    statCard('disk i/o', t.disk_read_h + ' <small>read</small>', t.disk_write_h + ' write');

  const grid = document.getElementById('node-grid');
  if (data.nodes.length === 0) {
    grid.innerHTML = '<div class="empty">No nodes yet. Create a token and run the install command on a Linux server.</div>';
  } else {
    grid.innerHTML = data.nodes.map(n => nodeCard(n, data.warn_threshold)).join('');
  }
  document.getElementById('last-update').textContent = 'updated just now';
}

// Fleet trend charts.
let ovRange = 60;
const G = '#34d399', B = '#3b82f6';
function tsMs2(iso) { return new Date(iso).getTime(); }

async function refreshCharts() {
  if (document.hidden) return;
  let data;
  try { data = await api('/api/ui/overview/history?minutes=' + ovRange); } catch (e) { return; }
  if (!data) return;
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

document.getElementById('ov-range').addEventListener('change', e => {
  ovRange = parseInt(e.target.value, 10);
  refreshCharts();
});
window.addEventListener('resize', refreshCharts);

window.__onVisible = function () { refresh(); refreshCharts(); };
refresh();
refreshCharts();
setInterval(refresh, 3000);
setInterval(refreshCharts, 15000);

const SID = window.SERVER_ID;
let rangeMinutes = 60;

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

function render(data) {
  document.getElementById('node-name').textContent = data.name;
  document.getElementById('node-host').textContent = data.hostname + '  ' + (data.static_view.os || '');
  const stateEl = document.getElementById('node-state');
  stateEl.className = 'badge ' + data.state;
  stateEl.innerHTML = '<span class="dot ' + data.state + '"></span> ' + data.state;

  const l = data.latest || {};
  const warn = data.warn_threshold;
  const cpuWarn = (l.cpu_percent || 0) >= warn;
  const memWarn = (l.mem_percent || 0) >= warn;

  document.getElementById('live-stats').innerHTML =
    statCard('cpu', '<span class="' + (cpuWarn ? 'warn-text' : '') + '">' + pct(l.cpu_percent) + '%</span>', (data.static_view.cpu_cores || '?') + ' vcpu') +
    statCard('memory', '<span class="' + (memWarn ? 'warn-text' : '') + '">' + pct(l.mem_percent) + '%</span>', data.helpers.mem_total_h) +
    statCard('swap', pct(l.swap_percent) + '%', data.static_view.swap) +
    statCard('disk', pct(l.disk_percent) + '%', humanBytes(l.disk_total)) +
    statCard('load', (l.load || []).map(x => x.toFixed(2)).join('  '), '1/5/15m') +
    statCard('uptime', data.helpers.uptime_h, 'processes ' + (l.process_count || 0));

  // Charts from history.
  const hist = data.history || [];
  const cpuPts = hist.map(h => ({ ts: tsMs(h.ts), v: h.cpu_percent || 0 }));
  const memPts = hist.map(h => ({ ts: tsMs(h.ts), v: h.mem_percent || 0 }));
  const diskPts = hist.map(h => ({ ts: tsMs(h.ts), v: h.disk_percent || 0 }));
  const recvPts = hist.map(h => ({ ts: tsMs(h.ts), v: h.net_recv_rate || 0 }));
  const sentPts = hist.map(h => ({ ts: tsMs(h.ts), v: h.net_sent_rate || 0 }));

  const green = '#34d399', red = '#ff4d4f', blue = '#3b82f6', amber = '#f5a623';
  drawChart(document.getElementById('cpu-chart'),
    [{ points: cpuPts, color: cpuWarn ? red : green, fill: 'rgba(52,211,153,0.06)' }], { yMax: 100 });
  drawChart(document.getElementById('mem-chart'),
    [{ points: memPts, color: memWarn ? red : green }], { yMax: 100 });
  drawChart(document.getElementById('disk-chart'),
    [{ points: diskPts, color: amber, fill: 'rgba(245,166,35,0.06)' }], { yMax: 100 });
  drawChart(document.getElementById('net-chart'),
    [{ points: recvPts, color: green, fill: 'rgba(52,211,153,0.06)' },
     { points: sentPts, color: blue, fill: 'rgba(59,130,246,0.06)' }], {});

  document.getElementById('cpu-cur').textContent = pct(l.cpu_percent) + '%';
  document.getElementById('mem-cur').textContent = pct(l.mem_percent) + '%';
  document.getElementById('disk-cur').textContent = pct(l.disk_percent) + '%';
  document.getElementById('net-cur').textContent =
    humanBytes(l.net_recv_rate) + '/s in  ' + humanBytes(l.net_sent_rate) + '/s out';

  // Hardware
  const sv = data.static_view;
  document.getElementById('hw').innerHTML = kvRows([
    ['hostname', data.hostname],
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

  // Disks
  const disks = l.disks || [];
  document.getElementById('disks').innerHTML = disks.length ?
    '<table><thead><tr><th>mount</th><th>device</th><th>fs</th><th>used</th><th>total</th><th>use%</th></tr></thead><tbody>' +
    disks.map(d =>
      '<tr><td>' + esc(d.mount) + '</td><td class="mono-muted">' + esc(d.device) + '</td><td>' + esc(d.fstype) + '</td>' +
      '<td>' + humanBytes(d.used) + '</td><td>' + humanBytes(d.total) + '</td>' +
      '<td><span class="' + (d.percent >= 95 ? 'warn-text' : '') + '">' + pct(d.percent) + '%</span></td></tr>'
    ).join('') + '</tbody></table>'
    : '<div class="mono-muted">No disk data.</div>';

  // Network interfaces
  const nics = l.net_interfaces || [];
  document.getElementById('nics').innerHTML = nics.length ?
    '<table><thead><tr><th>interface</th><th>addresses</th><th>up</th><th>speed</th><th>mtu</th></tr></thead><tbody>' +
    nics.map(n =>
      '<tr><td>' + esc(n.name) + '</td><td class="mono-muted">' + esc((n.addresses || []).join(', ')) + '</td>' +
      '<td>' + (n.is_up ? 'yes' : 'no') + '</td><td>' + (n.speed ? n.speed + ' Mb' : '-') + '</td><td>' + (n.mtu || '-') + '</td></tr>'
    ).join('') + '</tbody></table>'
    : '<div class="mono-muted">No interface data.</div>';

  // Processes
  const procs = l.top_processes || [];
  document.getElementById('procs').innerHTML = procs.length ?
    '<table><thead><tr><th>pid</th><th>name</th><th>user</th><th>cpu%</th><th>mem%</th></tr></thead><tbody>' +
    procs.map(p =>
      '<tr><td class="mono-muted">' + p.pid + '</td><td>' + esc(p.name) + '</td><td class="mono-muted">' + esc(p.user) + '</td>' +
      '<td>' + pct(p.cpu) + '</td><td>' + pct(p.mem) + '</td></tr>'
    ).join('') + '</tbody></table>'
    : '<div class="mono-muted">No process data.</div>';

  // Temps
  const temps = l.temps || [];
  document.getElementById('temps').innerHTML = temps.length ?
    '<table><thead><tr><th>sensor</th><th>label</th><th>current</th><th>high</th><th>critical</th></tr></thead><tbody>' +
    temps.map(t =>
      '<tr><td>' + esc(t.chip) + '</td><td>' + esc(t.label || '-') + '</td>' +
      '<td>' + (t.current != null ? t.current + ' C' : '-') + '</td>' +
      '<td>' + (t.high != null ? t.high + ' C' : '-') + '</td>' +
      '<td>' + (t.critical != null ? t.critical + ' C' : '-') + '</td></tr>'
    ).join('') + '</tbody></table>'
    : '<div class="mono-muted">No temperature sensors reported by this host.</div>';
}

async function refresh() {
  let data;
  try { data = await api('/api/ui/nodes/' + SID + '?minutes=' + rangeMinutes); }
  catch (e) { return; }
  if (data) render(data);
}

document.getElementById('range').addEventListener('change', e => {
  rangeMinutes = parseInt(e.target.value, 10);
  refresh();
});

document.getElementById('rename-node').addEventListener('click', async () => {
  const current = document.getElementById('node-name').textContent;
  const name = prompt('Rename this node:', current);
  if (name === null) return;
  const trimmed = name.trim();
  if (!trimmed) { toast('Name cannot be empty'); return; }
  try {
    await api('/api/ui/nodes/' + SID + '/rename', {
      method: 'POST', body: JSON.stringify({ name: trimmed })
    });
    toast('Node renamed');
    refresh();
  } catch (e) { toast(e.message); }
});

document.getElementById('delete-node').addEventListener('click', async () => {
  if (!confirm('Delete this node and all its history? The agent on the host will need to be uninstalled separately.')) return;
  await api('/api/ui/nodes/' + SID, { method: 'DELETE' });
  location = '/nodes';
});

refresh();
setInterval(refresh, 3000);
window.addEventListener('resize', refresh);

function statCard(label, value, sub) {
  return '<div class="stat"><div class="label">' + label + '</div>' +
    '<div class="value">' + value + (sub ? ' <small>' + sub + '</small>' : '') + '</div></div>';
}

function nodeCard(n, warn) {
  const cpuCls = barClass(n.cpu_percent);
  const memCls = barClass(n.mem_percent);
  const warning = n.state === 'warning';
  return '' +
    '<div class="node-card ' + (warning ? 'warning' : '') + '" onclick="location=\'/nodes/' + n.server_id + '\'">' +
      '<div class="nc-head">' +
        '<span class="nc-name">' + escapeHtml(n.name) + '</span>' +
        '<span class="badge ' + n.state + '"><span class="dot ' + n.state + '"></span> ' + n.state + '</span>' +
      '</div>' +
      '<div class="nc-host">' + escapeHtml(n.hostname || '') + ' &middot; ' + (n.cores || '?') + ' vCPU &middot; ' + humanBytes(n.mem_total) + '</div>' +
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

async function refresh() {
  let data;
  try { data = await api('/api/ui/overview'); } catch (e) { return; }
  if (!data) return;
  const t = data.totals;
  document.getElementById('stats').innerHTML =
    statCard('nodes', t.online_nodes + ' <small>/ ' + t.total_nodes + ' online</small>', '') +
    statCard('total vcpu', t.total_cores, 'cores') +
    statCard('total memory', t.total_memory_h, '') +
    statCard('total disk', t.total_disk_h, '') +
    statCard('agg cpu', t.agg_cpu + '%', 'across online') +
    statCard('agg memory', t.agg_mem + '%', t.used_memory_h);

  const grid = document.getElementById('node-grid');
  if (data.nodes.length === 0) {
    grid.innerHTML = '<div class="empty">No nodes yet. Create a token and run the install command on a Linux server.</div>';
  } else {
    grid.innerHTML = data.nodes.map(n => nodeCard(n, data.warn_threshold)).join('');
  }
  document.getElementById('last-update').textContent = 'updated just now';
}

refresh();
setInterval(refresh, 3000);

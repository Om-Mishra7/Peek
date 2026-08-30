function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function pctCell(v) {
  const cls = v >= 95 ? 'warn-text' : '';
  return '<span class="' + cls + '">' + v + '%</span>';
}

async function refresh() {
  let data;
  try { data = await api('/api/ui/overview'); } catch (e) { return; }
  if (!data) return;
  const rows = document.getElementById('rows');
  if (data.nodes.length === 0) {
    rows.innerHTML = '<tr><td colspan="9"><div class="empty" style="border:none;">No nodes yet.</div></td></tr>';
    return;
  }
  rows.innerHTML = data.nodes.map(n =>
    '<tr style="cursor:pointer;" onclick="location=\'/nodes/' + n.server_id + '\'">' +
      '<td><strong>' + esc(n.name) + '</strong><br><span class="mono-muted" style="font-size:11px;">' + esc(n.hostname || '') + '</span></td>' +
      '<td><span class="badge ' + n.state + '"><span class="dot ' + n.state + '"></span> ' + n.state + '</span></td>' +
      '<td>' + pctCell(n.cpu_percent) + '</td>' +
      '<td>' + pctCell(n.mem_percent) + '</td>' +
      '<td>' + pctCell(n.disk_percent) + '</td>' +
      '<td>' + (n.cores || '-') + '</td>' +
      '<td>' + humanBytes(n.mem_total) + '</td>' +
      '<td>' + esc(n.uptime) + '</td>' +
      '<td class="mono-muted">' + relTime(n.last_seen) + '</td>' +
    '</tr>'
  ).join('');
}

refresh();
setInterval(refresh, 3000);

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}
function escAttr(s) { return String(s == null ? '' : s).replace(/'/g, "\\'"); }

function pctCell(v) {
  const cls = v >= 95 ? 'warn-text' : '';
  return '<span class="' + cls + '">' + v + '%</span>';
}

async function renameNode(id, current) {
  const name = prompt('Rename this node:', current);
  if (name === null) return;
  const trimmed = name.trim();
  if (!trimmed) { toast('Name cannot be empty'); return; }
  try {
    await api('/api/ui/nodes/' + id + '/rename', { method: 'POST', body: JSON.stringify({ name: trimmed }) });
    toast('Node renamed'); refresh();
  } catch (e) { toast(e.message); }
}

async function refresh() {
  if (document.hidden) return;
  let data;
  try { data = await api('/api/ui/overview'); } catch (e) { return; }
  if (!data) return;
  const rows = document.getElementById('rows');
  if (data.nodes.length === 0) {
    rows.innerHTML = '<tr><td colspan="11"><div class="empty" style="border:none;">No nodes yet.</div></td></tr>';
    return;
  }
  rows.innerHTML = data.nodes.map(n =>
    '<tr>' +
      '<td style="cursor:pointer;" onclick="location=\'/nodes/' + n.server_id + '\'"><strong>' + esc(n.name) + '</strong><br><span class="mono-muted" style="font-size:11px;">' + esc(n.hostname || '') + '</span></td>' +
      '<td class="mono-muted">' + esc(n.ip || '-') + '</td>' +
      '<td><span class="badge ' + n.state + '"><span class="dot ' + n.state + '"></span> ' + n.state + '</span></td>' +
      '<td>' + pctCell(n.cpu_percent) + '</td>' +
      '<td>' + pctCell(n.mem_percent) + '</td>' +
      '<td>' + pctCell(n.disk_percent) + '</td>' +
      '<td>' + (n.cores || '-') + '</td>' +
      '<td>' + humanBytes(n.mem_total) + '</td>' +
      '<td>' + esc(n.uptime) + '</td>' +
      '<td class="mono-muted">' + relTime(n.last_seen) + '</td>' +
      '<td style="text-align:right;"><button class="ghost small" onclick="renameNode(\'' + n.server_id + '\',\'' + escAttr(n.name) + '\')">rename</button></td>' +
    '</tr>'
  ).join('');
}

window.__onVisible = refresh;
refresh();
setInterval(refresh, 3000);

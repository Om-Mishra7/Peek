function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

document.getElementById('type').addEventListener('change', e => {
  document.getElementById('reusable-opts').style.display =
    e.target.value === 'reusable' ? 'block' : 'none';
});

function usageText(t) {
  if (t.type === 'one_time') return t.used_count + ' / 1';
  return t.used_count + ' / ' + (t.max_devices ? t.max_devices : '∞');
}

function expiryText(t) {
  if (!t.expires_at) return 'never';
  return new Date(t.expires_at).toLocaleDateString();
}

function card(t) {
  const meta = [
    (t.type === 'one_time' ? 'one-time' : 'reusable'),
    'used ' + usageText(t),
    'expires ' + expiryText(t)
  ].join('  &middot;  ');
  return '<div class="card" style="margin-bottom:10px;">' +
    '<div class="row" style="align-items:flex-start;">' +
      '<div>' +
        '<div style="font-weight:600;">' + (t.label ? esc(t.label) : 'Untitled token') +
          '  <span class="mono-muted" style="font-weight:400;font-size:11px;">' + esc(t.token) + '</span></div>' +
        '<div class="mono-muted" style="font-size:11px;margin-top:3px;">' + meta + '</div>' +
      '</div>' +
      '<div class="spacer"></div>' +
      '<span class="badge ' + t.status + '">' + t.status + '</span>' +
    '</div>' +
    '<div class="cmd" style="margin-top:12px;"><code id="cmd-' + t.id + '">' + esc(t.install_cmd) + '</code>' +
      '<button class="ghost small" onclick="copyText(document.getElementById(\'cmd-' + t.id + '\').textContent)">copy</button></div>' +
    '<div class="row" style="gap:8px;justify-content:flex-end;margin-top:12px;">' +
      (t.status === 'active' ? '<button class="ghost small" data-revoke="' + t.id + '">revoke</button>' : '') +
      '<button class="danger small" data-delete="' + t.id + '">delete</button>' +
    '</div>' +
  '</div>';
}

async function load() {
  let data;
  try { data = await api('/api/ui/tokens'); } catch (e) { return; }
  if (!data) return;
  const rows = document.getElementById('rows');
  if (data.tokens.length === 0) {
    rows.innerHTML = '<div class="empty">No tokens yet. Create one above.</div>';
  } else {
    rows.innerHTML = data.tokens.map(card).join('');
  }
  rows.querySelectorAll('[data-revoke]').forEach(b => b.onclick = async () => {
    await api('/api/ui/tokens/' + b.dataset.revoke + '/revoke', { method: 'POST' });
    toast('Token revoked'); load();
  });
  rows.querySelectorAll('[data-delete]').forEach(b => b.onclick = async () => {
    if (!confirm('Delete this token permanently?')) return;
    await api('/api/ui/tokens/' + b.dataset.delete, { method: 'DELETE' });
    toast('Token deleted'); load();
  });
}

document.getElementById('create').addEventListener('click', async () => {
  const type = document.getElementById('type').value;
  const body = {
    type: type,
    label: document.getElementById('label').value,
  };
  if (type === 'reusable') {
    body.max_devices = document.getElementById('max_devices').value;
    body.expires_days = document.getElementById('expires_days').value;
  }
  try {
    await api('/api/ui/tokens', { method: 'POST', body: JSON.stringify(body) });
    toast('Token created');
    document.getElementById('label').value = '';
    document.getElementById('max_devices').value = '';
    document.getElementById('expires_days').value = '';
    load();
  } catch (e) { toast(e.message); }
});

load();

async function load() {
  let s;
  try { s = await api('/api/ui/settings'); } catch (e) { return; }
  if (!s) return;
  document.getElementById('retention_days').value = s.retention_days;
  document.getElementById('interval').value = s.interval;
  document.getElementById('auth-state').textContent =
    s.auth_enabled ? 'auth: enabled' : 'auth: disabled (set PEEK_ADMIN_PASSWORD to enable)';

  const st = s.stats || {};
  document.getElementById('stat-servers').textContent = st.servers_managed;
  document.getElementById('stat-installs').textContent = st.install_count;
  document.getElementById('stat-instance').textContent = st.instance_id || '-';
  document.getElementById('stat-version').textContent = s.version || '-';
  document.getElementById('usage_reporting').checked = !!s.usage_reporting;
  document.getElementById('usage-endpoint').textContent = s.usage_endpoint || '-';
}

document.getElementById('save').addEventListener('click', async () => {
  const body = {
    retention_days: document.getElementById('retention_days').value,
    interval: document.getElementById('interval').value,
    usage_reporting: document.getElementById('usage_reporting').checked,
  };
  try {
    await api('/api/ui/settings', { method: 'POST', body: JSON.stringify(body) });
    toast('Settings saved');
  } catch (e) { toast(e.message); }
});

// ---- Alerts ---------------------------------------------------------------
(function () {
  const card = document.getElementById('alerts-card');
  if (!card) return;
  const $ = id => document.getElementById(id);
  function e2(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

  let METRICS = [
    { key: 'cpu', label: 'cpu', unit: '%' }, { key: 'mem', label: 'memory', unit: '%' },
    { key: 'disk', label: 'disk', unit: '%' }, { key: 'temp', label: 'temp', unit: '°C' },
    { key: 'disk_io', label: 'disk i/o', unit: 'MB/s' }, { key: 'net', label: 'network', unit: 'MB/s' },
  ];
  let NODES = [];
  let cfg = { defaults: {}, nodes: {} };
  let pendingSnooze = null, pendingSnoozeClear = false;

  function applySnooze(s) {
    const el = $('al-snooze-state');
    if (!el) return;
    if (s && s.snoozed && s.snooze_until) {
      el.style.color = 'var(--amber)';
      el.textContent = 'snoozed until ' + new Date(s.snooze_until).toLocaleString();
    } else {
      el.style.color = '';
      el.textContent = 'not snoozed';
    }
  }

  function cell(sid, m, val) {
    const v = (val === undefined || val === null) ? '' : val;
    return '<td><input type="number" min="0" step="any" class="al-in" ' +
      'data-sid="' + e2(sid) + '" data-metric="' + m.key + '" value="' + e2(v) + '" ' +
      'placeholder="' + (sid ? 'default' : 'off') + '" /></td>';
  }

  function buildTable() {
    card.querySelector('#al-table thead').innerHTML = '<tr><th>node</th>' +
      METRICS.map(m => '<th>' + e2(m.label) + ' <span class="al-unit">' + e2(m.unit) + '</span></th>').join('') + '</tr>';
    let rows = '<tr class="al-default"><td><strong>all nodes</strong><div class="al-sub">default</div></td>' +
      METRICS.map(m => cell('', m, (cfg.defaults || {})[m.key])).join('') + '</tr>';
    rows += NODES.map(n => {
      const o = (cfg.nodes || {})[n.server_id] || {};
      return '<tr><td>' + e2(n.name) + '<div class="al-sub">' + e2(n.state) + '</div></td>' +
        METRICS.map(m => cell(n.server_id, m, o[m.key])).join('') + '</tr>';
    }).join('');
    card.querySelector('#al-table tbody').innerHTML = rows ||
      '<tr><td colspan="' + (METRICS.length + 1) + '" class="mono-muted" style="padding:12px;">No nodes yet.</td></tr>';
  }

  function collect() {
    const defaults = {}, nodes = {};
    card.querySelectorAll('.al-in').forEach(inp => {
      const v = inp.value.trim();
      if (v === '') return;
      const num = parseFloat(v);
      if (isNaN(num) || num < 0) return;
      const sid = inp.getAttribute('data-sid');
      const metric = inp.getAttribute('data-metric');
      if (sid === '') defaults[metric] = num;
      else { (nodes[sid] = nodes[sid] || {})[metric] = num; }
    });
    const body = {
      enabled: $('al-enabled').checked,
      api_key: $('al-key').value.trim(),
      remove_key: $('al-remove-key').checked,
      from_email: $('al-from').value.trim(),
      to_email: $('al-to').value.trim(),
      cooldown_min: $('al-cooldown').value,
      notify_recovery: $('al-recovery').checked,
      notify_reboot: $('al-reboot').checked,
      defaults, nodes,
    };
    if (pendingSnoozeClear) body.snooze_clear = true;
    else if (pendingSnooze) body.snooze_minutes = pendingSnooze;
    return body;
  }

  function applyHint(s) {
    $('al-key-hint').textContent = s.key_set
      ? ('stored: ' + (s.key_hint || 'key set') + ' — leave blank to keep')
      : 'no key stored';
  }

  async function loadAlerts() {
    let s;
    try { s = await api('/api/ui/alerts'); } catch (e) { return; }
    if (!s) return;
    if (s.metrics && s.metrics.length) METRICS = s.metrics;
    NODES = s.nodes_list || [];
    cfg = { defaults: s.defaults || {}, nodes: s.nodes || {} };
    $('al-enabled').checked = !!s.enabled;
    $('al-from').value = s.from_email || '';
    $('al-to').value = s.to_email || '';
    $('al-cooldown').value = s.cooldown_min || 30;
    $('al-recovery').checked = !!s.notify_recovery;
    $('al-reboot').checked = !!s.notify_reboot;
    applyHint(s);
    applySnooze(s);
    buildTable();
  }

  async function doSave(label) {
    $('al-save-state').textContent = label || 'saving...';
    try {
      const r = await api('/api/ui/alerts', { method: 'POST', body: JSON.stringify(collect()) });
      $('al-key').value = ''; $('al-remove-key').checked = false;
      pendingSnooze = null; pendingSnoozeClear = false;
      if (r) { applyHint(r); applySnooze(r); }
      $('al-save-state').textContent = 'saved';
      toast('Alerts saved');
      setTimeout(() => { $('al-save-state').textContent = ''; }, 2500);
    } catch (e) { $('al-save-state').textContent = ''; toast(e.message); }
  }

  $('al-save').addEventListener('click', () => doSave());

  card.querySelectorAll('[data-snooze]').forEach(b => b.addEventListener('click', () => {
    pendingSnooze = parseInt(b.getAttribute('data-snooze'), 10); pendingSnoozeClear = false;
    doSave('snoozing...');
  }));
  $('al-snooze-clear').addEventListener('click', () => {
    pendingSnoozeClear = true; pendingSnooze = null;
    doSave('clearing...');
  });

  $('al-test').addEventListener('click', async () => {
    const st = $('al-test-state');
    st.style.color = '';
    st.textContent = 'sending...';
    try {
      const r = await api('/api/ui/alerts/test', { method: 'POST', body: JSON.stringify({
        api_key: $('al-key').value.trim(),
        from_email: $('al-from').value.trim(),
        to_email: $('al-to').value.trim(),
      }) });
      if (r && r.ok === false) throw new Error(r.error || 'failed to send');
      st.style.color = 'var(--green)';
      st.textContent = 'sent ✓ — check your inbox';
      toast('Test email sent');
    } catch (e) {
      // Keep the error visible; Resend rejections (e.g. unverified sender) are
      // the usual cause and the user needs to read the full message.
      st.style.color = 'var(--red)';
      st.textContent = e.message || 'failed to send';
      toast(e.message || 'Failed to send');
    }
  });

  loadAlerts();
})();

load();

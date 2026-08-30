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

load();

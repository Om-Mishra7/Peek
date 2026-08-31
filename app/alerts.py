"""Email alerting: per-node thresholds, at-rest key encryption, Resend delivery.

The Resend API key is a user-supplied secret. It is encrypted before it is
written to the database and only ever decrypted server-side to (a) call Resend
and (b) render a masked hint for the settings UI. It is never returned to the
browser in full.
"""
import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from .config import Config
from .util import now_utc, is_online, as_aware, human_uptime


# --------------------------------------------------------------------------- metrics
# key -> (label, unit). Percentages compare directly; disk_io/net thresholds are
# entered in MB/s and compared against byte/s rates (x 1e6); temp is in Celsius.
METRICS = [
    ("cpu", "cpu", "%"),
    ("mem", "memory", "%"),
    ("disk", "disk", "%"),
    ("temp", "temp", "°C"),
    ("disk_io", "disk i/o", "MB/s"),
    ("net", "network", "MB/s"),
]
METRIC_KEYS = [m[0] for m in METRICS]
METRICS_PUBLIC = [{"key": k, "label": l, "unit": u} for (k, l, u) in METRICS]
_RATE_KEYS = ("disk_io", "net")


# --------------------------------------------------------------------------- crypto
def _master_key():
    return hashlib.sha256((Config.SECRET_KEY or "").encode("utf-8")).digest()


def _fernet():
    from cryptography.fernet import Fernet  # optional dependency
    return Fernet(base64.urlsafe_b64encode(_master_key()))


def _keystream(nonce, n):
    out = b""
    ctr = 0
    while len(out) < n:
        out += hmac.new(_master_key(), nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
        ctr += 1
    return out[:n]


def _xor_encrypt(plaintext):
    data = plaintext.encode("utf-8")
    nonce = secrets.token_bytes(16)
    ks = _keystream(nonce, len(data))
    ct = bytes(a ^ b for a, b in zip(data, ks))
    tag = hmac.new(_master_key(), nonce + ct, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")


def _xor_decrypt(token):
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, tag, ct = raw[:16], raw[16:32], raw[32:]
    exp = hmac.new(_master_key(), nonce + ct, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, exp):
        return None
    ks = _keystream(nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


def encrypt_secret(plaintext):
    """Encrypt a secret for storage. Prefers Fernet; falls back to an
    HMAC-keystream cipher so the feature works without the cryptography package."""
    if not plaintext:
        return None
    try:
        return "f1:" + _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")
    except Exception:
        return "x1:" + _xor_encrypt(plaintext)


def decrypt_secret(token):
    if not token:
        return None
    try:
        if token.startswith("f1:"):
            return _fernet().decrypt(token[3:].encode("ascii")).decode("utf-8")
        if token.startswith("x1:"):
            return _xor_decrypt(token[3:])
        return token  # legacy plaintext
    except Exception:
        return None


# --------------------------------------------------------------------------- config
def _num_or_none(v):
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def clean_thresholds(d):
    """Normalise a threshold dict to {metric: number} dropping blanks/invalids."""
    d = d or {}
    out = {}
    for k in METRIC_KEYS:
        n = _num_or_none(d.get(k))
        if n is not None:
            out[k] = n
    return out


def thresholds_for(cfg, server_id):
    """Effective thresholds for a node: per-node override, else the default row."""
    defaults = cfg.get("defaults") or {}
    override = (cfg.get("nodes") or {}).get(server_id) or {}
    out = {}
    for k in METRIC_KEYS:
        v = override.get(k)
        if v is None or v == "":
            v = defaults.get(k)
        out[k] = _num_or_none(v)
    return out


def metric_values(latest):
    """Current values per metric from a node's latest snapshot (byte/s for rates)."""
    latest = latest or {}
    temp = None
    for t in latest.get("temps") or []:
        c = t.get("current")
        if c is not None:
            temp = c if temp is None else max(temp, c)
    return {
        "cpu": latest.get("cpu_percent"),
        "mem": latest.get("mem_percent"),
        "disk": latest.get("disk_percent"),
        "temp": temp,
        "disk_io": (latest.get("disk_read_rate") or 0) + (latest.get("disk_write_rate") or 0),
        "net": (latest.get("net_recv_rate") or 0) + (latest.get("net_sent_rate") or 0),
    }


def public_cfg(cfg):
    """Config safe to hand to the browser: the raw key is replaced by a hint."""
    cfg = cfg or {}
    key = decrypt_secret(cfg.get("api_key_enc")) if cfg.get("api_key_enc") else None
    hint = None
    if key:
        hint = ("re_••••" + key[-4:]) if len(key) >= 4 else "key set"
    snooze_until = cfg.get("snooze_until")
    snoozed = _is_snoozed(cfg, now_utc())
    return {
        "enabled": bool(cfg.get("enabled")),
        "from_email": cfg.get("from_email") or "",
        "to_email": cfg.get("to_email") or "",
        "cooldown_min": int(cfg.get("cooldown_min") or 30),
        "notify_recovery": bool(cfg.get("notify_recovery")),
        "notify_reboot": bool(cfg.get("notify_reboot")),
        "snooze_until": snooze_until,
        "snoozed": snoozed,
        "key_set": bool(key),
        "key_hint": hint,
        "defaults": cfg.get("defaults") or {},
        "nodes": cfg.get("nodes") or {},
    }


def _is_snoozed(cfg, now):
    su = (cfg or {}).get("snooze_until")
    if not su:
        return False
    try:
        dt = datetime.fromisoformat(su)
    except (TypeError, ValueError):
        return False
    dt = as_aware(dt)
    return dt is not None and now < dt


# --------------------------------------------------------------------------- email
def send_email(api_key, from_addr, to_addr, subject, html):
    """Send one email through Resend. Returns (ok, message)."""
    payload = json.dumps({
        "from": from_addr,
        "to": [to_addr],
        "subject": subject,
        "html": html,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        method="POST",
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            # Resend's edge (error 1010) rejects requests without a User-Agent.
            "User-Agent": "peek-alerts/1.0 (+https://github.com/Om-Mishra7/Peek)",
        },
    )
    try:
        resp = urllib.request.urlopen(req, timeout=20)
        return True, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400] if hasattr(e, "read") else ""
        return False, "Resend returned HTTP %s. %s" % (e.code, detail)
    except (urllib.error.URLError, OSError) as e:
        return False, "Could not reach Resend: %s" % e


def _fmt_val(k, v):
    if k in _RATE_KEYS:
        return "%.2f MB/s" % (v / 1e6)
    if k == "temp":
        return "%.1f °C" % v
    return "%.1f%%" % v


def _fmt_limit(k, limit):
    if k in _RATE_KEYS:
        return "%.2f MB/s" % limit
    if k == "temp":
        return "%.1f °C" % limit
    return "%g%%" % limit


def _label(k):
    for key, label, _ in METRICS:
        if key == k:
            return label
    return k


_FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
         "sans-serif")


def _bmc_url():
    return "https://www.buymeacoffee.com/%s" % (Config.BMC_ID or "")


def _logo_html():
    base = (getattr(Config, "PUBLIC_URL", "") or "").rstrip("/")
    if base:
        return ("<img src='%s/static/img/peek-logo.png' alt='Peek' height='26' "
                "style='height:26px;width:auto;display:block;border:0;' />" % base)
    return ("<span style='font-size:20px;font-weight:700;color:#ffffff;"
            "letter-spacing:0.5px;font-family:%s;'>peek</span>" % _FONT)


def _email_shell(intro_html, body_html):
    """Wrap email content in a responsive, logo-headed card with a BMC footer."""
    return (
        "<div style='background:#f4f4f5;padding:24px 12px;font-family:%(font)s;'>"
        "<div style='max-width:560px;margin:0 auto;background:#ffffff;"
        "border:1px solid #e5e7eb;border-radius:12px;overflow:hidden;'>"
        "<div style='background:#0a0a0a;padding:20px 24px;'>%(logo)s</div>"
        "<div style='padding:24px;color:#111827;font-size:14px;line-height:1.5;'>"
        "%(intro)s%(body)s</div>"
        "<div style='padding:18px 24px;background:#fafafa;border-top:1px solid #eee;"
        "color:#9ca3af;font-size:12px;'>"
        "Sent by Peek &middot; adjust thresholds in Settings &rarr; Alerts."
        "<div style='margin-top:14px;'>"
        "<a href='%(bmc)s' style='display:inline-block;background:#FF813F;color:#ffffff;"
        "text-decoration:none;padding:9px 16px;border-radius:8px;font-size:12px;"
        "font-weight:600;'>&#9749; Buy me a coffee</a></div></div>"
        "</div></div>"
    ) % {
        "font": _FONT,
        "logo": _logo_html(),
        "intro": intro_html,
        "body": body_html,
        "bmc": _bmc_url(),
    }


def _render_email(breaches):
    rows = []
    for srv, k, v, limit in breaches:
        name = srv.get("name") or srv.get("hostname") or srv.get("server_id")
        rows.append(
            "<tr>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;font-weight:600;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#374151;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#dc2626;font-weight:700;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#9ca3af;'>%s</td>"
            "</tr>" % (name, _label(k), _fmt_val(k, v), "&gt; " + _fmt_limit(k, limit))
        )
    n = len(breaches)
    intro = (
        "<h1 style='margin:0 0 6px;font-size:18px;color:#111827;'>Threshold alert</h1>"
        "<p style='color:#6b7280;margin:0 0 18px;font-size:13px;'>"
        "%d breach%s detected across your fleet.</p>"
    ) % (n, "es" if n != 1 else "")
    table = (
        "<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>node</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>metric</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>current</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>threshold</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )
    return _email_shell(intro, table)


def _render_recovery_email(recoveries):
    rows = []
    for srv, k, v, limit in recoveries:
        name = srv.get("name") or srv.get("hostname") or srv.get("server_id")
        rows.append(
            "<tr>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;font-weight:600;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#374151;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#059669;font-weight:700;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#9ca3af;'>%s</td>"
            "</tr>" % (name, _label(k), _fmt_val(k, v), "&le; " + _fmt_limit(k, limit))
        )
    n = len(recoveries)
    intro = (
        "<h1 style='margin:0 0 6px;font-size:18px;color:#111827;'>Recovered</h1>"
        "<p style='color:#6b7280;margin:0 0 18px;font-size:13px;'>"
        "%d metric%s dropped back below threshold.</p>"
    ) % (n, "s" if n != 1 else "")
    table = (
        "<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>node</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>metric</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>now</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>threshold</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )
    return _email_shell(intro, table)


def test_email_html():
    intro = (
        "<h1 style='margin:0 0 6px;font-size:18px;color:#111827;'>Test alert</h1>"
        "<p style='color:#6b7280;margin:0;font-size:13px;'>"
        "Your Resend key, sender and recipient are configured correctly. "
        "Real alerts will look just like this &mdash; with a table of the nodes and "
        "metrics that crossed their thresholds.</p>"
    )
    return _email_shell(intro, "")


# --------------------------------------------------------------------------- cooldown
def _state_id(scope, server_id, metric):
    return "%s|%s|%s" % (scope or "_", server_id, metric)


def _cooldown_elapsed(state, now, cooldown):
    last = as_aware(state.get("last_fired")) if state else None
    if not last:
        return True
    return (now - last).total_seconds() >= cooldown


def _set_state(db, scope, server_id, metric, now, active):
    db.alert_state.update_one(
        {"_id": _state_id(scope, server_id, metric)},
        {"$set": {"last_fired": now, "active": bool(active)}},
        upsert=True,
    )


def _reboot_check(db, scope, server_id, uptime, now, cooldown):
    """Track a node's uptime; report a reboot when uptime jumps backwards.
    Debounced per node by the cooldown. Returns True if this is a fresh reboot."""
    key = {"_id": _state_id(scope, server_id, "__reboot")}
    st = db.alert_state.find_one(key)
    prev = st.get("uptime") if st else None
    rebooted = prev is not None and uptime is not None and (uptime + 5) < prev
    fire = False
    if rebooted:
        last = as_aware(st.get("last_fired")) if st else None
        if (not last) or (now - last).total_seconds() >= cooldown:
            fire = True
    update = {"uptime": uptime}
    if fire:
        update["last_fired"] = now
    db.alert_state.update_one(key, {"$set": update}, upsert=True)
    return fire


def _render_reboot_email(reboots):
    rows = []
    for srv in reboots:
        name = srv.get("name") or srv.get("hostname") or srv.get("server_id")
        up = human_uptime((srv.get("latest") or {}).get("uptime_seconds"))
        rows.append(
            "<tr>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;font-weight:600;'>%s</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#dc2626;font-weight:700;'>restarted</td>"
            "<td style='padding:10px 12px;border-bottom:1px solid #f0f0f0;color:#9ca3af;'>up %s</td>"
            "</tr>" % (name, up)
        )
    n = len(reboots)
    intro = (
        "<h1 style='margin:0 0 6px;font-size:18px;color:#111827;'>Node reboot</h1>"
        "<p style='color:#6b7280;margin:0 0 18px;font-size:13px;'>"
        "%d node%s came back with a reset uptime.</p>"
    ) % (n, "s" if n != 1 else "")
    table = (
        "<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>node</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>event</th>"
        "<th style='text-align:left;padding:8px 12px;border-bottom:2px solid #e5e7eb;color:#6b7280;font-size:11px;text-transform:uppercase;letter-spacing:0.4px;'>now</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )
    return _email_shell(intro, table)


# --------------------------------------------------------------------------- evaluate
def evaluate(db, cfg, servers, interval, scope):
    """Check each online node against its thresholds. Emails a digest of new/renewed
    breaches, and (if enabled) a digest of metrics that recovered. Honours a global
    snooze window. Best-effort; never raises."""
    cfg = cfg or {}
    if not cfg.get("enabled"):
        return
    key = decrypt_secret(cfg.get("api_key_enc"))
    frm = (cfg.get("from_email") or "").strip()
    to = (cfg.get("to_email") or "").strip()
    if not (key and frm and to):
        return

    cooldown = max(1, int(cfg.get("cooldown_min") or 30)) * 60
    now = now_utc()
    snoozed = _is_snoozed(cfg, now)
    notify_recovery = bool(cfg.get("notify_recovery"))
    notify_reboot = bool(cfg.get("notify_reboot"))
    breaches = []
    recoveries = []
    reboots = []
    for srv in servers:
        if not is_online(srv, interval):
            continue
        sid = srv.get("server_id")
        if notify_reboot:
            up = (srv.get("latest") or {}).get("uptime_seconds")
            if _reboot_check(db, scope, sid, up, now, cooldown) and not snoozed:
                reboots.append(srv)
        th = thresholds_for(cfg, sid)
        vals = metric_values(srv.get("latest"))
        for k in METRIC_KEYS:
            limit = th.get(k)
            if limit is None:
                continue
            v = vals.get(k)
            if v is None:
                continue
            cmp_limit = limit * 1e6 if k in _RATE_KEYS else limit
            state = db.alert_state.find_one({"_id": _state_id(scope, sid, k)})
            active = bool(state and state.get("active"))
            if v > cmp_limit:
                if snoozed:
                    continue
                if (not active) or _cooldown_elapsed(state, now, cooldown):
                    breaches.append((srv, k, v, limit))
                    _set_state(db, scope, sid, k, now, True)
            elif active:
                # Recovered: clear the active flag regardless, notify if configured.
                recoveries.append((srv, k, v, limit))
                _set_state(db, scope, sid, k, now, False)

    if breaches:
        subject = "Peek alert: %d threshold breach%s" % (
            len(breaches), "es" if len(breaches) != 1 else "")
        send_email(key, frm, to, subject, _render_email(breaches))
    if recoveries and notify_recovery and not snoozed:
        subject = "Peek recovered: %d metric%s back to normal" % (
            len(recoveries), "s" if len(recoveries) != 1 else "")
        send_email(key, frm, to, subject, _render_recovery_email(recoveries))
    if reboots:
        subject = "Peek: %d node reboot%s detected" % (
            len(reboots), "s" if len(reboots) != 1 else "")
        send_email(key, frm, to, subject, _render_reboot_email(reboots))

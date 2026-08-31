"""Web UI: dashboard, node views, token and settings management, JSON feeds."""
import json as _json
from datetime import timedelta, datetime
from functools import wraps

from bson import ObjectId
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    jsonify,
    abort,
    Response,
    stream_with_context,
)

from .config import Config
from .cache import cache_get, cache_set
from .db import get_db, get_settings
from . import alerts
from .util import (
    now_utc,
    gen_token,
    unique_token,
    node_state,
    is_online,
    human_bytes,
    human_uptime,
    primary_ip,
    as_aware,
)

ui_bp = Blueprint("ui", __name__)


# --------------------------------------------------------------------------- auth
def auth_enabled():
    return bool(Config.ADMIN_PASSWORD)


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if auth_enabled() and not session.get("authed"):
            if request.path.startswith("/api/ui"):
                return jsonify({"error": "unauthorized"}), 401
            return redirect(url_for("ui.login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


@ui_bp.route("/login", methods=["GET", "POST"])
def login():
    if not auth_enabled():
        return redirect(url_for("ui.dashboard"))
    error = None
    if request.method == "POST":
        if request.form.get("password") == Config.ADMIN_PASSWORD:
            session["authed"] = True
            return redirect(request.args.get("next") or url_for("ui.dashboard"))
        error = "Incorrect password."
    return render_template("login.html", error=error)


@ui_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("ui.login"))


# -------------------------------------------------------------------------- pages
@ui_bp.route("/")
@login_required
def dashboard():
    return render_template("dashboard.html", active="dashboard")


@ui_bp.route("/nodes")
@login_required
def nodes():
    return render_template("nodes.html", active="nodes")


@ui_bp.route("/nodes/<server_id>")
@login_required
def node_detail(server_id):
    server = get_db().servers.find_one({"server_id": server_id})
    if not server:
        abort(404)
    return render_template("node_detail.html", active="nodes", server_id=server_id,
                           name=server.get("name"))


@ui_bp.route("/tokens")
@login_required
def tokens():
    return render_template("tokens.html", active="tokens")


@ui_bp.route("/settings")
@login_required
def settings_page():
    return render_template("settings.html", active="settings")


# --------------------------------------------------------------------- json feeds
def _summarise(server, interval):
    latest = server.get("latest") or {}
    static = server.get("static_info") or {}
    last_seen = as_aware(server.get("last_seen"))
    return {
        "server_id": server.get("server_id"),
        "name": server.get("name"),
        "hostname": server.get("hostname"),
        "state": node_state(server, interval),
        "cpu_percent": round(latest.get("cpu_percent", 0) or 0, 1),
        "mem_percent": round(latest.get("mem_percent", 0) or 0, 1),
        "disk_percent": round(latest.get("disk_percent", 0) or 0, 1),
        "cores": static.get("cpu_cores"),
        "mem_total": static.get("total_memory_bytes"),
        "uptime": human_uptime(latest.get("uptime_seconds")),
        "os": static.get("os_pretty"),
        "ip": primary_ip(latest),
        "last_seen": last_seen.isoformat() if last_seen else None,
    }


@ui_bp.route("/api/ui/overview")
@login_required
def overview():
    db = get_db()
    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    servers = list(db.servers.find())

    # Sort by name so the list does not reshuffle between refreshes.
    summaries = sorted(
        (_summarise(s, interval) for s in servers),
        key=lambda n: (n.get("name") or "").lower(),
    )

    total_nodes = len(servers)
    online_nodes = sum(1 for s in servers if is_online(s, interval))
    total_cores = 0
    total_mem = 0
    total_disk = 0
    total_disk_free = 0
    used_mem = 0
    cpu_load_sum = 0.0
    online_for_cpu = 0
    net_in = net_out = disk_read = disk_write = 0.0

    for s in servers:
        static = s.get("static_info") or {}
        latest = s.get("latest") or {}
        total_cores += static.get("cpu_cores") or 0
        total_mem += static.get("total_memory_bytes") or 0
        total_disk += latest.get("disk_total") or 0
        total_disk_free += latest.get("disk_free") or 0
        if is_online(s, interval):
            used_mem += latest.get("mem_used") or 0
            cpu_load_sum += latest.get("cpu_percent") or 0
            online_for_cpu += 1
            net_in += latest.get("net_recv_rate") or 0
            net_out += latest.get("net_sent_rate") or 0
            disk_read += latest.get("disk_read_rate") or 0
            disk_write += latest.get("disk_write_rate") or 0

    agg_cpu = round(cpu_load_sum / online_for_cpu, 1) if online_for_cpu else 0
    agg_mem = round((used_mem / total_mem * 100), 1) if total_mem else 0

    return jsonify(
        {
            "totals": {
                "total_nodes": total_nodes,
                "online_nodes": online_nodes,
                "offline_nodes": total_nodes - online_nodes,
                "total_cores": total_cores,
                "total_memory": total_mem,
                "total_memory_h": human_bytes(total_mem),
                "total_disk": total_disk,
                "total_disk_h": human_bytes(total_disk),
                "total_disk_free": total_disk_free,
                "total_disk_free_h": human_bytes(total_disk_free),
                "agg_cpu": agg_cpu,
                "agg_mem": agg_mem,
                "used_memory_h": human_bytes(used_mem),
                "net_in_rate": net_in,
                "net_out_rate": net_out,
                "net_in_h": human_bytes(net_in) + "/s",
                "net_out_h": human_bytes(net_out) + "/s",
                "disk_read_rate": disk_read,
                "disk_write_rate": disk_write,
                "disk_read_h": human_bytes(disk_read) + "/s",
                "disk_write_h": human_bytes(disk_write) + "/s",
            },
            "nodes": summaries,
            "warn_threshold": Config.WARN_THRESHOLD,
        }
    )


def _cached_aggregate(db, match, minutes, key):
    """Cache the aggregated series (Redis if configured, else in-process) for
    roughly one bucket, so repeated polls and multiple viewers do not recompute
    it every time."""
    bin_min = max(1, round(minutes / 90))
    ttl = max(20, min(bin_min * 60 * 0.8, 1800))
    ckey = "peek:agg:" + key
    cached = cache_get(ckey)
    if cached is not None:
        return cached
    data = _aggregate_history(db, match, minutes)
    cache_set(ckey, data, ttl)
    return data


def _aggregate_history(db, match, minutes):
    """Bucket telemetry into a fleet-wide time series for the dashboard graphs."""
    bin_min = max(1, round(minutes / 90))
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {"b": {"$dateTrunc": {"date": "$ts", "unit": "minute", "binSize": bin_min}},
                    "s": "$server_id"},
            "cpu": {"$avg": "$cpu_percent"}, "mem": {"$avg": "$mem_percent"},
            "disk": {"$avg": "$disk_percent"}, "load": {"$avg": "$load1"},
            "nin": {"$avg": "$net_recv_rate"}, "nout": {"$avg": "$net_sent_rate"},
            "dr": {"$avg": "$disk_read_rate"}, "dw": {"$avg": "$disk_write_rate"},
        }},
        {"$group": {
            "_id": "$_id.b",
            "cpu": {"$avg": "$cpu"}, "mem": {"$avg": "$mem"}, "disk": {"$avg": "$disk"},
            "load": {"$avg": "$load"}, "nodes": {"$sum": 1},
            "nin": {"$sum": "$nin"}, "nout": {"$sum": "$nout"},
            "dr": {"$sum": "$dr"}, "dw": {"$sum": "$dw"},
        }},
        {"$sort": {"_id": 1}},
    ]
    out = []
    for r in db.telemetry.aggregate(pipeline):
        out.append({
            "ts": as_aware(r["_id"]).isoformat() if r.get("_id") else None,
            "cpu": round(r.get("cpu") or 0, 1),
            "mem": round(r.get("mem") or 0, 1),
            "disk": round(r.get("disk") or 0, 1),
            "load": round(r.get("load") or 0, 2),
            "nodes": r.get("nodes") or 0,
            "net_in": r.get("nin") or 0,
            "net_out": r.get("nout") or 0,
            "disk_read": r.get("dr") or 0,
            "disk_write": r.get("dw") or 0,
        })
    return out


@ui_bp.route("/api/ui/overview/history")
@login_required
def overview_history():
    db = get_db()
    minutes = int(request.args.get("minutes", 60))
    minutes = max(15, min(minutes, 60 * 24 * 30))
    since = now_utc() - timedelta(minutes=minutes)
    data = _cached_aggregate(db, {"ts": {"$gte": since}}, minutes, "global:%d" % minutes)
    return jsonify({"history": data})


def _aggregate_history_by_node(db, match, minutes):
    """Bucket telemetry into one time series per node for the dashboard graphs."""
    bin_min = max(1, round(minutes / 90))
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {"b": {"$dateTrunc": {"date": "$ts", "unit": "minute", "binSize": bin_min}},
                    "s": "$server_id"},
            "cpu": {"$avg": "$cpu_percent"}, "mem": {"$avg": "$mem_percent"},
            "disk": {"$avg": "$disk_percent"}, "load": {"$avg": "$load1"},
            "nin": {"$avg": "$net_recv_rate"}, "nout": {"$avg": "$net_sent_rate"},
            "dr": {"$avg": "$disk_read_rate"}, "dw": {"$avg": "$disk_write_rate"},
        }},
        {"$sort": {"_id.b": 1}},
        {"$group": {
            "_id": "$_id.s",
            "points": {"$push": {
                "ts": "$_id.b", "cpu": "$cpu", "mem": "$mem", "disk": "$disk",
                "load": "$load", "nin": "$nin", "nout": "$nout", "dr": "$dr", "dw": "$dw",
            }},
        }},
    ]
    series = []
    for r in db.telemetry.aggregate(pipeline):
        pts = []
        for p in r.get("points") or []:
            pts.append({
                "ts": as_aware(p["ts"]).isoformat() if p.get("ts") else None,
                "cpu": round(p.get("cpu") or 0, 1),
                "mem": round(p.get("mem") or 0, 1),
                "disk": round(p.get("disk") or 0, 1),
                "load": round(p.get("load") or 0, 2),
                "net_in": p.get("nin") or 0,
                "net_out": p.get("nout") or 0,
                "disk_read": p.get("dr") or 0,
                "disk_write": p.get("dw") or 0,
            })
        series.append({"server_id": r["_id"], "points": pts})
    return series


@ui_bp.route("/api/ui/overview/history_by_node")
@login_required
def overview_history_by_node():
    db = get_db()
    minutes = int(request.args.get("minutes", 60))
    minutes = max(15, min(minutes, 60 * 24 * 30))
    since = now_utc() - timedelta(minutes=minutes)
    ckey = "peek:aggnode:global:%d" % minutes
    series = cache_get(ckey)
    if series is None:
        series = _aggregate_history_by_node(db, {"ts": {"$gte": since}}, minutes)
        bin_min = max(1, round(minutes / 90))
        cache_set(ckey, series, max(20, min(bin_min * 60 * 0.8, 1800)))
    names = {}
    for s in db.servers.find({}, {"server_id": 1, "name": 1, "hostname": 1}):
        names[s["server_id"]] = s.get("name") or s.get("hostname") or s["server_id"]
    for s in series:
        s["name"] = names.get(s["server_id"], s["server_id"])
    series = [s for s in series if s["server_id"] in names]
    series.sort(key=lambda s: str(s["name"]).lower())
    return jsonify({"series": series})


@ui_bp.route("/api/ui/nodes/<server_id>")
@login_required
def node_feed(server_id):
    db = get_db()
    server = db.servers.find_one({"server_id": server_id})
    if not server:
        return jsonify({"error": "not found"}), 404

    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    minutes = int(request.args.get("minutes", 60))
    minutes = max(5, min(minutes, 60 * 24 * 30))
    since = now_utc() - timedelta(minutes=minutes)

    # Exclude the process snapshot from the graph feed to keep it light; the
    # history scrubber fetches processes on demand via the snapshot endpoint.
    history = list(
        db.telemetry.find(
            {"server_id": server_id, "ts": {"$gte": since}},
            {"_id": 0, "top_processes": 0},
        ).sort("ts", 1)
    )
    for h in history:
        h["ts"] = as_aware(h["ts"]).isoformat()

    latest = server.get("latest") or {}
    static = server.get("static_info") or {}
    last_seen = as_aware(server.get("last_seen"))
    first_seen = as_aware(server.get("first_seen"))

    return jsonify(
        {
            "server_id": server_id,
            "name": server.get("name"),
            "hostname": server.get("hostname"),
            "state": node_state(server, interval),
            "static": static,
            "static_view": {
                "os": static.get("os_pretty"),
                "kernel": static.get("kernel"),
                "arch": static.get("arch"),
                "cpu_model": static.get("cpu_model"),
                "cpu_cores": static.get("cpu_cores"),
                "cpu_physical": static.get("cpu_physical"),
                "memory": human_bytes(static.get("total_memory_bytes")),
                "swap": human_bytes(static.get("total_swap_bytes")),
                "python": static.get("python_version"),
                "ip": primary_ip(latest),
            },
            "latest": latest,
            "warn_threshold": Config.WARN_THRESHOLD,
            "first_seen": first_seen.isoformat() if first_seen else None,
            "last_seen": last_seen.isoformat() if last_seen else None,
            "history": history,
            "helpers": {
                "mem_total_h": human_bytes(static.get("total_memory_bytes")),
                "uptime_h": human_uptime(latest.get("uptime_seconds")),
            },
        }
    )


@ui_bp.route("/api/ui/nodes/<server_id>/snapshot")
@login_required
def node_snapshot(server_id):
    """Return the process snapshot captured at (or just before) a timestamp."""
    db = get_db()
    if not db.servers.find_one({"server_id": server_id}, {"_id": 1}):
        return jsonify({"error": "not found"}), 404
    ts_arg = request.args.get("ts")
    query = {"server_id": server_id}
    if ts_arg:
        try:
            target = datetime.fromisoformat(ts_arg.replace("Z", "+00:00"))
            query["ts"] = {"$lte": target}
        except ValueError:
            pass
    doc = db.telemetry.find_one(query, sort=[("ts", -1)])
    if not doc:
        return jsonify({"processes": [], "ts": None})
    return jsonify(
        {
            "ts": as_aware(doc.get("ts")).isoformat() if doc.get("ts") else None,
            "cpu_percent": doc.get("cpu_percent"),
            "mem_percent": doc.get("mem_percent"),
            "processes": doc.get("top_processes") or [],
        }
    )


@ui_bp.route("/api/ui/nodes/<server_id>/process_history")
@login_required
def process_history(server_id):
    """Top processes' CPU% over time, one series per process, for the graph."""
    db = get_db()
    if not db.servers.find_one({"server_id": server_id}, {"_id": 1}):
        return jsonify({"error": "not found"}), 404
    minutes = int(request.args.get("minutes", 60))
    minutes = max(15, min(minutes, 60 * 24 * 30))
    since = now_utc() - timedelta(minutes=minutes)
    bin_min = max(1, round(minutes / 90))
    pipeline = [
        {"$match": {"server_id": server_id, "ts": {"$gte": since}}},
        {"$unwind": "$top_processes"},
        {"$group": {
            "_id": {"b": {"$dateTrunc": {"date": "$ts", "unit": "minute", "binSize": bin_min}},
                    "n": "$top_processes.name"},
            "cpu": {"$avg": "$top_processes.cpu"},
        }},
        {"$sort": {"_id.b": 1}},
    ]
    by_name = {}
    for r in db.telemetry.aggregate(pipeline):
        n = r["_id"]["n"] or "?"
        b = as_aware(r["_id"]["b"])
        by_name.setdefault(n, []).append({"ts": b.isoformat(), "cpu": round(r.get("cpu") or 0, 1)})
    names = sorted(by_name, key=lambda n: max(p["cpu"] for p in by_name[n]), reverse=True)[:6]
    return jsonify({"series": [{"name": n, "points": by_name[n]} for n in names]})


@ui_bp.route("/api/ui/nodes/<server_id>/rename", methods=["POST"])
@login_required
def rename_node(server_id):
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    name = name[:64]
    res = get_db().servers.update_one(
        {"server_id": server_id}, {"$set": {"name": name}}
    )
    if not res.matched_count:
        return jsonify({"error": "not found"}), 404
    return jsonify({"ok": True, "name": name})


@ui_bp.route("/api/ui/nodes/<server_id>", methods=["DELETE"])
@login_required
def delete_node(server_id):
    db = get_db()
    db.servers.delete_one({"server_id": server_id})
    db.telemetry.delete_many({"server_id": server_id})
    return jsonify({"ok": True})


# ------------------------------------------------------------------------- tokens
def _token_view(t, base_url):
    expires_at = as_aware(t.get("expires_at"))
    max_devices = t.get("max_devices")
    used = t.get("used_count", 0)
    status = "active"
    if t.get("revoked"):
        status = "revoked"
    elif expires_at and now_utc() > expires_at:
        status = "expired"
    elif t.get("type") == "one_time" and used >= 1:
        status = "used"
    elif max_devices and used >= max_devices:
        status = "exhausted"
    install_cmd = (
        f"curl -sSL {base_url}/install.sh | sudo bash -s -- --token {t['token']}"
    )
    return {
        "id": str(t["_id"]),
        "token": t["token"],
        "label": t.get("label", ""),
        "type": t.get("type"),
        "max_devices": max_devices,
        "used_count": used,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "status": status,
        "install_cmd": install_cmd,
    }


def _base_url():
    scheme = request.headers.get("X-Forwarded-Proto") or request.scheme
    host = request.headers.get("X-Forwarded-Host") or request.host
    return f"{scheme}://{host}"


@ui_bp.route("/api/ui/tokens", methods=["GET"])
@login_required
def list_tokens():
    db = get_db()
    base = _base_url()
    items = [
        _token_view(t, base) for t in db.tokens.find().sort("_id", -1)
    ]
    return jsonify({"tokens": items})


@ui_bp.route("/api/ui/tokens", methods=["POST"])
@login_required
def create_token():
    data = request.get_json(silent=True) or {}
    ttype = data.get("type", "one_time")
    if ttype not in ("one_time", "reusable"):
        return jsonify({"error": "invalid type"}), 400

    doc = {
        "token": unique_token(get_db().tokens),
        "label": (data.get("label") or "").strip(),
        "type": ttype,
        "used_count": 0,
        "used_by": [],
        "revoked": False,
        "created_at": now_utc(),
        "max_devices": None,
        "expires_at": None,
    }

    if ttype == "reusable":
        max_devices = data.get("max_devices")
        if max_devices not in (None, "", 0):
            try:
                doc["max_devices"] = max(1, int(max_devices))
            except (TypeError, ValueError):
                return jsonify({"error": "invalid device limit"}), 400
        expires_days = data.get("expires_days")
        if expires_days not in (None, "", 0):
            try:
                doc["expires_at"] = now_utc() + timedelta(days=max(1, int(expires_days)))
            except (TypeError, ValueError):
                return jsonify({"error": "invalid expiry"}), 400

    get_db().tokens.insert_one(doc)
    return jsonify(_token_view(doc, _base_url()))


@ui_bp.route("/api/ui/tokens/<token_id>/revoke", methods=["POST"])
@login_required
def revoke_token(token_id):
    try:
        oid = ObjectId(token_id)
    except Exception:
        return jsonify({"error": "invalid id"}), 400
    get_db().tokens.update_one({"_id": oid}, {"$set": {"revoked": True}})
    return jsonify({"ok": True})


@ui_bp.route("/api/ui/tokens/<token_id>", methods=["DELETE"])
@login_required
def delete_token(token_id):
    try:
        oid = ObjectId(token_id)
    except Exception:
        return jsonify({"error": "invalid id"}), 400
    get_db().tokens.delete_one({"_id": oid})
    return jsonify({"ok": True})


# ----------------------------------------------------------------------- settings
@ui_bp.route("/api/ui/settings", methods=["GET"])
@login_required
def get_settings_feed():
    s = get_settings()
    servers_managed = get_db().servers.count_documents({})
    return jsonify(
        {
            "retention_days": s.get("retention_days", Config.DEFAULT_RETENTION_DAYS),
            "interval": s.get("interval", Config.DEFAULT_INTERVAL),
            "auth_enabled": auth_enabled(),
            "contact_email": Config.CONTACT_EMAIL,
            "usage_reporting": s.get("usage_reporting", Config.USAGE_REPORTING_DEFAULT),
            "usage_endpoint": Config.USAGE_ENDPOINT,
            "version": Config.VERSION,
            "stats": {
                "instance_id": s.get("instance_id"),
                "servers_managed": servers_managed,
                "install_count": s.get("install_count", 0),
            },
        }
    )


@ui_bp.route("/api/ui/settings", methods=["POST"])
@login_required
def update_settings():
    data = request.get_json(silent=True) or {}
    update = {}
    if "retention_days" in data:
        try:
            update["retention_days"] = max(1, int(data["retention_days"]))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid retention"}), 400
    if "interval" in data:
        try:
            update["interval"] = max(2, int(data["interval"]))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid interval"}), 400
    if "usage_reporting" in data:
        update["usage_reporting"] = bool(data["usage_reporting"])
    if update:
        get_db().settings.update_one({"_id": "global"}, {"$set": update}, upsert=True)
    return jsonify({"ok": True, **update})


# ------------------------------------------------------------------------- alerts
def _alerts_cfg():
    return (get_settings() or {}).get("alerts") or {}


def _save_alerts_cfg(cfg):
    get_db().settings.update_one({"_id": "global"}, {"$set": {"alerts": cfg}}, upsert=True)


@ui_bp.route("/api/ui/alerts")
@login_required
def alerts_get():
    db = get_db()
    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    nodes = []
    for s in db.servers.find({}, {"server_id": 1, "name": 1, "hostname": 1,
                                  "last_seen": 1, "latest.cpu_percent": 1,
                                  "latest.mem_percent": 1}):
        nodes.append({
            "server_id": s["server_id"],
            "name": s.get("name") or s.get("hostname") or s["server_id"],
            "state": node_state(s, interval),
        })
    nodes.sort(key=lambda n: str(n["name"]).lower())
    out = alerts.public_cfg(_alerts_cfg())
    out["metrics"] = alerts.METRICS_PUBLIC
    out["nodes_list"] = nodes
    return jsonify(out)


@ui_bp.route("/api/ui/alerts", methods=["POST"])
@login_required
def alerts_save():
    data = request.get_json(silent=True) or {}
    cfg = _alerts_cfg()
    cfg["enabled"] = bool(data.get("enabled"))
    cfg["from_email"] = (data.get("from_email") or "").strip()[:200]
    cfg["to_email"] = (data.get("to_email") or "").strip()[:200]
    try:
        cfg["cooldown_min"] = max(1, min(int(data.get("cooldown_min") or 30), 1440))
    except (TypeError, ValueError):
        cfg["cooldown_min"] = 30
    cfg["notify_recovery"] = bool(data.get("notify_recovery"))
    cfg["notify_reboot"] = bool(data.get("notify_reboot"))
    if data.get("snooze_clear"):
        cfg["snooze_until"] = None
    elif data.get("snooze_minutes"):
        try:
            mins = max(1, min(int(data["snooze_minutes"]), 60 * 24 * 7))
            cfg["snooze_until"] = (now_utc() + timedelta(minutes=mins)).isoformat()
        except (TypeError, ValueError):
            pass
    cfg["defaults"] = alerts.clean_thresholds(data.get("defaults"))
    cfg["nodes"] = {
        sid: alerts.clean_thresholds(v)
        for sid, v in (data.get("nodes") or {}).items()
        if isinstance(v, dict)
    }
    if data.get("remove_key"):
        cfg["api_key_enc"] = None
    elif (data.get("api_key") or "").strip():
        cfg["api_key_enc"] = alerts.encrypt_secret(data["api_key"].strip())
    _save_alerts_cfg(cfg)
    out = alerts.public_cfg(cfg)
    return jsonify({"ok": True, **out})


@ui_bp.route("/api/ui/alerts/test", methods=["POST"])
@login_required
def alerts_test():
    data = request.get_json(silent=True) or {}
    cfg = _alerts_cfg()
    key = (data.get("api_key") or "").strip() or alerts.decrypt_secret(cfg.get("api_key_enc"))
    frm = (data.get("from_email") or cfg.get("from_email") or "").strip()
    to = (data.get("to_email") or cfg.get("to_email") or "").strip()
    # Always answer 200 with an ok flag: a 5xx here can be swallowed and rewritten
    # by an upstream proxy (e.g. Cloudflare), hiding the real Resend error.
    if not key:
        return jsonify({"ok": False, "error": "No Resend API key set."})
    if not frm or not to:
        return jsonify({"ok": False, "error": "Set both a from and a recipient email."})
    ok, msg = alerts.send_email(key, frm, to, "Peek test alert", alerts.test_email_html())
    return jsonify({"ok": True}) if ok else jsonify({"ok": False, "error": msg})


# ------------------------------------------------------------------------- export
@ui_bp.route("/api/ui/export")
@login_required
def export_data():
    """Stream a complete JSON export of this deployment's data (secrets redacted)."""
    db = get_db()
    raw = get_settings() or {}
    settings = {k: v for k, v in raw.items() if k != "_id"}
    if isinstance(settings.get("alerts"), dict):
        alerts_copy = dict(settings["alerts"])
        had_key = bool(alerts_copy.pop("api_key_enc", None))
        alerts_copy["api_key_stored"] = had_key
        settings["alerts"] = alerts_copy
    servers = list(db.servers.find({}, {"_id": 0, "agent_key": 0}))

    def generate():
        yield '{"kind":"peek-export","version":%s,"exported_at":%s,' % (
            _json.dumps(Config.VERSION), _json.dumps(now_utc().isoformat()))
        yield '"settings":%s,' % _json.dumps(settings, default=str)
        yield '"nodes":%s,' % _json.dumps(servers, default=str)
        yield '"telemetry":['
        first = True
        for t in db.telemetry.find({}, {"_id": 0}).sort("ts", 1):
            if t.get("ts") is not None:
                t["ts"] = as_aware(t["ts"]).isoformat()
            yield ("" if first else ",") + _json.dumps(t, default=str)
            first = False
        yield "]}"

    fname = "peek-export-%s.json" % now_utc().strftime("%Y%m%d-%H%M%S")
    return Response(
        stream_with_context(generate()),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=%s" % fname},
    )

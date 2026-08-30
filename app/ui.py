"""Web UI: dashboard, node views, token and settings management, JSON feeds."""
from datetime import timedelta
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
)

from .config import Config
from .db import get_db, get_settings
from .util import (
    now_utc,
    gen_token,
    unique_token,
    node_state,
    is_online,
    human_bytes,
    human_uptime,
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
        "last_seen": last_seen.isoformat() if last_seen else None,
    }


@ui_bp.route("/api/ui/overview")
@login_required
def overview():
    db = get_db()
    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    servers = list(db.servers.find())

    summaries = [_summarise(s, interval) for s in servers]

    total_nodes = len(servers)
    online_nodes = sum(1 for s in servers if is_online(s, interval))
    total_cores = 0
    total_mem = 0
    total_disk = 0
    used_mem = 0
    cpu_load_sum = 0.0
    online_for_cpu = 0

    for s in servers:
        static = s.get("static_info") or {}
        latest = s.get("latest") or {}
        total_cores += static.get("cpu_cores") or 0
        total_mem += static.get("total_memory_bytes") or 0
        total_disk += latest.get("disk_total") or 0
        if is_online(s, interval):
            used_mem += latest.get("mem_used") or 0
            cpu_load_sum += latest.get("cpu_percent") or 0
            online_for_cpu += 1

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
                "agg_cpu": agg_cpu,
                "agg_mem": agg_mem,
                "used_memory_h": human_bytes(used_mem),
            },
            "nodes": summaries,
            "warn_threshold": Config.WARN_THRESHOLD,
        }
    )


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

    history = list(
        db.telemetry.find(
            {"server_id": server_id, "ts": {"$gte": since}}, {"_id": 0}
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

"""Agent-facing API: registration, telemetry ingestion, installer delivery."""
import hashlib
import os

from flask import Blueprint, request, jsonify, Response, current_app

from .config import Config
from .db import get_db, get_settings
from .util import now_utc, gen_token, unique_token, as_aware

api_bp = Blueprint("api", __name__)

AGENT_PATH = os.path.join(os.path.dirname(__file__), "..", "agent", "peek_agent.py")


def _base_url():
    """Best-effort external base URL of this Peek instance, honouring proxies."""
    forwarded_proto = request.headers.get("X-Forwarded-Proto")
    forwarded_host = request.headers.get("X-Forwarded-Host")
    scheme = forwarded_proto or request.scheme
    host = forwarded_host or request.host
    return f"{scheme}://{host}"


def _token_valid(token_doc):
    """Return (ok, reason) for whether a token may still be used."""
    if token_doc is None:
        return False, "token not found"
    if token_doc.get("revoked"):
        return False, "token revoked"
    expires_at = as_aware(token_doc.get("expires_at"))
    if expires_at and now_utc() > expires_at:
        return False, "token expired"
    if token_doc.get("type") == "one_time" and token_doc.get("used_count", 0) >= 1:
        return False, "one-time token already used"
    max_devices = token_doc.get("max_devices")
    if max_devices and token_doc.get("used_count", 0) >= max_devices:
        return False, "token device limit reached"
    return True, ""


@api_bp.route("/api/v1/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    if not token:
        return jsonify({"error": "missing token"}), 400

    db = get_db()
    token_doc = db.tokens.find_one({"token": token})
    ok, reason = _token_valid(token_doc)
    if not ok:
        return jsonify({"error": reason}), 403

    static_info = data.get("static_info") or {}
    hostname = (data.get("hostname") or static_info.get("hostname") or "unknown").strip()
    name = (data.get("name") or "").strip() or hostname
    mid = static_info.get("machine_id")
    ts = now_utc()

    # Deduplicate: a re-install on the same machine reuses the existing node.
    # Match by machine-id (preferred) OR hostname so that older records created
    # before machine-id existed are also collapsed rather than duplicated.
    or_terms = [{"hostname": hostname}]
    if mid:
        or_terms.insert(0, {"machine_id": mid})
    matches = list(db.servers.find({"$or": or_terms}).sort("last_seen", -1))
    if matches:
        keep = matches[0]
        # Collapse any other duplicates into the one we keep.
        for dup in matches[1:]:
            db.servers.delete_one({"_id": dup["_id"]})
            db.telemetry.delete_many({"server_id": dup["server_id"]})
        db.servers.update_one(
            {"_id": keep["_id"]},
            {"$set": {"last_seen": ts, "token": token, "static_info": static_info,
                      "hostname": hostname, "machine_id": mid}},
        )
        interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
        return jsonify({
            "server_id": keep["server_id"],
            "agent_key": keep["agent_key"],
            "interval": interval,
        })

    server_id = unique_token(db.servers, field="server_id", nbytes=16)
    agent_key = gen_token(24)

    db.servers.insert_one(
        {
            "server_id": server_id,
            "agent_key": agent_key,
            "name": name,
            "hostname": hostname,
            "machine_id": mid,
            "token": token,
            "static_info": static_info,
            "latest": {},
            "first_seen": ts,
            "last_seen": ts,
        }
    )

    db.tokens.update_one(
        {"_id": token_doc["_id"]},
        {"$inc": {"used_count": 1}, "$push": {"used_by": server_id}},
    )

    # Track cumulative installs for local stats and anonymous usage reporting.
    db.settings.update_one({"_id": "global"}, {"$inc": {"install_count": 1}})

    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    return jsonify({"server_id": server_id, "agent_key": agent_key, "interval": interval})


@api_bp.route("/api/v1/telemetry", methods=["POST"])
def telemetry():
    server_id = request.headers.get("X-Server-Id", "")
    agent_key = request.headers.get("X-Agent-Key", "")
    if not server_id or not agent_key:
        return jsonify({"error": "missing credentials"}), 401

    db = get_db()
    server = db.servers.find_one({"server_id": server_id})
    if not server or server.get("agent_key") != agent_key:
        return jsonify({"error": "unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    metrics = data.get("metrics") or {}
    static_info = data.get("static_info")
    ts = now_utc()

    latest = dict(metrics)
    latest["ts"] = ts

    update = {"latest": latest, "last_seen": ts}
    if static_info:
        update["static_info"] = static_info
    db.servers.update_one({"server_id": server_id}, {"$set": update})

    # Store a compact record for historical graphs, plus a small process
    # snapshot so past CPU/memory usage can be traced back per process.
    db.telemetry.insert_one(
        {
            "server_id": server_id,
            "ts": ts,
            "cpu_percent": metrics.get("cpu_percent"),
            "mem_percent": metrics.get("mem_percent"),
            "disk_percent": metrics.get("disk_percent"),
            "net_sent_rate": metrics.get("net_sent_rate"),
            "net_recv_rate": metrics.get("net_recv_rate"),
            "disk_read_rate": metrics.get("disk_read_rate"),
            "disk_write_rate": metrics.get("disk_write_rate"),
            "load1": (metrics.get("load") or [None])[0],
            "top_processes": (metrics.get("top_processes") or [])[:8],
        }
    )

    interval = int(get_settings().get("interval", Config.DEFAULT_INTERVAL))
    return jsonify({"ok": True, "interval": interval})


_AGENT_MD5 = None


def _agent_md5():
    """md5 of the exact bytes we serve (text decoded then utf-8 encoded), so the
    agent's freshly written file hashes identically and cannot update-loop."""
    global _AGENT_MD5
    if _AGENT_MD5 is None:
        with open(os.path.abspath(AGENT_PATH), "r", encoding="utf-8") as fh:
            _AGENT_MD5 = hashlib.md5(fh.read().encode("utf-8")).hexdigest()
    return _AGENT_MD5


@api_bp.route("/agent/peek_agent.py", methods=["GET"])
def serve_agent():
    with open(os.path.abspath(AGENT_PATH), "r", encoding="utf-8") as fh:
        source = fh.read()
    resp = Response(source, mimetype="text/x-python")
    # Heavily cacheable: the agent only changes on deploy. Safe to cache at any
    # CDN/proxy in front of Peek, which matters when many agents poll.
    resp.headers["Cache-Control"] = "public, max-age=300"
    resp.headers["ETag"] = _agent_md5()
    return resp


@api_bp.route("/agent/version", methods=["GET"])
def agent_version():
    """Cheap, cacheable endpoint returning the agent md5 for self-update checks."""
    resp = Response(_agent_md5(), mimetype="text/plain")
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp


@api_bp.route("/install.sh", methods=["GET"])
def install_script():
    """Serve the installer with this instance's own base URL baked in."""
    base_url = _base_url()
    template_path = os.path.join(os.path.dirname(__file__), "..", "agent", "install.sh")
    with open(os.path.abspath(template_path), "r", encoding="utf-8") as fh:
        script = fh.read()
    script = script.replace("__PEEK_BASE_URL__", base_url)
    return Response(script, mimetype="text/x-shellscript")

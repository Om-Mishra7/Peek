"""Peek web service application factory."""
import json
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

from flask import Flask

from .config import Config
from .db import init_db, get_db, get_settings
from .util import collapse_duplicates


def _dedup_worker():
    """Periodically collapse duplicate node records (self-healing)."""
    while True:
        try:
            collapse_duplicates(get_db())
        except Exception:
            pass
        time.sleep(600)


def _retention_worker():
    """Background loop that prunes telemetry history older than the configured window."""
    while True:
        try:
            settings = get_settings()
            days = int(settings.get("retention_days", Config.DEFAULT_RETENTION_DAYS))
            days = max(1, days)
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            get_db().telemetry.delete_many({"ts": {"$lt": cutoff}})
        except Exception:
            # The worker must never crash the process; retry on the next tick.
            pass
        time.sleep(300)


def _send_usage():
    """Post anonymous aggregate usage to the configured endpoint. Best effort."""
    settings = get_settings()
    if not settings.get("usage_reporting", Config.USAGE_REPORTING_DEFAULT):
        return
    payload = {
        "instance_id": settings.get("instance_id"),
        "servers_managed": get_db().servers.count_documents({}),
        "install_count": settings.get("install_count", 0),
        "version": Config.VERSION,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        Config.USAGE_ENDPOINT, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except (urllib.error.URLError, urllib.error.HTTPError, OSError):
        # Never let reporting failures affect the deployment.
        pass


def _usage_worker():
    """Periodically report anonymous usage, honouring the UI toggle each cycle."""
    time.sleep(30)  # let the app settle before the first report
    interval = max(1, Config.USAGE_INTERVAL_HOURS) * 3600
    while True:
        try:
            _send_usage()
        except Exception:
            pass
        time.sleep(interval)


def _alert_worker():
    """Background loop that evaluates per-node alert thresholds and emails breaches."""
    from .alerts import evaluate

    time.sleep(20)  # let the app settle before the first evaluation
    while True:
        try:
            settings = get_settings()
            cfg = (settings or {}).get("alerts") or {}
            if cfg.get("enabled"):
                db = get_db()
                interval = int(settings.get("interval", Config.DEFAULT_INTERVAL))
                evaluate(db, cfg, db.servers.find({}), interval, None)
        except Exception:
            pass
        time.sleep(Config.ALERT_INTERVAL)


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    init_db()

    from .ui import ui_bp
    from .api import api_bp

    app.register_blueprint(ui_bp)
    app.register_blueprint(api_bp)

    # Expose a handful of values to all templates.
    @app.context_processor
    def inject_globals():
        return {"contact_email": Config.CONTACT_EMAIL, "bmc_id": Config.BMC_ID}

    worker = threading.Thread(target=_retention_worker, daemon=True)
    worker.start()

    usage = threading.Thread(target=_usage_worker, daemon=True)
    usage.start()

    dedup = threading.Thread(target=_dedup_worker, daemon=True)
    dedup.start()

    threading.Thread(target=_alert_worker, daemon=True).start()

    return app

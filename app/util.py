"""Shared helpers for Peek."""
import secrets
from datetime import datetime, timezone

from .config import Config
from .db import get_settings


def now_utc():
    return datetime.now(timezone.utc)


def gen_token(nbytes=16):
    return secrets.token_hex(nbytes)


def unique_token(collection, field="token", nbytes=8, attempts=10):
    """Generate a token guaranteed not to collide with an existing document."""
    for _ in range(attempts):
        t = gen_token(nbytes)
        if collection.find_one({field: t}) is None:
            return t
    # Extremely unlikely; fall back to far higher entropy.
    return gen_token(nbytes + 8)


def as_aware(dt):
    """Normalise a datetime read from Mongo to a timezone-aware UTC value."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def is_online(server, interval=None):
    """A server is online if it reported within OFFLINE_MULTIPLIER intervals."""
    last_seen = as_aware(server.get("last_seen"))
    if not last_seen:
        return False
    if interval is None:
        interval = get_settings().get("interval", Config.DEFAULT_INTERVAL)
    threshold = max(interval, 1) * Config.OFFLINE_MULTIPLIER
    return (now_utc() - last_seen).total_seconds() <= threshold


def node_state(server, interval=None):
    """Return 'offline', 'warning' or 'online' for a server document."""
    if not is_online(server, interval):
        return "offline"
    latest = server.get("latest") or {}
    cpu = latest.get("cpu_percent", 0) or 0
    mem = latest.get("mem_percent", 0) or 0
    if cpu >= Config.WARN_THRESHOLD or mem >= Config.WARN_THRESHOLD:
        return "warning"
    return "online"


def human_bytes(n):
    if n is None:
        return "-"
    n = float(n)
    for unit in ["B", "KB", "MB", "GB", "TB", "PB"]:
        if abs(n) < 1024.0:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} EB"


def primary_ip(latest):
    """Best-effort primary address of a node from its reported interfaces."""
    latest = latest or {}
    v6 = None
    for nic in latest.get("net_interfaces") or []:
        for a in nic.get("addresses") or []:
            if ":" in a:
                if v6 is None and not a.startswith("::1") and not a.startswith("fe80"):
                    v6 = a
                continue
            if a.startswith("127.") or a == "0.0.0.0":
                continue
            return a
    return v6


def human_uptime(seconds):
    if not seconds:
        return "-"
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)

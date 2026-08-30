"""Small cache helper backed by Redis when configured, else in-process memory.

Set PEEK_REDIS_URL to enable Redis (recommended for multi-worker deployments).
If Redis is unavailable or unset, an in-memory per-process cache is used so the
application keeps working without it.
"""
import json
import time

from .config import Config

# None = not yet tried, False = unavailable, otherwise a redis client.
_redis = None
_mem = {}


def _client():
    global _redis
    if _redis is not None:
        return _redis or None
    url = getattr(Config, "REDIS_URL", "")
    if not url:
        _redis = False
        return None
    try:
        import redis

        c = redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
        c.ping()
        _redis = c
        return c
    except Exception:
        _redis = False
        return None


def cache_get(key):
    c = _client()
    if c is not None:
        try:
            v = c.get(key)
            return json.loads(v) if v else None
        except Exception:
            pass
    hit = _mem.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    return None


def cache_set(key, value, ttl):
    c = _client()
    if c is not None:
        try:
            c.setex(key, int(ttl), json.dumps(value))
            return
        except Exception:
            pass
    _mem[key] = (time.time() + ttl, value)

"""MongoDB access and settings helpers for Peek."""
import secrets

from pymongo import MongoClient, ASCENDING, DESCENDING

from .config import Config

_client = None
_db = None


def init_db():
    """Create the Mongo client, ensure indexes, and seed default settings."""
    global _client, _db
    _client = MongoClient(Config.MONGO_URI, serverSelectionTimeoutMS=5000)
    _db = _client[Config.MONGO_DB]

    _db.tokens.create_index([("token", ASCENDING)], unique=True)
    _db.servers.create_index([("server_id", ASCENDING)], unique=True)
    _db.servers.create_index([("last_seen", DESCENDING)])
    _db.telemetry.create_index([("server_id", ASCENDING), ("ts", DESCENDING)])

    if _db.settings.find_one({"_id": "global"}) is None:
        _db.settings.insert_one(
            {
                "_id": "global",
                "retention_days": Config.DEFAULT_RETENTION_DAYS,
                "interval": Config.DEFAULT_INTERVAL,
                "usage_reporting": Config.USAGE_REPORTING_DEFAULT,
                "instance_id": secrets.token_hex(16),
                "install_count": 0,
            }
        )
    else:
        # Backfill fields for deployments created before usage reporting existed.
        existing = _db.settings.find_one({"_id": "global"})
        patch = {}
        if "usage_reporting" not in existing:
            patch["usage_reporting"] = Config.USAGE_REPORTING_DEFAULT
        if "instance_id" not in existing:
            patch["instance_id"] = secrets.token_hex(16)
        if "install_count" not in existing:
            patch["install_count"] = 0
        if patch:
            _db.settings.update_one({"_id": "global"}, {"$set": patch})
    return _db


def get_db():
    if _db is None:
        return init_db()
    return _db


def ensure_telemetry_ttl(seconds):
    """Create or update a TTL index on telemetry.ts so MongoDB expires old data
    itself. Kept in sync with the configured retention window. Best-effort."""
    db = get_db()
    seconds = int(seconds)
    name = None
    current = None
    for n, spec in db.telemetry.index_information().items():
        if list(spec.get("key", [])) == [("ts", ASCENDING)] and "expireAfterSeconds" in spec:
            name, current = n, spec.get("expireAfterSeconds")
            break
    if name is None:
        db.telemetry.create_index([("ts", ASCENDING)], expireAfterSeconds=seconds, name="ttl_ts")
    elif current != seconds:
        db.command("collMod", "telemetry",
                   index={"name": name, "expireAfterSeconds": seconds})


def get_settings():
    """Return the global settings document, falling back to defaults."""
    doc = get_db().settings.find_one({"_id": "global"})
    if not doc:
        doc = {
            "_id": "global",
            "retention_days": Config.DEFAULT_RETENTION_DAYS,
            "interval": Config.DEFAULT_INTERVAL,
        }
    return doc

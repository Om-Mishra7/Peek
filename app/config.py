"""Static configuration for the Peek web service, sourced from the environment."""
import os


class Config:
    MONGO_URI = os.environ.get("PEEK_MONGO_URI", "mongodb://mongo:27017")
    MONGO_DB = os.environ.get("PEEK_MONGO_DB", "peek")

    # Optional Redis for caching aggregate dashboard queries. Empty = in-memory.
    REDIS_URL = os.environ.get("PEEK_REDIS_URL", "")
    SECRET_KEY = os.environ.get("PEEK_SECRET_KEY", "change-me")
    ADMIN_PASSWORD = os.environ.get("PEEK_ADMIN_PASSWORD", "")

    DEFAULT_RETENTION_DAYS = int(os.environ.get("PEEK_RETENTION_DAYS", "7"))
    DEFAULT_INTERVAL = int(os.environ.get("PEEK_INTERVAL", "10"))

    # A node is considered offline if it has not reported within this multiple of
    # its report interval.
    OFFLINE_MULTIPLIER = 3

    # Utilisation percentage at or above which a node enters a warning state.
    WARN_THRESHOLD = 95

    # How often (seconds) the background worker evaluates alert thresholds.
    ALERT_INTERVAL = int(os.environ.get("PEEK_ALERT_INTERVAL", "60"))

    # External base URL of this deployment (e.g. https://peek.example.com). Used
    # to embed the logo in alert emails. Leave empty to fall back to a wordmark.
    PUBLIC_URL = os.environ.get("PEEK_PUBLIC_URL", "").rstrip("/")

    # Anonymous usage reporting (phone-home). This can be turned off in the UI.
    # When enabled, the deployment periodically reports only aggregate counts
    # (a random instance id, servers managed, cumulative installs, version) so
    # the maintainers can see how Peek is used. No server names, addresses or
    # metrics ever leave the deployment.
    USAGE_ENDPOINT = os.environ.get(
        "PEEK_USAGE_ENDPOINT", "https://peek.om-mishra.com/api/usage"
    )
    USAGE_REPORTING_DEFAULT = os.environ.get(
        "PEEK_USAGE_REPORTING", "true"
    ).lower() not in ("0", "false", "no")
    USAGE_INTERVAL_HOURS = int(os.environ.get("PEEK_USAGE_INTERVAL_HOURS", "6"))

    # Buy Me a Coffee handle for the optional donation widget shown in the UI.
    BMC_ID = os.environ.get("PEEK_BMC_ID", "ommishra7")

    VERSION = "1.0.0"
    CONTACT_EMAIL = "contact@om-mishra.com"

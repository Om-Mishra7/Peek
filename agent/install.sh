#!/usr/bin/env bash
#
# Peek agent installer.
#
# Usage:
#   curl -sSL https://your-domain/install.sh | sudo bash -s -- --token <TOKEN> [--name <NAME>] [--url <BASE_URL>]
#
# The hosted domain is baked in when this script is served by your Peek instance.
# Linux only.

set -euo pipefail

# __PEEK_BASE_URL__ is substituted by the Peek server when it serves this script.
BASE_URL="__PEEK_BASE_URL__"
TOKEN=""
NAME=""
FORCE=0

INSTALL_DIR="/opt/peek"
CONFIG_DIR="/etc/peek"
CONFIG_FILE="${CONFIG_DIR}/agent.json"
SERVICE_FILE="/etc/systemd/system/peek-agent.service"

err() { echo "peek-install: error: $*" >&2; exit 1; }
info() { echo "peek-install: $*"; }

# ------------------------------------------------------------------ args
while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="${2:-}"; shift 2 ;;
    --name)  NAME="${2:-}"; shift 2 ;;
    --url)   BASE_URL="${2:-}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    *) err "unknown argument: $1" ;;
  esac
done

# ------------------------------------------------------------------ checks
[ "$(uname -s)" = "Linux" ] || err "Peek agent supports Linux servers only."
[ "$(id -u)" = "0" ] || err "please run as root (use sudo)."
[ -n "$TOKEN" ] || err "missing --token. Create one in the Peek UI under Tokens."
[ -n "$BASE_URL" ] || err "missing --url and no baked-in URL. Pass --url https://your-domain"

# Detect the unsubstituted placeholder. The sentinel is split across two string
# literals on purpose so the server's substitution (which replaces every
# occurrence of the placeholder) cannot rewrite this guard as well.
_PH="__PEEK""_BASE_URL__"
if [ "$BASE_URL" = "$_PH" ]; then
  err "installer was not served by Peek; pass --url https://your-domain"
fi

info "installing Peek agent from ${BASE_URL}"

# ------------------------------------------------------------------ python
if ! command -v python3 >/dev/null 2>&1; then
  info "python3 not found; attempting to install it"
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -y && apt-get install -y python3 python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y python3 python3-pip
  elif command -v yum >/dev/null 2>&1; then
    yum install -y python3 python3-pip
  elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache python3 py3-pip
  elif command -v zypper >/dev/null 2>&1; then
    zypper install -y python3 python3-pip
  else
    err "could not detect a package manager to install python3. Install python3 and rerun."
  fi
fi

# ------------------------------------------------------------------ psutil
if ! python3 -c "import psutil" >/dev/null 2>&1; then
  info "installing psutil"
  if command -v apt-get >/dev/null 2>&1 && apt-get install -y python3-psutil >/dev/null 2>&1; then
    :
  elif command -v dnf >/dev/null 2>&1 && dnf install -y python3-psutil >/dev/null 2>&1; then
    :
  elif command -v apk >/dev/null 2>&1 && apk add --no-cache py3-psutil >/dev/null 2>&1; then
    :
  else
    pip3 install --quiet psutil || pip3 install --quiet --break-system-packages psutil \
      || err "failed to install psutil."
  fi
fi

# ------------------------------------------------------------------ files
info "downloading agent"
mkdir -p "$INSTALL_DIR" "$CONFIG_DIR"
if command -v curl >/dev/null 2>&1; then
  curl -sSL "${BASE_URL}/agent/peek_agent.py" -o "${INSTALL_DIR}/peek_agent.py"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "${INSTALL_DIR}/peek_agent.py" "${BASE_URL}/agent/peek_agent.py"
else
  err "need curl or wget to download the agent."
fi
chmod 0755 "${INSTALL_DIR}/peek_agent.py"

# Write the identity/config file. This is what identifies the server to Peek.
# If this machine already has a Peek identity, keep it so re-running the
# installer does not create a duplicate node (use --force to re-register).
if [ "$FORCE" = "0" ] && [ -f "$CONFIG_FILE" ] && grep -q '"server_id": *"[0-9a-fA-F]' "$CONFIG_FILE" 2>/dev/null; then
  info "existing Peek identity found at ${CONFIG_FILE}; keeping it (pass --force to re-register)"
  # Refresh the base_url in case the deployment moved.
  python3 - "$CONFIG_FILE" "$BASE_URL" <<'PYEOF'
import json, sys
path, base_url = sys.argv[1:3]
try:
    with open(path) as fh:
        cfg = json.load(fh)
except Exception:
    cfg = {}
cfg["base_url"] = base_url
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
PYEOF
else
  info "writing config to ${CONFIG_FILE}"
  python3 - "$CONFIG_FILE" "$BASE_URL" "$TOKEN" "$NAME" <<'PYEOF'
import json, sys
path, base_url, token, name = sys.argv[1:5]
cfg = {
    "base_url": base_url,
    "token": token,
    "name": name,
    "server_id": None,
    "agent_key": None,
}
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
PYEOF
fi
chmod 0600 "$CONFIG_FILE"

# ------------------------------------------------------------------ service
PYTHON_BIN="$(command -v python3)"

if command -v systemctl >/dev/null 2>&1; then
  info "installing systemd service"
  cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=Peek monitoring agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=${PYTHON_BIN} ${INSTALL_DIR}/peek_agent.py
Restart=always
RestartSec=10
Environment=PEEK_CONFIG=${CONFIG_FILE}

[Install]
WantedBy=multi-user.target
EOF

  systemctl daemon-reload
  systemctl enable peek-agent >/dev/null 2>&1 || true
  systemctl restart peek-agent
  info "peek-agent service started. Check status with: systemctl status peek-agent"
else
  info "systemd not found; starting agent in the background via nohup"
  nohup "$PYTHON_BIN" "${INSTALL_DIR}/peek_agent.py" >/var/log/peek-agent.log 2>&1 &
  info "agent started. Logs: /var/log/peek-agent.log"
fi

info "done. This node should appear in your Peek dashboard within a few seconds."

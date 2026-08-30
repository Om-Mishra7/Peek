#!/usr/bin/env python3
"""
Peek agent - collects thorough system telemetry and reports it to a Peek instance.

Linux only. Reads its configuration from /etc/peek/agent.json (override with the
PEEK_CONFIG environment variable). On first run it registers with the Peek server
using the install token and persists the resulting server_id and agent_key.

Dependencies: psutil (installed by the installer). Networking uses the standard
library only.

Privacy: the agent reports operational metrics only - CPU, memory, disk, network
throughput, interface names/addresses, process names and resource usage, uptime and
hardware facts. It never reads process command-line arguments, environment variables,
file contents or any credential, so secrets are never captured or transmitted.
"""
import hashlib
import json
import os
import platform
import socket
import sys
import time
import urllib.request
import urllib.error

try:
    import psutil
except ImportError:
    sys.stderr.write("peek-agent: psutil is required. Install it with 'pip3 install psutil'.\n")
    sys.exit(1)

CONFIG_PATH = os.environ.get("PEEK_CONFIG", "/etc/peek/agent.json")
DEFAULT_INTERVAL = 10


def log(msg):
    sys.stdout.write("peek-agent: " + msg + "\n")
    sys.stdout.flush()


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    os.replace(tmp, CONFIG_PATH)


def http_post(url, payload, headers=None):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get(url):
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def self_update(cfg):
    """Poll the server for the current agent md5; if it differs, download the
    new agent and reload in place. The version endpoint is tiny and heavily
    cached, so this is cheap even across very large fleets."""
    base = cfg["base_url"].rstrip("/")
    remote = http_get(base + "/agent/version").strip()
    if not remote or len(remote) != 32:
        return
    path = os.path.abspath(__file__)
    with open(path, "rb") as fh:
        local = hashlib.md5(fh.read()).hexdigest()
    if remote == local:
        return
    log("new agent version detected; updating")
    source = http_get(base + "/agent/peek_agent.py")
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(source)
    os.replace(tmp, path)
    log("agent updated to " + remote[:8] + "; reloading")
    os.execv(sys.executable, [sys.executable, path])


def cpu_model():
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def machine_id():
    """A stable per-machine identifier so re-installs map to the same node."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                val = fh.read().strip()
                if val:
                    return val
        except OSError:
            continue
    return None


def os_pretty():
    try:
        info = {}
        with open("/etc/os-release", "r", encoding="utf-8") as fh:
            for line in fh:
                if "=" in line:
                    k, v = line.rstrip().split("=", 1)
                    info[k] = v.strip().strip('"')
        return info.get("PRETTY_NAME") or platform.platform()
    except OSError:
        return platform.platform()


def collect_static():
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "hostname": socket.gethostname(),
        "machine_id": machine_id(),
        "os_name": platform.system(),
        "os_pretty": os_pretty(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "cpu_model": cpu_model(),
        "cpu_cores": psutil.cpu_count(logical=True),
        "cpu_physical": psutil.cpu_count(logical=False),
        "total_memory_bytes": vm.total,
        "total_swap_bytes": swap.total,
        "python_version": platform.python_version(),
        "boot_time": psutil.boot_time(),
    }


class Collector:
    """Holds previous network counters so it can compute throughput rates."""

    def __init__(self):
        self._last_net = None
        self._last_time = None
        self._last_disk = None
        self._last_disk_time = None

    def net_rates(self):
        counters = psutil.net_io_counters()
        now = time.time()
        sent_rate = recv_rate = 0.0
        if self._last_net is not None:
            dt = now - self._last_time
            if dt > 0:
                sent_rate = max(0.0, (counters.bytes_sent - self._last_net.bytes_sent) / dt)
                recv_rate = max(0.0, (counters.bytes_recv - self._last_net.bytes_recv) / dt)
        self._last_net = counters
        self._last_time = now
        return counters, sent_rate, recv_rate

    def disk_io_rates(self):
        try:
            counters = psutil.disk_io_counters()
        except Exception:
            counters = None
        now = time.time()
        read_rate = write_rate = 0.0
        read_bytes = write_bytes = 0
        if counters is not None:
            read_bytes = counters.read_bytes
            write_bytes = counters.write_bytes
            if self._last_disk is not None:
                dt = now - self._last_disk_time
                if dt > 0:
                    read_rate = max(0.0, (counters.read_bytes - self._last_disk.read_bytes) / dt)
                    write_rate = max(0.0, (counters.write_bytes - self._last_disk.write_bytes) / dt)
            self._last_disk = counters
            self._last_disk_time = now
        return read_bytes, write_bytes, read_rate, write_rate

    def disks(self):
        out = []
        total_all = used_all = 0
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except (PermissionError, OSError):
                continue
            total_all += usage.total
            used_all += usage.used
            out.append({
                "device": part.device,
                "mount": part.mountpoint,
                "fstype": part.fstype,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": usage.percent,
            })
        overall = (used_all / total_all * 100) if total_all else 0
        return out, total_all, used_all, overall

    def interfaces(self):
        out = []
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
        for name, addr_list in addrs.items():
            ips = [a.address for a in addr_list
                   if a.family in (socket.AF_INET, socket.AF_INET6)]
            st = stats.get(name)
            out.append({
                "name": name,
                "addresses": ips,
                "is_up": bool(st.isup) if st else False,
                "speed": st.speed if st else 0,
                "mtu": st.mtu if st else 0,
            })
        return out

    def top_processes(self, limit=None):
        procs = []
        for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent"]):
            info = p.info
            procs.append({
                "pid": info.get("pid"),
                "name": (info.get("name") or "")[:40],
                "user": (info.get("username") or "")[:24],
                "cpu": round(info.get("cpu_percent") or 0, 1),
                "mem": round(info.get("memory_percent") or 0, 1),
            })
        procs.sort(key=lambda x: (x["cpu"], x["mem"]), reverse=True)
        # Return the full list (capped) so the UI can offer "show all"; the server
        # keeps only a small slice in history.
        return procs[:limit] if limit else procs[:250]

    def temps(self):
        out = []
        fn = getattr(psutil, "sensors_temperatures", None)
        if not fn:
            return out
        try:
            data = fn()
        except Exception:
            return out
        for chip, entries in (data or {}).items():
            for e in entries:
                out.append({
                    "chip": chip,
                    "label": e.label or "",
                    "current": round(e.current, 1) if e.current is not None else None,
                    "high": round(e.high, 1) if e.high is not None else None,
                    "critical": round(e.critical, 1) if e.critical is not None else None,
                })
        return out

    def metrics(self):
        vm = psutil.virtual_memory()
        swap = psutil.swap_memory()
        counters, sent_rate, recv_rate = self.net_rates()
        disks, disk_total, disk_used, disk_pct = self.disks()
        disk_read_bytes, disk_write_bytes, disk_read_rate, disk_write_rate = self.disk_io_rates()

        try:
            load = list(os.getloadavg())
        except (OSError, AttributeError):
            load = [0.0, 0.0, 0.0]

        boot = psutil.boot_time()
        uptime = max(0, int(time.time() - boot))

        return {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "per_cpu": psutil.cpu_percent(interval=None, percpu=True),
            "load": [round(x, 2) for x in load],
            "mem_percent": vm.percent,
            "mem_used": vm.used,
            "mem_total": vm.total,
            "mem_available": vm.available,
            "swap_percent": swap.percent,
            "swap_used": swap.used,
            "swap_total": swap.total,
            "disks": disks,
            "disk_total": disk_total,
            "disk_used": disk_used,
            "disk_free": disk_total - disk_used,
            "disk_percent": round(disk_pct, 1),
            "disk_read_bytes": disk_read_bytes,
            "disk_write_bytes": disk_write_bytes,
            "disk_read_rate": round(disk_read_rate, 1),
            "disk_write_rate": round(disk_write_rate, 1),
            "net_bytes_sent": counters.bytes_sent,
            "net_bytes_recv": counters.bytes_recv,
            "net_sent_rate": round(sent_rate, 1),
            "net_recv_rate": round(recv_rate, 1),
            "net_interfaces": self.interfaces(),
            "process_count": len(psutil.pids()),
            "top_processes": self.top_processes(),
            "temps": self.temps(),
            "uptime_seconds": uptime,
            "boot_time": boot,
        }


def register(cfg):
    static = collect_static()
    payload = {
        "token": cfg["token"],
        "name": cfg.get("name") or static["hostname"],
        "hostname": static["hostname"],
        "static_info": static,
    }
    url = cfg["base_url"].rstrip("/") + "/api/v1/register"
    log("registering with " + url)
    result = http_post(url, payload)
    cfg["server_id"] = result["server_id"]
    cfg["agent_key"] = result["agent_key"]
    cfg["interval"] = result.get("interval", DEFAULT_INTERVAL)
    save_config(cfg)
    log("registered as server " + cfg["server_id"])
    return cfg


def main():
    cfg = load_config()
    if not cfg.get("server_id") or not cfg.get("agent_key"):
        # Retry registration until the server is reachable.
        while True:
            try:
                cfg = register(cfg)
                break
            except (urllib.error.URLError, urllib.error.HTTPError, KeyError) as e:
                log("registration failed (" + str(e) + "); retrying in 15s")
                time.sleep(15)

    collector = Collector()
    # Prime CPU percent counters so the first real sample is meaningful.
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)
    collector.net_rates()
    collector.disk_io_rates()
    time.sleep(1)

    base = cfg["base_url"].rstrip("/") + "/api/v1/telemetry"
    headers = {"X-Server-Id": cfg["server_id"], "X-Agent-Key": cfg["agent_key"]}
    interval = int(cfg.get("interval", DEFAULT_INTERVAL))
    static = collect_static()
    static_counter = 0

    auto_update = bool(cfg.get("auto_update", True))
    # Check for a new agent build roughly hourly (never on the first cycle, so a
    # reload cannot turn into a tight loop).
    update_every = max(1, round(3600 / max(interval, 1)))

    log("reporting to " + base + " every " + str(interval) + "s")
    while True:
        start = time.time()
        try:
            payload = {"metrics": collector.metrics()}
            # Refresh static hardware info occasionally.
            if static_counter % 60 == 0:
                payload["static_info"] = static
            static_counter += 1
            if auto_update and static_counter % update_every == 0:
                try:
                    self_update(cfg)
                except Exception as e:
                    log("update check failed: " + str(e))
            result = http_post(base, payload, headers)
            new_interval = int(result.get("interval", interval))
            if new_interval != interval:
                interval = new_interval
                log("report interval updated to " + str(interval) + "s")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                log("agent unauthorized (node may have been deleted); re-registering")
                cfg["server_id"] = None
                cfg["agent_key"] = None
                save_config(cfg)
                return main()
            log("report failed: HTTP " + str(e.code))
        except Exception as e:
            log("report failed: " + str(e))

        elapsed = time.time() - start
        time.sleep(max(1.0, interval - elapsed))


if __name__ == "__main__":
    main()

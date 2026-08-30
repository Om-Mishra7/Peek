<p align="center">
  <img src="app/static/img/peek-logo.png" alt="Peek" width="340" />
</p>

<h1 align="center">Peek</h1>

<p align="center">Lightweight, open-source server fleet monitoring with a clean, CLI-themed dashboard.</p>

---

Peek is a lightweight, open-source server fleet monitoring service. It gives you a
clean, black CLI-themed dashboard for every Linux server you own, with thorough
telemetry (CPU, memory, disk, network, processes, temperatures, uptime and hardware
information), historical graphs, real-time updates and a single-command agent installer.

There are two ways to use Peek: the free hosted service (nothing to run), or self-hosted
with one `docker compose up`. In both cases, servers are added with a one-time or
reusable install token, and each server is monitored by a small Python agent that reports
back over HTTPS/HTTP.

---

## Use the hosted version (easiest)

The simplest way to use Peek is **Peek Cloud**, the free hosted service:

**https://peek.om-mishra.com**

Sign in with GitHub, create a token, and run the one-line installer on your servers.
There is nothing to deploy or maintain, it is free with unlimited servers, and you get
the same dashboard described below. Peek Cloud is itself open source and lives in its own
repository.

## Self-host Peek

Prefer to run it yourself? One command brings up the web service and its MongoDB database.

```bash
git clone https://github.com/Om-Mishra7/Peek peek
cd peek
cp .env.example .env
# edit .env and set PEEK_SECRET_KEY and (recommended) PEEK_ADMIN_PASSWORD
docker compose up -d
```

Open `http://localhost:8080`. Go to **Tokens**, create a token, and copy the install
command shown next to it. Run that command on any Linux server you want to monitor.

### Adding a server

1. In the Peek UI open **Tokens** and create a token.
   - Choose **one-time** for a single machine, or **reusable** with an optional device
     cap and/or an expiry in days.
2. Copy the generated install command. It looks like:

   ```bash
   curl -sSL https://your-domain/install.sh | sudo bash -s -- --token abcd1234 --name web-01
   ```

3. Run it on the target Linux server. The installer will:
   - verify the host is Linux,
   - install Python 3 and the `psutil` dependency if required,
   - download the Peek agent to `/opt/peek`,
   - register the server with your Peek instance using the token,
   - write an identity file at `/etc/peek/agent.json`,
   - install and start a `systemd` service so the agent runs continuously.

The `--name` flag is optional; if omitted the server's hostname is used.

## Features

- One-command agent install: `curl -sSL https://your-domain/install.sh | sudo bash -s -- --token <TOKEN>`
- Auto-configuring installer: the served script already knows its own hosted domain.
- Install tokens: one-time single-use, or reusable with a device cap and/or an expiry in days.
- Custom device names via an install flag (`--name`).
- Thorough telemetry: CPU (overall and per-core), load average, memory, swap, disks and
  disk usage, network interfaces and throughput, running processes, temperature sensors,
  uptime and static hardware information.
- Fleet dashboard: total nodes, online nodes, aggregate vCPU, memory and disk capacity,
  and aggregate live utilisation.
- Per-node detail view with real-time graphs and historical data.
- Warning state when a node exceeds 95% CPU or memory.
- Configurable data retention (how many days of history to keep) directly from the UI.
- Minimalist, modern, black CLI theme. No emojis. No clutter. Details tucked behind toggles.
- Linux servers only (the agent targets Linux).

## Configuration

All configuration is via environment variables (see `.env.example`):

| Variable                | Default                      | Description                                  |
|-------------------------|------------------------------|----------------------------------------------|
| `PEEK_MONGO_URI`        | `mongodb://mongo:27017`      | MongoDB connection string.                   |
| `PEEK_MONGO_DB`         | `peek`                       | Database name.                               |
| `PEEK_SECRET_KEY`       | `change-me`                  | Flask session secret. Set this.              |
| `PEEK_ADMIN_PASSWORD`   | empty (auth disabled)        | If set, the UI requires this password.       |
| `PEEK_RETENTION_DAYS`   | `7`                          | Default history retention in days.           |
| `PEEK_INTERVAL`         | `10`                         | Default agent report interval in seconds.    |
| `PEEK_PORT`             | `8080`                       | Host port the web service binds to.          |

Retention and interval can also be changed at runtime from the **Settings** page.

## Architecture

- `app/` - Flask web service (dashboard, API, token management).
- `agent/peek_agent.py` - the Python telemetry agent that runs on each server.
- `agent/install.sh` - the single-command installer (served dynamically with your domain).
- MongoDB - stores servers, tokens, telemetry history and settings.

## Repository

https://github.com/Om-Mishra7/Peek

## License

MIT. See `LICENSE`.

## Contact

For anything: contact@om-mishra.com

---

## Anonymous usage reporting

Peek can report anonymous, aggregate usage so the maintainers can understand how it is
used. When enabled (the default, toggleable on the **Settings** page), the deployment
periodically sends only:

- a random per-deployment instance id,
- the number of servers currently managed,
- the cumulative number of agent installs,
- the Peek version.

No server names, addresses, metrics or any identifying data ever leave your deployment.
These same numbers are shown to you on the Settings page. To send nothing at all, turn
the toggle off (or set `PEEK_USAGE_REPORTING=false`).

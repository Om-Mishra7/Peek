<p align="center">
  <img src="app/static/img/peek-logo.png" alt="Peek" width="320" />
</p>

<h1 align="center">Peek</h1>

<p align="center">A simple, open-source way to keep an eye on your Linux servers.</p>

---

Peek gives you a clean, CLI-themed dashboard for every server you run. Add a server with
a single command and you get live CPU, memory, disk, network and process data, uptime,
hardware details, historical graphs and warnings when something runs hot.

It is free and open source. Use the hosted version if you just want it to work, or run it
yourself in a couple of minutes.

## Use the hosted version

The easiest way to use Peek is the free hosted service:

**https://peek.om-mishra.com**

Sign in with GitHub, create a token, and run the one-line installer on your servers.
Nothing to deploy, nothing to maintain.

## Or run it yourself

One command brings up the web app and its database:

```bash
git clone https://github.com/Om-Mishra7/Peek peek
cd peek
cp .env.example .env        # set PEEK_SECRET_KEY (and PEEK_ADMIN_PASSWORD if you want a login)
docker compose up -d
```

Open `http://localhost:8080`, go to **Tokens**, create one, and copy the install command.

## Adding a server

Create a token in the UI, then run the command it gives you on any Linux server:

```bash
curl -sSL https://your-domain/install.sh | sudo bash -s -- --token abcd1234 --name web-01
```

The installer checks the host is Linux, installs Python and the agent if needed, registers
the server, and starts it as a `systemd` service so it keeps reporting. `--name` is
optional; the hostname is used if you leave it out.

Tokens can be **one-time** (a single machine) or **reusable** with an optional device cap
and expiry.

## What you get

- Live CPU (overall and per-core), load, memory, swap, disks, network and processes.
- Uptime, temperatures and hardware details, tucked behind toggles so nothing feels busy.
- A fleet overview that sums up your nodes, cores, memory and disk at a glance.
- Per-node graphs with history you can configure.
- A warning when a node crosses 95% CPU or memory.
- A minimal, black, CLI-style theme. Linux only.

## Configuration

Everything is set through environment variables (see `.env.example`):

| Variable                | Default                   | Description                               |
|-------------------------|---------------------------|-------------------------------------------|
| `PEEK_MONGO_URI`        | `mongodb://mongo:27017`   | MongoDB connection string.                |
| `PEEK_MONGO_DB`         | `peek`                    | Database name.                            |
| `PEEK_SECRET_KEY`       | `change-me`               | Flask session secret. Set this.           |
| `PEEK_ADMIN_PASSWORD`   | empty (no login)          | If set, the UI asks for this password.    |
| `PEEK_RETENTION_DAYS`   | `7`                       | How many days of history to keep.         |
| `PEEK_INTERVAL`         | `10`                      | Agent report interval, in seconds.        |
| `PEEK_PORT`             | `8080`                    | Host port the web app binds to.           |

Retention and interval can also be changed from the **Settings** page.

## How it fits together

- `app/` — the Flask web app (dashboard, API, tokens).
- `agent/peek_agent.py` — the small Python agent that runs on each server.
- `agent/install.sh` — the one-line installer, served with your domain baked in.
- MongoDB — stores servers, tokens, history and settings.

## License

MIT. See `LICENSE`.

## Contact

Questions or ideas: contact@om-mishra.com

---

### A note on usage reporting

Peek can send anonymous, aggregate numbers so the maintainers can see how it is used: a
random instance id, how many servers are managed, how many installs there have been, and
the version. No names, addresses or metrics ever leave your deployment, and you can see
the same numbers on the Settings page. Turn it off there any time, or set
`PEEK_USAGE_REPORTING=false`.

# E-Parking v2 — Server Installation Guide

> Install the complete server stack: PostgreSQL, Redis, API, Frontend, nginx, and workers.

---

## Prerequisites

| Requirement | Minimum |
|------------|---------|
| OS | Ubuntu 24.04 LTS |
| CPU | 4 cores |
| RAM | 8 GB |
| Disk | 50 GB SSD |
| Network | Static IP or mDNS hostname |

---

## Quick Start

```bash
# 1. Get the project (USB copy or git clone) and enter its root
cd parking-system-v2

# 2. Run the installer from the ROOT (requires root)
sudo ./install.sh              # defaults, no questions
# or
sudo ./install.sh --advanced   # asks the questions below, then opens the wizard
```

`--advanced` asks for:
- **Server IP** — used for CORS and booth shortcuts
- **PostgreSQL password** — for the `parking` DB user
- **JWT secret** — used for token signing (auto-generated if blank)
- **Git repository URL** — source code location

`./install.sh` is the entry point. Do not run `./setup.sh` inside `_roles/`.

---

## What Gets Installed

### System Packages
- `postgresql-16` — Main database
- `redis-server` — Cache, pub/sub, streams
- `nginx` — Reverse proxy
- `python3.12` + venv — Runtime
- `nodejs` 22 + npm — Frontend build
- `google-chrome-stable` — For kiosk mode on server-as-booth setups

### Application
- Cloned to `/opt/parking-system-v2`
- Python venv at `/opt/parking-system-v2/.venv`
- Frontend built at `/opt/parking-system-v2/frontend/.output/`

### Database
- Database: `parking`
- User: `parking`
- Migrations applied automatically
- Seeding is **not** done automatically. `scripts/seed.py` is development-only
  and refuses to run when `APP_ENV=production` (demo users/gates with default passwords)

### Systemd Services
| Service | Purpose |
|---------|---------|
| `parking-api` | FastAPI via Gunicorn (port 8000) |
| `parking-worker-critical` | ARQ critical queue worker |
| `parking-worker-bg` | ARQ background queue worker |
| `nginx` | Reverse proxy (port 80) |

### Directories
| Path | Purpose |
|------|---------|
| `/var/lib/parking/snapshots` | Camera snapshots |
| `/var/lib/parking/settlements` | Settlement files |
| `/var/lib/parking/logs` | Application logs |

---

## Post-Installation

> **Which mode did you install?**
> `sudo ./install.sh` (quick) already created the admin, site, areas and gates
> and **skipped the wizard** — jump to *1. Verify Services* and log in with the
> credentials from `/etc/parking/install-notes.txt`.
> `sudo ./install.sh --advanced` ends with a browser wizard link
> (`/setup?token=…`, token also in `/etc/parking/setup-token`) where you create
> the same data by hand.

### 1. Verify Services

```bash
sudo systemctl status parking-api
sudo systemctl status parking-worker-critical
sudo systemctl status parking-worker-bg
sudo systemctl status nginx
```

### 2. Configure Gates

Log in to the web UI at `http://<server-ip>/`:

1. **Admin login** — username `admin`, password printed at the end of the install
   and stored in `/etc/parking/install-notes.txt` (advanced mode: created in
   the wizard). `seed.py` is development-only and refuses to run in production.
2. Go to **Device → Gates**
3. Add your gates:

| Field | Gate In 1 | Gate In 2 | Gate Out 1 | Gate Out 2 |
|-------|-----------|-----------|------------|------------|
| Name | Gate Masuk 1 | Gate Masuk 2 | Gate Keluar 1 | Gate Keluar 2 |
| Code | `GIN-01` | `GIN-02` | `GOUT-01` | `GOUT-02` |
| Direction | `IN` | `IN` | `OUT` | `OUT` |
| Controller Host | `192.168.1.101` | `192.168.1.102` | `192.168.1.201` | `192.168.1.202` |
| Controller Port | `5000` | `5000` | `5000` | `5000` |

4. Go to **Device → Booth POS**
5. Add booth records:

| Field | Booth 1 (on server) | Booth 2 (separate PC) |
|-------|---------------------|-----------------------|
| Name | Booth 1 | Booth 2 |
| Code | `BOOTH_01` | `BOOTH_02` |
| IP Address | `192.168.1.100` | `192.168.1.101` |
| Gate Default | `GOUT-01` | `GOUT-02` |

6. Link gates to booths by editing each gate and setting its **POS** field.

### 3. Start Gate Daemons (After Configuring Gates in Web UI)

**Important:** Gate daemons read their config from the database. You must add gates in the web UI **before** starting daemons, or they will fail with "Gate not found in database".

#### Quick Auto-Enable (Recommended)
```bash
cd /opt/parking-system-v2
sudo ./scripts/enable-gate-daemons.sh --run
```

This script reads all gates from the database and runs the correct `systemctl enable --now` commands for each one. Gates auto-start on future reboots.

#### Manual Enable (if you prefer)
```bash
# Entry gates only — exit lanes have no daemon (booth-bridge drives the relay)
sudo systemctl enable --now parking-daemon-gate-in@GIN-01
sudo systemctl enable --now parking-daemon-gate-in@GIN-02
```

> `enable --now` means: (1) enable auto-start on boot, and (2) start immediately. You only need to run this once per gate.

### 4. Verify API

```bash
curl http://localhost/api/health
# Expected: {"status":"ok"}
curl 'http://localhost/api/health?detailed=true'
# Also checks Postgres + Redis; "status":"degraded" when either is down
```

The installer also installs the site monitor (`scripts/monitoring`, 1-minute timer) with
`HEALTH_URL=http://127.0.0.1/api/health?detailed=true`. Put the Telegram bot token and chat id
in `/etc/parking/monitor.env`, then test: `sudo python3 /opt/parking-monitor/parking_monitor.py --test`.

### 5. Change Default Passwords

```bash
# Log in via web UI and change admin password immediately
# Create additional operators as needed
```

---

## Troubleshooting

### API won't start
```bash
sudo journalctl -u parking-api -n 50
# Check .env variables and DB connectivity
```

### Database connection failed
```bash
# Test from command line
sudo -u parking psql -U parking -d parking -c "SELECT 1"
```

### nginx 502 Bad Gateway
```bash
sudo nginx -t
sudo systemctl restart nginx
sudo systemctl status parking-api
```

### Port 80 already in use
```bash
sudo lsof -i :80
sudo systemctl stop apache2  # or whatever is using it
```

---

## Maintenance

### Update Application
```bash
cd /opt/parking-system-v2
sudo -u parking git pull origin main
sudo -u parking .venv/bin/pip install -e .
sudo -u parking .venv/bin/alembic upgrade head
cd frontend && sudo -u parking npm ci && NUXT_PUBLIC_API_BASE_URL="" npm run build
sudo systemctl restart parking-api parking-worker-critical parking-worker-bg
```

### Backup Database
`parking-backup.timer` dumps nightly at 01:00 to `/var/lib/parking-backups/parking_YYYYMMDD_HHMMSS.dump`
(pg_dump custom format, verified with `pg_restore --list`, kept 30 days). Run one now:
```bash
sudo systemctl start parking-backup.service && journalctl -u parking-backup -n 20
```

Same-disk backups die with the disk. Copy each backup off the box by adding one or both to
`/opt/parking-system-v2/.env`:
```bash
BACKUP_COPY_DIR=/media/usb-backup          # mounted USB disk, writable by user parking
BACKUP_RSYNC_TARGET=backup@booth1:/srv/parking-backups/   # ssh key in /home/parking/.ssh, no passphrase
```
A failed copy (USB not mounted, ssh refused) fails the unit, and the site monitor alerts.

### Restore Database
```bash
sudo systemctl stop parking-api parking-events parking-worker-critical parking-worker-bg
sudo -u postgres pg_restore --clean --if-exists -d parking /var/lib/parking-backups/parking_YYYYMMDD_HHMMSS.dump
sudo systemctl start parking-api parking-events parking-worker-critical parking-worker-bg
```
`pg_restore` reads the `.dump` file directly (no gunzip, no psql).

---

*Last updated: April 2026*

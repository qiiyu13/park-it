#!/usr/bin/env python3
"""Site monitor: Telegram alert on any parking error, plus an uptime record.

Runs every minute from parking-monitor.timer on every site PC (server and
booth). Stdlib only, no repo imports, so it keeps working when the app
itself is broken.

Each run:
  * reads new journal lines of parking-* / booth-bridge-* units since the
    last run (journalctl --cursor-file) and alerts on error/critical log
    events, Python tracebacks and systemd unit failures;
  * alerts on parking units that are failed, and on API health (server);
  * records one up/down sample per minute for the daily uptime figure.

``--daily`` sends a summary instead: uptime % and error counts for the last
24h. A missing daily summary means the PC or its internet is down.

Config: /etc/parking/monitor.env (KEY=VALUE)
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID  where alerts go (unset: log only)
  SITE_NAME     label in messages (default: hostname)
  HEALTH_URL    API health URL, server PCs only
                (http://127.0.0.1/api/health?detailed=true also checks DB + Redis)
  IGNORE_EVENTS comma-separated log events to not alert on
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ENV_FILE = Path("/etc/parking/monitor.env")
STATE_DIR = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/parking-monitor"))
UNITS = ["parking-*", "booth-bridge-*"]
DEDUP_S = 3600  # same problem alerts at most once an hour
DISK_LIMIT_PCT = 90
MAX_LINES_IN_ALERT = 8

JSON_LEVEL = re.compile(r'"level":\s*"(error|critical)"', re.I)
JSON_EVENT = re.compile(r'"event":\s*"([^"]+)"')
SYSTEMD_FAIL = re.compile(r"(Failed with result|Main process exited, code=(?!exited, status=0))")


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def send(env: dict[str, str], text: str) -> None:
    token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    print(text, flush=True)
    if not (token and chat):
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
    try:
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15
        ).read()
    except Exception as e:  # noqa: BLE001 - alerting must never crash the monitor
        print(f"telegram send failed: {e}", file=sys.stderr)


def classify(unit: str, msg: str) -> str | None:
    """Return a stable problem key for an error line, or None if not an error."""
    if JSON_LEVEL.search(msg):
        m = JSON_EVENT.search(msg)
        return f"{unit}:{m.group(1) if m else 'error'}"
    if msg.startswith("Traceback") or "] [ERROR] " in msg or "] [CRITICAL] " in msg:
        return f"{unit}:traceback"
    return None


def new_journal_errors(ignore: set[str]) -> dict[str, list[str]]:
    cursor = STATE_DIR / "cursor"
    if not cursor.exists():
        # Start from "now": journalctl only writes the cursor file after it
        # prints a matching entry, so seed it with the newest journal entry.
        last = subprocess.run(
            ["journalctl", "-n", "1", "-o", "json", "--no-pager"],
            capture_output=True, text=True, check=False,
        ).stdout
        try:
            cursor.write_text(json.loads(last.splitlines()[-1])["__CURSOR"])
        except (ValueError, IndexError, KeyError):
            pass
    cmd = ["journalctl", "--no-pager", "-o", "json", f"--cursor-file={cursor}"]
    for u in UNITS:
        cmd += ["-u", u]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False).stdout
    found: dict[str, list[str]] = {}
    for raw in out.splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        msg = entry.get("MESSAGE")
        if not isinstance(msg, str):
            continue
        unit = entry.get("_SYSTEMD_UNIT") or entry.get("UNIT") or "?"
        if unit.startswith("parking-monitor"):
            continue  # our own alert output echoes the error lines
        if entry.get("_PID") == "1" or entry.get("SYSLOG_IDENTIFIER") == "systemd":
            unit = entry.get("UNIT") or unit
            key = f"{unit}:crashed" if SYSTEMD_FAIL.search(msg) else None
        else:
            key = classify(unit.removesuffix(".service"), msg)
        if key is None or key.split(":", 1)[1] in ignore:
            continue
        found.setdefault(key, []).append(msg[:300])
    return found


def failed_units() -> list[str]:
    out = subprocess.run(
        ["systemctl", "list-units", "--failed", "--plain", "--no-legend", *UNITS],
        capture_output=True, text=True, check=False,
    ).stdout
    return [line.split()[0] for line in out.splitlines() if line.strip()]


def health_ok(url: str) -> bool:
    """200 and JSON status ok: ?detailed=true answers 200 "degraded" when DB/Redis is down."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status == 200 and json.load(r).get("status") in ("ok", "healthy")
    except Exception:  # noqa: BLE001
        return False


def disk_pct() -> int:
    st = os.statvfs("/")
    return round(100 * (1 - st.f_bavail / st.f_blocks))


def due(state: dict, key: str, now: float) -> bool:
    if now - state.get(key, 0) < DEDUP_S:
        return False
    state[key] = now
    return True


def run_minutely(env: dict[str, str], site: str) -> None:
    now = time.time()
    state_file = STATE_DIR / "alerts.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    ignore = {e.strip() for e in env.get("IGNORE_EVENTS", "").split(",") if e.strip()}
    problems: list[str] = []

    for key, lines in new_journal_errors(ignore).items():
        counts_file = STATE_DIR / "errors-today.json"
        counts = json.loads(counts_file.read_text()) if counts_file.exists() else {}
        counts[key] = counts.get(key, 0) + len(lines)
        counts_file.write_text(json.dumps(counts))
        if due(state, f"log:{key}", now):
            sample = "\n".join(lines[-MAX_LINES_IN_ALERT:])
            problems.append(f"ERROR {key} (x{len(lines)})\n{sample}")

    for unit in failed_units():
        if due(state, f"failed:{unit}", now):
            problems.append(f"SERVICE DOWN {unit} (status failed)")

    up = True
    if env.get("HEALTH_URL"):
        up = health_ok(env["HEALTH_URL"])
        if not up and due(state, "health", now):
            problems.append(f"API DOWN {env['HEALTH_URL']} not answering 200 / status ok")
        if up and state.pop("health", None):
            problems.append("API back up")
    up = up and not failed_units()
    day = time.strftime("%Y%m%d")
    with open(STATE_DIR / f"uptime-{day}", "a") as f:
        f.write("1" if up else "0")

    pct = disk_pct()
    if pct >= DISK_LIMIT_PCT and due(state, "disk", now):
        problems.append(f"DISK {pct}% full")

    state_file.write_text(json.dumps(state))
    if problems:
        send(env, f"[{site}] parking alert\n\n" + "\n\n".join(problems))


def run_daily(env: dict[str, str], site: str) -> None:
    yesterday = time.strftime("%Y%m%d", time.localtime(time.time() - 86400))
    samples = ""
    for day in (yesterday, time.strftime("%Y%m%d")):
        f = STATE_DIR / f"uptime-{day}"
        if f.exists():
            samples += f.read_text()
    samples = samples[-1440:]
    uptime = f"{100 * samples.count('1') / len(samples):.2f}%" if samples else "no data"
    counts_file = STATE_DIR / "errors-today.json"
    counts = json.loads(counts_file.read_text()) if counts_file.exists() else {}
    errors = "\n".join(f"  {n}x {k}" for k, n in sorted(counts.items(), key=lambda x: -x[1]))
    send(
        env,
        f"[{site}] daily report\n"
        f"Uptime 24h: {uptime} ({len(samples)} checks)\n"
        f"Disk: {disk_pct()}%\n"
        f"Errors 24h: {sum(counts.values())}\n{errors}".rstrip(),
    )
    counts_file.write_text("{}")
    for old in sorted(STATE_DIR.glob("uptime-*"))[:-7]:
        old.unlink()


def main() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    env = load_env()
    site = env.get("SITE_NAME") or socket.gethostname()
    if "--daily" in sys.argv:
        run_daily(env, site)
    elif "--test" in sys.argv:
        send(env, f"[{site}] parking monitor test: alerts work")
    else:
        run_minutely(env, site)


if __name__ == "__main__":
    main()

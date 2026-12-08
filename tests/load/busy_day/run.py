"""Busy-day soak test: the real stack, simulated hardware, injected failures.

Run from the repo root:

    .venv/bin/python -m tests.load.busy_day.run --quick       # ~200 vehicles
    .venv/bin/python -m tests.load.busy_day.run               # 2000 vehicles

What runs for real (subprocesses, same commands as the systemd units):
gunicorn API (4 UvicornWorkers), event consumer, ARQ critical worker and one
gate-in daemon per IN gate, on a throwaway Postgres + Redis in a temp dir.

What is simulated: Compass controllers (TCP, push RSS edges), ESC/POS network
printers (TCP 9100-style), drivers (IN1/IN2/IN3) and POS operators (HTTP calls
the POS page makes). Report lands in tests/load/busy_day/out/<stamp>/.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import random
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
VENV_BIN = Path(sys.executable).parent
OUT_DIR = Path(__file__).resolve().parent / "out"
TZ = ZoneInfo("Asia/Jakarta")

SITE_NAME = "Parkir Demo Sentosa"
ADMIN_PW = "demo-admin-" + secrets.token_hex(4)
OPERATOR_PW = "demo-kasir-" + secrets.token_hex(4)
LANE_RESET_S = 1  # per-gate hardware_config.lane_reset_seconds (site setting)
OPEN_WAIT_S = 40.0  # > daemon processing timeout (gate_open_timeout_s*3 = 30s)
VEHICLE_BUDGET_S = 120.0  # driver gives up after this long at the gate

# Log events counted per process (ground truth for what the code decided).
LOG_EVENTS = [
    "ticket_event_stale_dropped", "stale_command_dropped", "processing_timeout_reset",
    "cash_entry_command_publish_failed_orphan_tx", "ticket_button_error",
    "ticket_event_duplicate_skipped", "eventlog_consume_error",
    "event_consumer_listen_error_reconnecting", "operator_alert_error",
    "print_giving_up", "print_ticket_failed", "print_ticket_enqueue_failed",
    "print_receipt_failed", "receipt_enqueue_failed", "rss_controller_down_reconnecting",
    "gate_open_failed_hard", "print_failed_alert_publish_error", "cash_entry_ticket_sent",
    "in2_ignored_not_armed", "in2_debounced", "idempotency_check_unavailable",
    "cash_payment_failed", "Traceback",
]
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def now() -> float:
    return time.time()


def iso(t: float | None) -> str:
    return datetime.fromtimestamp(t, TZ).strftime("%H:%M:%S.%f")[:-3] if t else "-"


def free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free port")


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))], 3)


# ─────────────────────────────── fake hardware ───────────────────────────────


def make_controller_class():
    """Subclass of the e2e simulator that splits coalesced frames and timestamps them.

    The base class treats one 1024-byte read as one command, so under load
    "ACK…TRIG1" in one read would hide the open. Imported lazily (env first).
    """
    from tests.e2e.simulator.controller_sim import CompassControllerSimulator

    class Controller(CompassControllerSimulator):
        def __init__(self, gate: str) -> None:
            super().__init__("127.0.0.1", 0)
            self.gate = gate
            self.frames: list[tuple[float, str]] = []
            self._waiters: list[tuple[object, asyncio.Future]] = []

        async def _handle_client(self, reader, writer) -> None:
            self._clients.add(writer)
            buf = b""
            try:
                while True:
                    data = await reader.read(4096)
                    if not data:
                        break
                    buf += data
                    while b"\xa9" in buf:
                        frame, buf = buf.split(b"\xa9", 1)
                        start = frame.rfind(b"\xa6")
                        if start < 0:
                            continue
                        inner = frame[start + 1:].decode("latin-1", "ignore")
                        self._record(inner)
                        resp = self._process_command(b"\xa6" + inner.encode("latin-1") + b"\xa9")
                        if resp:
                            writer.write(resp)
                    await writer.drain()
            except (ConnectionError, asyncio.CancelledError):
                pass
            finally:
                self._clients.discard(writer)
                writer.close()

        def _build_stat_response(self) -> bytes:
            # Real firmware answers STAT with 8 bits (in1..in4, out1..out4); the
            # daemon seeds IN1 from it after a reconnect.
            bits = "".join("1" if b else "0" for b in (self._in1, self._in2, self._in3, self._in4))
            return f"\xa6STAT{bits}0000\xa9".encode("latin-1")

        def _record(self, inner: str) -> None:
            t = now()
            self.frames.append((t, inner))
            for pred, fut in list(self._waiters):
                if not fut.done() and pred(inner):
                    fut.set_result((t, inner))

        @property
        def connected(self) -> bool:
            return bool(self._clients)

        async def wait_frame(self, pred, since: float, timeout: float):
            """First frame matching pred at/after `since` (history first)."""
            hits = [(t, i) for t, i in self.frames if t >= since and pred(i)]
            if hits:
                return hits[0]
            fut = asyncio.get_running_loop().create_future()
            entry = (pred, fut)
            self._waiters.append(entry)
            try:
                return await asyncio.wait_for(fut, timeout)
            except TimeoutError:
                return None
            finally:
                self._waiters.remove(entry)

    return Controller


class FakePrinter:
    """ESC/POS TCP printer: one connection = one job. Extracts the CODE39 barcode."""

    def __init__(self, name: str, port: int) -> None:
        self.name, self.port = name, port
        self.jobs: list[dict] = []
        self.on_ticket = None
        self.server: asyncio.Server | None = None

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", self.port, reuse_address=True)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    async def _handle(self, reader, writer) -> None:
        data = b""
        with contextlib.suppress(Exception):
            while chunk := await asyncio.wait_for(reader.read(65536), 10):
                data += chunk
        writer.close()
        m = re.search(rb"\x1dk\x45(.)", data, re.S)
        barcode = data[m.end(): m.end() + m.group(1)[0]].decode("latin-1") if m else None
        job = {"t": now(), "bytes": len(data), "barcode": barcode, "ticket": b"TIKET PARKIR" in data}
        self.jobs.append(job)
        if job["ticket"] and barcode and self.on_ticket:
            self.on_ticket(self.name, barcode, job["t"])


# ─────────────────────────────── infrastructure ──────────────────────────────


class Stack:
    """Throwaway Postgres + Redis and the app processes."""

    def __init__(self, tmp: Path, logs: Path, n_in: int) -> None:
        self.tmp, self.logs, self.n_in = tmp, logs, n_in
        self.pg_port = free_port(57432)
        if self.pg_port == 56432:
            self.pg_port = free_port(0)
        self.redis_port = free_port(57891)
        self.api_port = free_port(58000)
        self.pgdata = tmp / "pg"
        self.procs: dict[str, subprocess.Popen] = {}
        self.restarts: Counter = Counter()
        self.pg_started = self.redis_started = False
        self.env = {
            **{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "USER")},
            "APP_ENV": "development",
            "DB_HOST": "127.0.0.1", "DB_PORT": str(self.pg_port), "DB_NAME": "parking",
            "DB_USER": "parking", "DB_PASSWORD": "busy-day-" + secrets.token_hex(6),
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(self.redis_port), "REDIS_PASSWORD": "",
            "JWT_SECRET": secrets.token_hex(32), "INTERNAL_API_KEY": secrets.token_hex(24),
            "MOCK_HARDWARE": "false", "MOCK_HARDWARE_DIR": str(tmp / "mock"),
            "SETUP_TOKEN_PATH": str(tmp / "setup-token"), "ENROLL_TOKEN_PATH": str(tmp / "enroll-token"),
            "PARKING_INSTALL_ROOT": str(tmp), "APP_TIMEZONE": "Asia/Jakarta",
            "LOG_LEVEL": "INFO", "PYTHONUNBUFFERED": "1", "PYTHONPATH": str(ROOT),
            "TELEGRAM_BOT_TOKEN": "", "SETTLEMENT_SFTP_HOST": "",
        }

    def _run(self, *cmd: str) -> None:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    def start_infra(self) -> None:
        self._run("initdb", "-D", str(self.pgdata), "-U", "parking", "--auth=trust", "-E", "UTF8")
        self.pg_ctl("start")
        self.pg_started = True
        self._run("createdb", "-h", "127.0.0.1", "-p", str(self.pg_port), "-U", "parking", "parking")
        self.procs["redis"] = subprocess.Popen(
            ["redis-server", "--port", str(self.redis_port), "--bind", "127.0.0.1", "--save", "",
             "--appendonly", "no", "--dir", str(self.tmp), "--enable-debug-command", "local"],
            stdout=open(self.logs / "redis.log", "ab"), stderr=subprocess.STDOUT,  # noqa: SIM115 - child owns it
            start_new_session=True,
        )
        self.redis_started = True
        for _ in range(50):
            if subprocess.run(["redis-cli", "-p", str(self.redis_port), "ping"],
                              capture_output=True).stdout.strip() == b"PONG":
                return
            time.sleep(0.1)
        raise RuntimeError("redis did not start")

    def pg_ctl(self, action: str, *extra: str) -> None:
        opts = f"-p {self.pg_port} -k {self.tmp} -c listen_addresses=127.0.0.1 -c max_connections=100"
        self._run("pg_ctl", "-D", str(self.pgdata), "-o", opts, "-l", str(self.logs / "postgres.log"),
                  "-w", action, *extra)

    COMMANDS = {
        "api": lambda s: [str(VENV_BIN / "gunicorn"), "api.app.main:app", "-w", "4", "-k",
                          "uvicorn.workers.UvicornWorker", "--bind", f"127.0.0.1:{s.api_port}"],
        "events": lambda s: [str(VENV_BIN / "python"), "-m", "api.app.services.event_consumer_main"],
        "worker": lambda s: [str(VENV_BIN / "arq"), "workers.settings.CriticalWorkerSettings"],
    }
    SMALL_POOL = {"DB_POOL_SIZE": "3", "DB_MAX_OVERFLOW": "2"}  # as the systemd units

    def start(self, name: str) -> None:
        if name.startswith("daemon:"):
            cmd = [str(VENV_BIN / "python"), "-m", "daemons.cli", "--gate-id", name.split(":", 1)[1]]
            env = self.env
        else:
            cmd = self.COMMANDS[name](self)
            env = {**self.env, **(self.SMALL_POOL if name in ("events", "worker") else {})}
        log = open(self.logs / f"{name.replace(':', '_')}.log", "ab")  # noqa: SIM115 - child owns it
        log.write(f"\n===== start {datetime.now(TZ).isoformat()} =====\n".encode())
        log.flush()
        self.procs[name] = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log,
                                            stderr=subprocess.STDOUT, start_new_session=True)
        self.restarts[name] += 1

    def stop(self, name: str, sig: int = signal.SIGTERM, timeout: float = 15) -> None:
        p = self.procs.get(name)
        if p is None or p.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, sig)
        try:
            p.wait(timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            p.wait(5)

    def teardown(self) -> None:
        for name in [n for n in self.procs if n != "redis"]:
            with contextlib.suppress(Exception):
                self.stop(name, timeout=8)
        if self.redis_started:
            subprocess.run(["redis-cli", "-p", str(self.redis_port), "shutdown", "nosave"],
                           capture_output=True)
            with contextlib.suppress(Exception):
                self.stop("redis", timeout=5)
        if self.pg_started:
            subprocess.run(["pg_ctl", "-D", str(self.pgdata), "-m", "immediate", "-w", "stop"],
                           capture_output=True)
        self.pg_started = self.redis_started = False

    @property
    def db_url(self) -> str:
        return f"postgresql+asyncpg://parking:x@127.0.0.1:{self.pg_port}/parking"

    def dead(self) -> list[str]:
        return [n for n, p in self.procs.items() if p.poll() is not None]


# ─────────────────────────────── seeding ──────────────────────────────────────


async def seed(stack: Stack, controllers: dict, printers: dict, receipt_port: int) -> dict:
    """Schema via create_all (alembic is not used here), then the quickstart path."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import api.app.models  # noqa: F401  (registers every table)
    from api.app.models import Gate, Printer, User, VehicleType
    from api.app.models.base import Base
    from api.app.services.quickstart import provision_quickstart
    from api.app.utils.password import hash_password

    engine = create_async_engine(stack.db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)
    async with session() as db:
        await provision_quickstart(
            db, admin_password=ADMIN_PW, site_name=SITE_NAME, site_city="Kota Demo",
            in_count=stack.n_in, out_count=2, area_capacity=5000, gate_base_ip="127.0.0.1",
            delete_setup_token=False,
        )
        vts = {v.code: v for v in (await db.execute(select(VehicleType))).scalars()}
        for v in vts.values():
            # Short real dwells: without this every fee is 0 (15-min grace) and
            # "sim == DB == report" would be a meaningless 0 == 0 == 0.
            v.grace_period_minutes = 0
        gates = {g.code: g for g in (await db.execute(select(Gate))).scalars()}
        out_types = {}
        for code, g in gates.items():
            if g.direction == "IN":
                g.controller_host, g.controller_port = "127.0.0.1", controllers[code].port
                g.hardware_config = {
                    "lane_type": "MIXED",
                    "ticket_printer": {"enabled": True},
                    "lane_reset_seconds": LANE_RESET_S,
                }
                db.add(Printer(gate_id=code, gate_type="IN", name=f"Printer {code}", mode="NETWORK",
                               ip_address="127.0.0.1", port=printers[code].port,
                               paper_remaining=100000, paper_capacity=100000))
            else:
                vt = vts["MOTOR"] if code.endswith("01") else vts["MOBIL"]
                out_types[code] = vt.code
                g.hardware_config = {
                    "lane_type": "SINGLE",
                    "default_vehicle_type_id": vt.id,
                    "receipt_printer": {"enabled": True},
                }
                db.add(Printer(gate_id=code, gate_type="OUT", name=f"Struk {code}", mode="NETWORK",
                               ip_address="127.0.0.1", port=receipt_port,
                               paper_remaining=100000, paper_capacity=100000))
        for i in (1, 2):
            db.add(User(username=f"kasir{i}", full_name=f"Kasir Demo {i}", role="operator",
                        password_hash=hash_password(OPERATOR_PW), is_active=True))
        await db.commit()
        result = {
            "gates": {c: {"id": g.id, "direction": g.direction} for c, g in gates.items()},
            "out_types": out_types,
            "fees": {c: (v.hourly_rate, v.tariff_mode, v.first_block_hours) for c, v in vts.items()},
        }
    await engine.dispose()
    return result


# ─────────────────────────────── traffic ─────────────────────────────────────


@dataclass
class Vehicle:
    vid: int
    gate: str
    plate: str
    attempts: int = 0
    presses: list[float] = field(default_factory=list)
    first_t: float | None = None
    open_t: float | None = None
    open_latency: float | None = None
    gave_up: bool = False


@dataclass
class Metrics:
    http: dict = field(default_factory=lambda: defaultdict(list))  # endpoint -> [(t, status, s)]
    vehicles: list[Vehicle] = field(default_factory=list)
    tickets: list[dict] = field(default_factory=list)
    paid: dict = field(default_factory=dict)  # tx_id -> {fee, barcode, t, ...}
    exit_problems: list[dict] = field(default_factory=list)
    phases: list[dict] = field(default_factory=list)
    sent: int = 0


def plate_for(i: int) -> str:
    rng = random.Random(i)
    return f"B {1000 + i % 9000} {''.join(rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(3))}"


async def drive_lane(gate: str, ctl, vehicles: list[Vehicle], m: Metrics, stop: asyncio.Event) -> None:
    """One lane, one vehicle at a time — exactly how a physical lane works."""
    def is_welcome(f: str) -> bool:
        return "Selamat" in f

    def is_open(f: str) -> bool:
        return f in ("TRIG1", "OPEN1")

    for v in vehicles:
        if stop.is_set():
            return
        await asyncio.sleep(random.uniform(0.2, 1.5))  # gap to the next car
        v.first_t = now()
        m.vehicles.append(v)
        m.sent += 1
        while now() - v.first_t < VEHICLE_BUDGET_S and v.open_t is None:
            v.attempts += 1
            t_in1 = now()
            ctl.set_in1(True)
            if await ctl.wait_frame(is_welcome, t_in1, 10) is None:
                # Daemon down / lane busy: the driver rolls back and forward again.
                ctl.set_in1(False)
                await asyncio.sleep(3)
                continue
            await asyncio.sleep(random.uniform(0.3, 1.0))  # reach for the button
            t_press = now()
            v.presses.append(t_press)
            ctl.set_in2(True)
            ctl.set_in2(False)
            hit = await ctl.wait_frame(is_open, t_press, OPEN_WAIT_S)
            if hit is None:
                ctl.set_in1(False)  # nothing happened; back up and retry
                await asyncio.sleep(3.5)  # IN2 debounce is 3s
                continue
            v.open_t = hit[0]
            v.open_latency = hit[0] - t_press
        if v.open_t is None:
            v.gave_up = True
            ctl.set_in1(False)
            await asyncio.sleep(3.5)
            continue
        await asyncio.sleep(0.3)
        ctl.set_in1(False)  # car moves through the barrier
        await asyncio.sleep(0.3)
        ctl.set_in3(True)
        await asyncio.sleep(0.4)
        ctl.set_in3(False)
        await asyncio.sleep(LANE_RESET_S + 0.4)


class Http:
    """httpx client that records latency and status per endpoint."""

    def __init__(self, base: str, m: Metrics) -> None:
        import httpx

        self.c = httpx.AsyncClient(base_url=base, timeout=30)
        self.m = m

    async def call(self, method: str, path: str, label: str | None = None, **kw):
        t0 = now()
        try:
            r = await self.c.request(method, path, **kw)
            if r.status_code == 401 and not path.startswith("/api/auth/"):
                # Same as frontend useApi: refresh the session once, retry.
                # (Access tokens last 30 min by default.)
                rr = await self.c.post("/api/auth/refresh")
                if rr.status_code == 200:
                    r = await self.c.request(method, path, **kw)
            self.m.http[label or path].append((t0, r.status_code, now() - t0))
            return r
        except Exception as e:
            self.m.http[label or path].append((t0, f"EXC:{type(e).__name__}", now() - t0))
            return None

    async def login(self, user: str, pw: str) -> None:
        for _ in range(30):
            r = await self.call("POST", "/api/auth/login", json={"username": user, "password": pw})
            if r is not None and r.status_code == 200:
                return
            await asyncio.sleep(2)
        raise RuntimeError(f"login failed for {user}")


async def operator(name: str, gate_code: str, gate_id: int, q: asyncio.Queue, base: str, m: Metrics) -> None:
    """A cashier at one exit booth, mirroring frontend/stores/gate.js."""
    http = Http(base, m)
    await http.login(name, OPERATOR_PW)
    try:
        while (item := await q.get()) is not None:
            barcode, plate = item
            await asyncio.sleep(random.uniform(0.1, 0.4))  # scan
            await pay_one(http, gate_code, gate_id, barcode, plate, m)
    finally:
        await http.c.aclose()


async def pay_one(http: Http, gate_code: str, gate_id: int, barcode: str, plate: str, m: Metrics) -> None:
    lookup = tx = None
    for attempt in range(8):
        r = await http.call("POST", "/api/payments/lookup",
                            json={"barcode": barcode, "card_number": None, "plate_number": None,
                                  "gate_out_id": gate_id})
        if r is not None and r.status_code == 200:
            lookup = r.json()
            break
        await asyncio.sleep(1 + attempt)
    if not lookup or not lookup.get("found"):
        m.exit_problems.append({"barcode": barcode, "problem": "lookup_failed_or_not_found",
                                "resp": lookup, "t": now()})
        return
    tx = lookup["transaction"]
    fee = lookup["fee"]
    retried = False
    for attempt in range(10):
        r = await http.call(
            "POST", "/api/payments/cash",
            headers={"X-Idempotency-Key": f"cash:{tx['id']}"},
            json={"gate_id": gate_code, "gate_out_id": gate_id, "barcode": barcode,
                  "plate_number": tx.get("plate_number") or plate, "paid_amount": None,
                  "expected_fee": fee, "vehicle_type_id": tx.get("vehicle_type_id")},
        )
        if r is None or r.status_code >= 500 or r.status_code == 429:
            retried = True
            await asyncio.sleep(1 + attempt)
            continue
        body = r.json()
        if r.status_code == 409 and body.get("fee") is not None:
            fee = body["fee"]  # block boundary crossed: POS shows the new fare, operator re-confirms
            continue
        if body.get("success"):
            m.paid[tx["id"]] = {"fee": body["fee"], "barcode": barcode, "t": now(), "gate": gate_code,
                                "retried": retried, "receipt_queued": body.get("receipt_queued")}
            return
        if retried and "No active transaction" in (body.get("message") or ""):
            # An earlier attempt committed but its response was lost: verify in DB later.
            m.paid[tx["id"]] = {"fee": fee, "barcode": barcode, "t": now(), "gate": gate_code,
                                "retried": True, "unconfirmed": True}
            return
        m.exit_problems.append({"barcode": barcode, "tx_id": tx["id"], "problem": "cash_rejected",
                                "status": r.status_code, "resp": body, "t": now()})
        return
    m.exit_problems.append({"barcode": barcode, "tx_id": tx["id"], "problem": "cash_gave_up", "t": now()})


# ─────────────────────────────── failure phases ──────────────────────────────


async def run_phases(stack: Stack, printers: dict, m: Metrics, total: int, stop: asyncio.Event,
                     in_gates: list[str], printer_outage_s: float) -> None:
    def kill_api_worker() -> str:
        master = stack.procs["api"].pid
        kids = subprocess.run(["pgrep", "-P", str(master)], capture_output=True, text=True).stdout.split()
        if not kids:
            return "no worker found"
        victim = random.choice(kids)
        os.kill(int(victim), signal.SIGKILL)
        return f"SIGKILL gunicorn worker pid {victim} (of {len(kids)})"

    async def restart(name: str, down_s: float) -> str:
        await asyncio.to_thread(stack.stop, name)
        await asyncio.sleep(down_s)  # systemd RestartSec
        stack.start(name)
        return f"SIGTERM {name}, down {down_s}s (systemd RestartSec), restarted"

    async def redis_sleep() -> str:
        p = await asyncio.create_subprocess_exec(
            "redis-cli", "-p", str(stack.redis_port), "DEBUG", "SLEEP", "5",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await p.communicate()
        return f"redis DEBUG SLEEP 5 -> {out.decode().strip()}"

    async def pg_restart() -> str:
        t0 = now()
        await asyncio.to_thread(stack.pg_ctl, "restart", "-m", "fast")
        return f"pg_ctl restart -m fast took {now() - t0:.1f}s"

    async def printer_outage() -> str:
        for p in printers.values():
            await p.stop()
        await asyncio.sleep(printer_outage_s)
        for p in printers.values():
            await p.start()
        return f"all {len(printers)} entry printers refused connections for {printer_outage_s}s"

    async def api_kill() -> str:
        return kill_api_worker()

    plan = [
        ("a", "event consumer restart", lambda: restart("events", 5)),
        ("b", f"gate daemon restart ({in_gates[0]})", lambda: restart(f"daemon:{in_gates[0]}", 2)),
        ("c", "Redis stall 5s", redis_sleep),
        ("d", "Postgres restart", pg_restart),
        ("e", "entry printers unreachable", printer_outage),
        ("f", "API worker SIGKILL", api_kill),
    ]
    fractions = [0.12, 0.26, 0.40, 0.54, 0.68, 0.82]
    last_end = 0.0
    for (key, label, action), frac in zip(plan, fractions, strict=True):
        while m.sent < frac * total or now() - last_end < 60:
            if stop.is_set():
                return
            await asyncio.sleep(0.5)
        phase = {"key": key, "label": label, "start": now(), "sent_at_start": m.sent}
        print(f"[{iso(now())}] PHASE {key}: {label} ...", flush=True)
        try:
            phase["action"] = await action()
        except Exception as e:  # the harness must keep going and report it
            phase["action"] = f"FAILED: {e!r}"
        phase["end"] = now()
        last_end = phase["end"]
        m.phases.append(phase)
        print(f"[{iso(now())}] PHASE {key} done: {phase['action']}", flush=True)


# ─────────────────────────────── reconciliation ──────────────────────────────


async def collect_db(stack: Stack) -> dict:
    import asyncpg

    conn = await asyncpg.connect(host="127.0.0.1", port=stack.pg_port, user="parking", database="parking")
    try:
        txs = [dict(r) for r in await conn.fetch(
            "SELECT t.id, t.barcode, t.status, t.fee, t.paid_amount, t.payment_method, t.entry_time, "
            "t.exit_time, g.code AS gate FROM parking_transactions t JOIN gates g ON g.id = t.gate_in_id")]
        alerts = [dict(r) for r in await conn.fetch(
            "SELECT a.alert_type, a.message, a.created_at, g.code AS gate FROM operator_alerts a "
            "LEFT JOIN gates g ON g.id = a.gate_id")]
        completed_sum = await conn.fetchval(
            "SELECT coalesce(sum(fee),0) FROM parking_transactions WHERE status='COMPLETED'")
    finally:
        await conn.close()
    for r in txs:
        r["entry"] = r["entry_time"].timestamp() if r["entry_time"] else None
    for a in alerts:
        a["t"] = a["created_at"].timestamp()
    return {"txs": txs, "alerts": alerts, "completed_sum": int(completed_sum)}


LOG_TS = re.compile(r"^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d(?:\.\d+)?)(Z?)")


def log_time(line: str) -> float | None:
    """Epoch of a dev-console log line: '...T..Z' is UTC, 'YYYY-MM-DD HH:MM:SS' is local."""
    m = LOG_TS.match(line)
    if not m:
        return None
    dt = datetime.fromisoformat(f"{m[1]}T{m[2]}")
    return dt.replace(tzinfo=ZoneInfo("UTC") if m[3] else TZ).timestamp()


def scan_logs(logs: Path) -> dict:
    """Count decision events per process log, with timestamps for phase windows."""
    counts: dict[str, Counter] = {}
    stamps: dict[str, list[float]] = defaultdict(list)
    for f in sorted(logs.glob("*.log")):
        c = Counter()
        for line in f.read_text(errors="ignore").splitlines():
            line = ANSI.sub("", line)
            for ev in LOG_EVENTS:
                if ev in line:
                    c[ev] += 1
                    if ts := log_time(line):
                        stamps[ev].append(ts)
            if re.search(r'" [5]\d\d ', line):  # gunicorn access log 5xx
                c["http_5xx_access_log"] += 1
        if c:
            counts[f.stem] = dict(c)
    return {"counts": counts, "stamps": stamps}


def classify(m: Metrics, db: dict, printed: dict) -> list[dict]:
    """One row per vehicle: which transactions its window produced and what the driver got."""
    by_gate = defaultdict(list)
    for v in m.vehicles:
        by_gate[v.gate].append(v)
    txs_by_gate = defaultdict(list)
    for t in db["txs"]:
        txs_by_gate[t["gate"]].append(t)
    alerts_by_gate = defaultdict(list)
    for a in db["alerts"]:
        alerts_by_gate[a["gate"]].append(a)
    rows = []
    for gate, vs in by_gate.items():
        vs.sort(key=lambda v: v.first_t)
        for i, v in enumerate(vs):
            lo = v.first_t
            hi = vs[i + 1].first_t if i + 1 < len(vs) else float("inf")
            txs = [t for t in txs_by_gate[gate] if t["entry"] is not None and lo <= t["entry"] < hi]
            alerts = [a for a in alerts_by_gate[gate] if lo <= a["t"] < min(hi, lo + VEHICLE_BUDGET_S) + 40]
            alert_types = sorted({a["alert_type"] for a in alerts})
            got_paper = [t for t in txs if t["id"] in printed]
            if len(txs) > 1:
                cat = "DUPLICATE"
            elif not txs:
                cat = "OPEN_WITHOUT_TX" if v.open_t else ("NO_TX_WITH_ALERT" if alerts else "LOST")
            elif not v.open_t:
                cat = "TX_WITHOUT_OPEN"
            elif got_paper:
                cat = "OK"
            elif "PRINT_FAILED" in alert_types:
                cat = "PRINTER_OUTAGE"
            else:
                cat = "SILENT_NO_PRINT"
            rows.append({"vid": v.vid, "gate": gate, "category": cat, "attempts": v.attempts,
                         "presses": len(v.presses), "first_t": v.first_t, "open_t": v.open_t,
                         "tx_ids": [t["id"] for t in txs], "barcodes": [t["barcode"] for t in txs],
                         "alerts": alert_types, "gave_up": v.gave_up})
    return rows


def lat(values: list[float]) -> dict:
    return {"n": len(values), "p50": pct(values, 50), "p95": pct(values, 95),
            "max": round(max(values), 3) if values else None}


def build_report(args, stack: Stack, m: Metrics, db: dict, logs: dict, printers: dict,
                 receipt: FakePrinter, revenue_api: dict, t_start: float, t_end: float,
                 seed_info: dict) -> dict:
    # Ticket on paper -> transaction id (barcode + gate + time; barcodes recycle).
    printed: dict[int, dict] = {}
    for tk in m.tickets:
        cands = [t for t in db["txs"] if t["barcode"] == tk["barcode"] and t["gate"] == tk["gate"]
                 and t["entry"] is not None and t["entry"] <= tk["t"] + 1]
        if cands:
            printed[max(cands, key=lambda t: t["entry"])["id"]] = tk
    rows = classify(m, db, printed)
    cats = Counter(r["category"] for r in rows)
    tx_by_id = {t["id"]: t for t in db["txs"]}

    paid_ids = set(m.paid)
    stuck_paid = [i for i in paid_ids if tx_by_id.get(i, {}).get("status") != "COMPLETED"]
    sim_sum = sum(int(tx_by_id[i]["fee"] if m.paid[i].get("unconfirmed") and i in tx_by_id
                      else m.paid[i]["fee"]) for i in paid_ids)
    zero_fee = [i for i in paid_ids if not m.paid[i]["fee"]]
    active = [t for t in db["txs"] if t["status"] == "ACTIVE"]
    outage_ids = {i for r in rows if r["category"] == "PRINTER_OUTAGE" for i in r["tx_ids"]}
    silent_ids = {i for r in rows if r["category"] == "SILENT_NO_PRINT" for i in r["tx_ids"]}
    active_breakdown = Counter(
        "printer_outage_ticket" if t["id"] in outage_ids else
        "silent_no_print" if t["id"] in silent_ids else
        "printed_not_paid" if t["id"] in printed else "other"
        for t in active)
    alerts = Counter(a["alert_type"] for a in db["alerts"])

    endpoints = {}
    for ep, calls in m.http.items():
        statuses = Counter(str(s) for _, s, _ in calls)
        errors = sum(n for s, n in statuses.items() if s.startswith(("5", "EXC")))
        endpoints[ep] = {"calls": len(calls), "statuses": dict(statuses), "errors_5xx_or_exc": errors,
                         "error_rate": round(errors / len(calls), 4) if calls else 0,
                         "latency_s": lat([d for _, s, d in calls if s == 200])}
    open_lat = [v.open_latency for v in m.vehicles if v.open_latency is not None]

    phases = []
    for ph in m.phases:
        lo, hi = ph["start"], ph["end"] + 45
        prow = [r for r in rows if r["first_t"] and lo - 40 <= r["first_t"] < hi]
        phases.append({
            **{k: ph[k] for k in ("key", "label", "action", "sent_at_start")},
            "start": iso(ph["start"]), "end": iso(ph["end"]), "duration_s": round(ph["end"] - ph["start"], 1),
            "vehicles_in_window": dict(Counter(r["category"] for r in prow)),
            "alerts_in_window": dict(Counter(a["alert_type"] for a in db["alerts"] if lo <= a["t"] < hi)),
            "http_errors_in_window": {ep: sum(1 for t, s, _ in calls if lo <= t < hi and
                                              str(s).startswith(("5", "EXC")))
                                      for ep, calls in m.http.items()
                                      if any(lo <= t < hi and str(s).startswith(("5", "EXC"))
                                             for t, s, _ in calls)},
            "open_latency_in_window": lat([v.open_latency for v in m.vehicles
                                           if v.open_latency is not None and lo - 40 <= v.presses[-1] < hi]),
            "log_events_in_window": {ev: sum(1 for t in ts if lo <= t < hi)
                                     for ev, ts in logs["stamps"].items() if any(lo <= t < hi for t in ts)},
        })

    checks = {
        "duplicates == 0": cats["DUPLICATE"] == 0,
        "entries lost (no tx, no alert) == 0": cats["LOST"] == 0,
        "gate opened without transaction == 0": cats["OPEN_WITHOUT_TX"] == 0,
        "paid by simulator but not COMPLETED == 0": not stuck_paid,
        "sim revenue == DB COMPLETED revenue": sim_sum == db["completed_sum"],
        "DB revenue == report API revenue": db["completed_sum"] == revenue_api.get("total_revenue"),
        "every paid fee > 0": not zero_fee,
        "printer-outage tickets have PRINT_FAILED alerts": all(
            "PRINT_FAILED" in r["alerts"] for r in rows if r["category"] == "PRINTER_OUTAGE"),
        "tickets on paper not paid == 0 (exit drain)": active_breakdown["printed_not_paid"] == 0,
        "silently unprinted tickets == 0": cats["SILENT_NO_PRINT"] == 0,
        "tx without gate open == 0": cats["TX_WITHOUT_OPEN"] == 0,
        "no exit-side problems": not m.exit_problems,
    }
    return {
        "run": {"code_sha": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                           capture_output=True, text=True).stdout.strip(),
                "mode": "quick" if args.quick else "full", "vehicles_requested": args.vehicles,
                "in_gates": args.in_gates, "out_gates": 2, "started": datetime.fromtimestamp(t_start, TZ).isoformat(),
                "finished": datetime.fromtimestamp(t_end, TZ).isoformat(),
                "duration_min": round((t_end - t_start) / 60, 1), "site": SITE_NAME,
                "ports": {"postgres": stack.pg_port, "redis": stack.redis_port, "api": stack.api_port},
                "process_starts": dict(stack.restarts), "lane_reset_seconds": LANE_RESET_S,
                "dwell_s": [args.dwell_min, args.dwell_max], "tariffs": seed_info["fees"],
                "exit_lanes": seed_info["out_types"]},
        "checks": checks,
        "totals": {
            "vehicles_sent": len(m.vehicles),
            "vehicles_gate_opened": sum(1 for v in m.vehicles if v.open_t),
            "vehicles_gave_up": sum(1 for v in m.vehicles if v.gave_up),
            "button_presses": sum(len(v.presses) for v in m.vehicles),
            "vehicles_needing_retry": sum(1 for v in m.vehicles if len(v.presses) > 1),
            "entries_created": len(db["txs"]),
            "tickets_printed": len(m.tickets),
            "ticket_jobs_on_printers": sum(len(p.jobs) for p in printers.values()),
            "receipts_printed": len(receipt.jobs),
            "exits_paid": len(m.paid),
            "exits_paid_after_retry": sum(1 for p in m.paid.values() if p.get("retried")),
            "stuck_active_but_paid": len(stuck_paid),
            "revenue_simulator": sim_sum,
            "revenue_db_completed": db["completed_sum"],
            "revenue_report_api": revenue_api.get("total_revenue"),
            "report_api_completed": revenue_api.get("completed_transactions"),
            "active_at_end": len(active),
            "active_breakdown": dict(active_breakdown),
        },
        "categories": dict(cats),
        "alerts_by_type": dict(alerts),
        "latency_s": {"press_to_gate_open": lat(open_lat),
                      "lookup": endpoints.get("/api/payments/lookup", {}).get("latency_s"),
                      "cash_pay": endpoints.get("/api/payments/cash", {}).get("latency_s")},
        "endpoints": endpoints,
        "phases": phases,
        "log_events": logs["counts"],
        "exit_problems": m.exit_problems[:50],
        "anomalies": [r for r in rows if r["category"] not in ("OK", "PRINTER_OUTAGE")][:200],
        "dead_processes_at_end": getattr(stack, "dead_at_end", []),
    }


def render_md(r: dict) -> str:
    t, run = r["totals"], r["run"]
    L = []
    w = L.append
    ok_all = all(r["checks"].values())
    w(f"# Busy-day soak test — {run['site']} (code {run['code_sha']})\n")
    w(f"Run: **{run['mode']}**, {t['vehicles_sent']} vehicles, {run['in_gates']} entry lanes + "
      f"{run['out_gates']} exit booths, {run['started']} → {run['finished']} ({run['duration_min']} min).\n")
    w(f"Overall: **{'ALL CHECKS PASS' if ok_all else 'SOME CHECKS FAIL'}**\n")
    w("## Checks\n\n| Check | Result |\n|---|---|")
    for k, v in r["checks"].items():
        w(f"| {k} | {'PASS' if v else '**FAIL**'} |")
    w("\n## Totals\n\n| Metric | Value |\n|---|---|")
    for k, v in t.items():
        w(f"| {k} | {v} |")
    w("\n## Entry outcome per vehicle\n\n| Category | Vehicles | Meaning |\n|---|---|---|")
    meaning = {
        "OK": "ticket printed, gate opened, one transaction",
        "PRINTER_OUTAGE": "gate opened, no paper, PRINT_FAILED alert raised (expected during phase e)",
        "NO_TX_WITH_ALERT": "no transaction, but the operator got an alert",
        "LOST": "no transaction and no alert (must be 0)",
        "DUPLICATE": "more than one transaction for one vehicle (must be 0)",
        "TX_WITHOUT_OPEN": "transaction created but the gate never opened",
        "OPEN_WITHOUT_TX": "gate opened with no transaction",
        "SILENT_NO_PRINT": "transaction + gate open, no paper and no alert",
    }
    for k, v in sorted(r["categories"].items(), key=lambda kv: -kv[1]):
        w(f"| {k} | {v} | {meaning.get(k, '')} |")
    w("\n## Operator alerts\n\n| Type | Count |\n|---|---|")
    for k, v in r["alerts_by_type"].items():
        w(f"| {k} | {v} |")
    w("\n## Latency (seconds)\n\n| Step | n | p50 | p95 | max |\n|---|---|---|---|---|")
    for k, v in r["latency_s"].items():
        if v:
            w(f"| {k} | {v['n']} | {v['p50']} | {v['p95']} | {v['max']} |")
    w("\npress_to_gate_open includes the daemon's fixed 2 s wait after handing the ticket "
      "to the print worker (NETWORK printer mode).\n")
    w("## Endpoints\n\n| Endpoint | Calls | Status codes | 5xx/exc | Error rate |\n|---|---|---|---|---|")
    for ep, e in r["endpoints"].items():
        w(f"| {ep} | {e['calls']} | {e['statuses']} | {e['errors_5xx_or_exc']} | {e['error_rate']:.2%} |")
    w("\n## Failure phases\n")
    for ph in r["phases"]:
        w(f"### ({ph['key']}) {ph['label']} — {ph['start']} → {ph['end']}\n")
        w(f"- Action: {ph['action']} (after {ph['sent_at_start']} vehicles)")
        w(f"- Vehicles around the window: {ph['vehicles_in_window']}")
        w(f"- Alerts in window: {ph['alerts_in_window'] or 'none'}")
        w(f"- HTTP errors in window: {ph['http_errors_in_window'] or 'none'}")
        ol = ph["open_latency_in_window"]
        w(f"- Press→open in window: n={ol['n']} p50={ol['p50']} p95={ol['p95']} max={ol['max']}")
        w(f"- Log decisions in window: {ph['log_events_in_window'] or 'none'}\n")
    w("## Log decision counters (per process)\n")
    for proc, c in r["log_events"].items():
        w(f"- **{proc}**: {c}")
    if r["anomalies"]:
        w("\n## Anomalies (first 200)\n\n| vid | gate | category | presses | tx ids | barcodes | alerts |\n"
          "|---|---|---|---|---|---|---|")
        for a in r["anomalies"]:
            w(f"| {a['vid']} | {a['gate']} | {a['category']} | {a['presses']} | {a['tx_ids']} | "
              f"{a['barcodes']} | {a['alerts']} |")
    if r["exit_problems"]:
        w("\n## Exit problems\n")
        for p in r["exit_problems"]:
            w(f"- {json.dumps(p, default=str)}")
    w(f"\nProcess starts: {run['process_starts']}. Dead at end: {r['dead_processes_at_end'] or 'none'}.\n")
    return "\n".join(L)


# ─────────────────────────────── main ────────────────────────────────────────


async def wait_until(pred, timeout: float, what: str) -> None:
    t0 = now()
    while now() - t0 < timeout:
        if await pred():
            return
        await asyncio.sleep(0.5)
    raise RuntimeError(f"timeout waiting for {what}")


async def main_async(args, stack: Stack, run_dir: Path) -> dict:
    import logging

    import structlog

    # The e2e simulator logs every frame at INFO; keep the console readable.
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    Controller = make_controller_class()
    in_gates = [f"GIN-{i + 1:02d}" for i in range(args.in_gates)]
    controllers = {g: Controller(g) for g in in_gates}
    for c in controllers.values():
        await c.start()
    printers = {g: FakePrinter(g, free_port(59100 + i)) for i, g in enumerate(in_gates)}
    receipt = FakePrinter("receipts", free_port(59200))
    for p in [*printers.values(), receipt]:
        await p.start()

    seed_info = await seed(stack, controllers, printers, receipt.port)
    gates = seed_info["gates"]
    print(f"[{iso(now())}] seeded: {list(gates)}; pg={stack.pg_port} redis={stack.redis_port} "
          f"api={stack.api_port}", flush=True)

    stack.start("api")
    stack.start("worker")
    for g in in_gates:
        stack.start(f"daemon:{g}")
    base = f"http://127.0.0.1:{stack.api_port}"
    probe = Http(base, Metrics())

    async def api_up() -> bool:
        r = await probe.call("GET", "/api/health")
        return r is not None and r.status_code == 200

    await wait_until(api_up, 90, "API health")
    await wait_until(lambda: asyncio.sleep(0, all(c.connected for c in controllers.values())), 60,
                     "daemons connected to controllers")
    # Warm-up: one IN1 cycle per lane creates parking.eventlog.<gate> so the
    # consumer's first SCAN finds every stream (no 30 s discovery gap).
    for c in controllers.values():
        t0 = now()
        c.set_in1(True)
        await c.wait_frame(lambda f: "Selamat" in f, t0, 15)
        await asyncio.sleep(2.5)
        c.set_in1(False)  # held >2 s: daemon treats it as backed up -> IDLE
    await asyncio.sleep(1)
    stack.start("events")
    await asyncio.sleep(4)

    m = Metrics()

    def on_ticket(gate: str, barcode: str, t: float) -> None:
        m.tickets.append({"gate": gate, "barcode": barcode, "t": t})
        dwell = random.uniform(args.dwell_min, args.dwell_max)
        asyncio.get_running_loop().call_later(dwell, exit_queue_put, barcode)

    out_codes = [c for c, g in gates.items() if g["direction"] == "OUT"]
    queues = {c: asyncio.Queue() for c in out_codes}

    def exit_queue_put(barcode: str) -> None:
        # ~65% motorcycles (MOTOR booth), the rest cars (MOBIL booth).
        code = out_codes[0] if random.random() < 0.65 else out_codes[1]
        queues[code].put_nowait((barcode, plate_for(random.randint(0, 99999))))

    for p in printers.values():
        p.on_ticket = on_ticket

    vehicles = [Vehicle(i, in_gates[i % len(in_gates)], plate_for(i)) for i in range(args.vehicles)]
    stop = asyncio.Event()
    t_start = now()
    ops = [asyncio.create_task(operator(f"kasir{i + 1}", code, gates[code]["id"], queues[code], base, m))
           for i, code in enumerate(out_codes)]
    phases = asyncio.create_task(
        run_phases(stack, printers, m, args.vehicles, stop, in_gates, args.printer_outage_s)
        if not args.no_faults else asyncio.sleep(0))

    async def progress() -> None:
        while not stop.is_set():
            await asyncio.sleep(30)
            print(f"[{iso(now())}] sent={m.sent} opened={sum(1 for v in m.vehicles if v.open_t)} "
                  f"tickets={len(m.tickets)} paid={len(m.paid)} dead={stack.dead()}", flush=True)
            for name in stack.dead():
                if name != "redis" and args.respawn:
                    print(f"  respawning dead process {name}", flush=True)
                    stack.start(name)

    prog = asyncio.create_task(progress())
    try:
        await asyncio.gather(*(drive_lane(g, controllers[g], [v for v in vehicles if v.gate == g], m, stop)
                               for g in in_gates))
    finally:
        print(f"[{iso(now())}] entry traffic done; draining exits", flush=True)
    await asyncio.sleep(args.dwell_max + 15)  # last tickets reach the queue
    for q in queues.values():
        q.put_nowait(None)
    await asyncio.gather(*ops)
    stop.set()
    phases.cancel()
    prog.cancel()
    t_end = now()
    await asyncio.sleep(3)

    admin = Http(base, Metrics())
    await admin.login("admin", ADMIN_PW)
    d0 = datetime.fromtimestamp(t_start, TZ).date().isoformat()
    d1 = datetime.fromtimestamp(t_end, TZ).date().isoformat()
    r = await admin.call("GET", "/api/reports/summary", params={"date_from": d0, "date_to": d1})
    revenue_api = r.json() if r is not None and r.status_code == 200 else {"error": getattr(r, "text", None)}
    await admin.c.aclose()
    await probe.c.aclose()

    db = await collect_db(stack)
    stack.dead_at_end = [n for n in stack.dead() if n != "redis"]
    stack.teardown()  # flush logs before scanning; daemons drop their sockets first
    for c in controllers.values():
        for w in list(c._clients):
            w.close()
        await c.stop()
    for p in [*printers.values(), receipt]:
        await p.stop()
    logs = scan_logs(run_dir / "logs")
    return build_report(args, stack, m, db, logs, printers, receipt, revenue_api, t_start, t_end, seed_info)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="~200 vehicles, short dwell")
    ap.add_argument("--vehicles", type=int, default=None)
    ap.add_argument("--in-gates", type=int, default=3)
    ap.add_argument("--dwell-min", type=float, default=None)
    ap.add_argument("--dwell-max", type=float, default=None)
    ap.add_argument("--printer-outage-s", type=float, default=30)
    ap.add_argument("--no-faults", action="store_true", help="skip failure injection")
    ap.add_argument("--respawn", action="store_true",
                    help="restart crashed processes like systemd Restart=always (off: a crash shows up)")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--keep-tmp", action="store_true")
    args = ap.parse_args()
    args.vehicles = args.vehicles or (200 if args.quick else 2000)
    args.dwell_min = args.dwell_min if args.dwell_min is not None else (5 if args.quick else 10)
    args.dwell_max = args.dwell_max if args.dwell_max is not None else (40 if args.quick else 180)
    random.seed(args.seed)

    stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M%S") + ("-quick" if args.quick else "-full")
    run_dir = OUT_DIR / stamp
    (run_dir / "logs").mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="busy-day-"))
    stack = Stack(tmp, run_dir / "logs", args.in_gates)
    # Settings are cached on first import: the harness's own app imports
    # (seeding) must see the throwaway DB/Redis, never a developer .env.
    os.environ.update(stack.env)
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))

    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    code = 1
    try:
        stack.start_infra()
        report = asyncio.run(main_async(args, stack, run_dir))
        (run_dir / "report.json").write_text(json.dumps(report, indent=2, default=str))
        md = render_md(report)
        (run_dir / "report.md").write_text(md)
        print(md)
        print(f"\nReport: {run_dir / 'report.md'}")
        code = 0 if all(report["checks"].values()) else 2
    except KeyboardInterrupt:
        print("interrupted — cleaning up", flush=True)
    finally:
        stack.teardown()
        if not args.keep_tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())

"""gate_in lane state machine: wedges, stale commands, print result, re-arming."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

import daemons.gate_in as gate_in
from daemons.gate_in import (
    STATE_IDLE,
    STATE_OPENING,
    STATE_PROCESSING,
    STATE_WAITING_INPUT,
    GateInDaemon,
)


def _daemon(**config) -> GateInDaemon:
    cfg = {
        "controller_host": "192.168.1.100",
        "controller_port": 5000,
        "hardware_config": {"ticket_printer": {"enabled": True}},
        **config,
    }
    daemon = GateInDaemon(gate_id="GIN01", config=cfg)
    daemon.publish_event = AsyncMock()
    daemon._send_controller_command = AsyncMock(return_value=True)
    return daemon


def _events(daemon: GateInDaemon) -> list[str]:
    return [c.args[0].event_type for c in daemon.publish_event.call_args_list]


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(gate_in.asyncio, "sleep", AsyncMock())


# A ------------------------------------------------------------------------


async def test_persist_failure_does_not_abort_transition():
    daemon = _daemon()
    daemon._redis = MagicMock(hset=AsyncMock(side_effect=ConnectionError("redis down")))
    await daemon._transition(STATE_PROCESSING)
    assert daemon.state == STATE_PROCESSING


async def test_processing_timeout_armed_even_if_publish_fails():
    daemon = _daemon()
    daemon.publish_event = AsyncMock(side_effect=ConnectionError("redis down"))
    with pytest.raises(ConnectionError):
        await daemon._on_ticket_button_pressed()
    assert daemon._processing_task is not None
    daemon._processing_task.cancel()


# B ------------------------------------------------------------------------


async def test_print_ticket_reports_enqueue_failure(monkeypatch):
    import shared.redis

    monkeypatch.setattr(shared.redis, "get_arq_redis", AsyncMock(side_effect=OSError("down")))
    daemon = _daemon()
    assert await daemon._cmd_print_ticket("B1", "Gate") is False


async def test_recycled_barcode_gets_its_own_print_job(monkeypatch):
    """Load test found it: a paid barcode reissued within ARQ's keep_result
    window reused job id print_ticket:<barcode>, ARQ skipped it, no ticket."""
    import shared.redis

    seen: set[str] = set()

    async def enqueue_job(name, **kw):
        job_id = kw["_job_id"]
        if job_id in seen:
            return None  # ARQ: job id still known -> silently not queued
        seen.add(job_id)
        return object()

    arq = AsyncMock()
    arq.enqueue_job = enqueue_job
    monkeypatch.setattr(shared.redis, "get_arq_redis", AsyncMock(return_value=arq))
    daemon = _daemon()
    assert await daemon._cmd_print_ticket("38075", "Gate") is True
    assert await daemon._cmd_print_ticket("38075", "Gate") is True  # next car, same barcode
    assert len(seen) == 2


async def test_print_ticket_skipped_job_is_a_failure(monkeypatch):
    import shared.redis

    arq = AsyncMock()
    arq.enqueue_job = AsyncMock(return_value=None)
    monkeypatch.setattr(shared.redis, "get_arq_redis", AsyncMock(return_value=arq))
    assert await _daemon()._cmd_print_ticket("B1", "Gate") is False


async def test_pr3_write_failure_runs_print_failed_fallback(no_sleep):
    daemon = _daemon(printer={"mode": "CONTROLLER_PASSTHROUGH"})
    daemon._send_controller_command = AsyncMock(return_value=False)
    daemon._cmd_open_gate = AsyncMock(return_value=True)

    await daemon._cmd_print_ticket_then_open("B1", "Gate")

    assert "print_failed_alert" in _events(daemon)
    sent = b"".join(c.args[0] for c in daemon._send_controller_command.call_args_list)
    assert b"CATAT NOMOR:" in sent
    daemon._cmd_open_gate.assert_awaited_once()  # gate still opens


async def test_unreachable_network_printer_is_a_print_failure(monkeypatch, no_sleep):
    import socket

    monkeypatch.setattr(socket, "create_connection", MagicMock(side_effect=OSError("refused")))
    daemon = _daemon(printer={"mode": "AUTO", "ip_address": "10.0.0.9"})
    daemon._cmd_open_gate = AsyncMock(return_value=True)

    await daemon._cmd_print_ticket_then_open("B1", "Gate")

    assert "print_failed_alert" in _events(daemon)
    sent = [c.args[0] for c in daemon._send_controller_command.call_args_list]
    assert not any(b"PR3" in s for s in sent), "must not fall through to PR3"


# C ------------------------------------------------------------------------


async def test_car_waiting_behind_loop_latch_starts_its_cycle():
    daemon = _daemon(lane_reset_mode="time")
    daemon._loop_occupied = True
    daemon._last_in3_at = time.monotonic()
    await daemon._dispatch_rss_message(b"\xa6IN1ON\xa9")
    assert daemon.state == STATE_IDLE  # latched: IN1 only remembered

    daemon._loop_timer_done = True
    await daemon._maybe_clear_loop()

    assert daemon.state == STATE_WAITING_INPUT
    assert daemon._ticket_armed is True


# D ------------------------------------------------------------------------


def _ts(age_s: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=age_s)).isoformat()


async def test_stale_open_command_is_acked_and_dropped():
    daemon = _daemon()
    daemon._cmd_open_gate = AsyncMock()
    ok = await daemon.handle_command({"command_type": "open_gate", "timestamp": _ts(60)})
    assert ok is True
    daemon._cmd_open_gate.assert_not_awaited()


async def test_fresh_open_command_runs():
    daemon = _daemon()
    daemon._cmd_open_gate = AsyncMock()
    ok = await daemon.handle_command({"command_type": "open_gate", "timestamp": _ts(1)})
    assert ok is True
    daemon._cmd_open_gate.assert_awaited_once()


async def test_failing_print_then_open_is_still_acked():
    daemon = _daemon()
    daemon._cmd_print_ticket_then_open = AsyncMock(side_effect=RuntimeError("boom"))
    ok = await daemon.handle_command(
        {"command_type": "print_ticket_then_open", "timestamp": _ts(1)}
    )
    assert ok is True


# E ------------------------------------------------------------------------


async def test_accept_then_close_controller_is_backed_off(monkeypatch):
    daemon = _daemon()
    daemon._running = True
    daemon._setup_rss = AsyncMock()
    state = {"up": False}
    link = MagicMock()
    link.is_connected.side_effect = lambda: state["up"]

    async def recv_async(timeout):
        state["up"] = False  # controller closes right after accepting
        return b""

    link.recv_async = recv_async

    async def connect():
        state["up"] = True
        daemon.controller = link

    daemon._connect_controller = connect
    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)
        if len(sleeps) >= 3:
            daemon._running = False

    monkeypatch.setattr(gate_in.asyncio, "sleep", fake_sleep)
    await daemon._rss_listener()
    assert sleeps == [1.0, 2.0, 4.0]


# F ------------------------------------------------------------------------


async def test_processing_timeout_rearms_car_still_on_sensor(no_sleep):
    daemon = _daemon()
    daemon.state = STATE_PROCESSING
    daemon._in1_on = True
    await daemon._processing_timeout()
    assert daemon.state == STATE_WAITING_INPUT
    assert daemon._ticket_armed is True
    assert "processing_timeout" in _events(daemon)


# G ------------------------------------------------------------------------


async def test_in1_rearms_while_waiting_input():
    daemon = _daemon()
    daemon.state = STATE_WAITING_INPUT
    daemon._ticket_armed = False
    await daemon._dispatch_rss_message(b"\xa6IN1ON\xa9")
    assert daemon._ticket_armed is True


async def test_waiting_input_times_out_after_in1_released():
    daemon = _daemon()
    daemon.state = STATE_WAITING_INPUT
    daemon._in1_off_at = time.monotonic() - 5
    await daemon._check_waiting_input_timeout()
    assert daemon.state == STATE_WAITING_INPUT  # too early

    daemon._in1_off_at = time.monotonic() - gate_in.WAITING_INPUT_IDLE_S - 1
    await daemon._check_waiting_input_timeout()
    assert daemon.state == STATE_IDLE


# H ------------------------------------------------------------------------


async def test_reopen_cancels_previous_timers():
    daemon = _daemon()
    daemon._processing_task = asyncio.create_task(asyncio.sleep(3600))
    await daemon._on_gate_opened()
    first_pass = daemon._pass_task
    await daemon._on_gate_opened()
    await asyncio.sleep(0)
    assert daemon._processing_task.cancelled()
    assert first_pass.cancelled()
    assert daemon.state == STATE_OPENING
    daemon._pass_task.cancel()


# J ------------------------------------------------------------------------


async def test_first_stat_after_connect_seeds_vehicle_presence():
    daemon = _daemon()
    daemon._seed_in1_from_stat = True
    await daemon._dispatch_rss_message(b"\xa6STAT10000000\xa9")
    assert daemon._in1_on is True
    assert daemon.state == STATE_WAITING_INPUT

    # Only the first STAT seeds; later polls don't restart the cycle.
    daemon.state = STATE_IDLE
    daemon._in1_on = False
    await daemon._dispatch_rss_message(b"\xa6STAT10000000\xa9")
    assert daemon.state == STATE_IDLE


# K ------------------------------------------------------------------------


async def test_connect_dropped_if_config_moved_meanwhile(monkeypatch):
    daemon = _daemon()
    link = MagicMock()

    def connect(timeout):
        daemon.config["controller_host"] = "192.168.1.200"  # admin edit mid-dial

    link.connect = connect
    monkeypatch.setattr(gate_in, "CompassTransport", lambda host, port: link)
    await daemon._connect_controller()
    assert daemon.controller is None
    link.abort.assert_called_once()


# M ------------------------------------------------------------------------


async def test_rss_buffer_is_capped():
    daemon = _daemon()
    daemon._running = True
    chunks = [b"\xa6" + b"x" * 5000, b"IN4ON\xa9"]
    link = MagicMock()
    link.is_connected.return_value = True

    async def recv_async(timeout):
        if not chunks:
            daemon._running = False
            return b""
        return chunks.pop(0)

    link.recv_async = recv_async
    daemon.controller = link
    daemon._setup_rss = AsyncMock()
    daemon._dispatch_rss_message = AsyncMock()
    await daemon._rss_listener()
    daemon._dispatch_rss_message.assert_not_awaited()

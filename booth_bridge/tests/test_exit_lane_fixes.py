"""Exit-lane bridge fixes: relay open/close, gate cache, outbox drain, print
failure, WS origins (no hardware: serial.Serial is faked)."""

from __future__ import annotations

import asyncio
import io
import json
import os
import time
import urllib.error

import pytest
import websockets

from booth_bridge import gate_opener as go
from booth_bridge.main import (
    drain_outbox_once,
    load_gate_cache,
    run_print_job,
    save_gate_cache,
)
from booth_bridge.outbox import ResultOutbox
from booth_bridge.websocket_server import WebSocketServer, allowed_origins

OPEN, CLOSE = b"\xa0\x01\x01\xa2", b"\xa0\x01\x00\xa1"


class FakeSerial:
    """Records writes; ``fail_close_times`` makes the next N close writes raise."""

    writes: list[bytes] = []
    fail_close_times = 0

    def __init__(self, *a, **kw) -> None:
        pass

    def write(self, data: bytes) -> int:
        if data == CLOSE and FakeSerial.fail_close_times:
            FakeSerial.fail_close_times -= 1
            raise OSError("write failed")
        FakeSerial.writes.append(data)
        return len(data)

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a) -> None:
        pass


@pytest.fixture
def fake_serial(monkeypatch):
    FakeSerial.writes = []
    FakeSerial.fail_close_times = 0
    monkeypatch.setattr(go.serial, "Serial", FakeSerial)
    return FakeSerial


def _opener(tmp_path, delay: float = 0.3) -> go.GateOpener:
    dev = tmp_path / "ttyRELAY"
    dev.write_text("")
    return go.GateOpener({
        "code": "GOUT-01",
        "controller_device": str(dev),
        "hardware_config": {
            "open_command": OPEN.hex(),
            "close_command": CLOSE.hex(),
            "close_delay_seconds": delay,
        },
    })


async def _wait_cycle(opener: go.GateOpener) -> None:
    assert opener._cycle is not None
    await asyncio.wait_for(opener._cycle, timeout=3)


# --- item 5: relay must not stay open; open() reports the open write only ---

async def test_open_returns_before_close_delay(tmp_path, fake_serial):
    opener = _opener(tmp_path, delay=0.5)
    t0 = time.monotonic()
    assert await opener.open() is True
    assert time.monotonic() - t0 < 0.4  # did not wait for the close
    await _wait_cycle(opener)
    assert fake_serial.writes == [OPEN, CLOSE]


async def test_close_write_failure_reopens_and_retries(tmp_path, fake_serial):
    fake_serial.fail_close_times = 1
    opener = _opener(tmp_path, delay=0.05)
    assert await opener.open() is True  # open landed: caller must not re-open
    await _wait_cycle(opener)
    assert fake_serial.writes == [OPEN, CLOSE]


async def test_send_close_at_startup(tmp_path, fake_serial):
    assert await _opener(tmp_path).send_close() is True
    assert fake_serial.writes == [CLOSE]


def _stateful(tmp_path, delay: float = 0.05) -> go.GateOpener:
    opener = _opener(tmp_path, delay=delay)
    opener.state_path = tmp_path / "relay_state.json"
    return opener


async def test_startup_close_skipped_without_record(tmp_path, fake_serial):
    """No record (first boot): never blind-close, a car may be under the boom."""
    assert await _stateful(tmp_path).close_if_left_open() is False
    assert fake_serial.writes == []


async def test_startup_close_skipped_after_clean_cycle(tmp_path, fake_serial):
    opener = _stateful(tmp_path)
    await opener.open()
    await _wait_cycle(opener)
    assert opener.last_state() == "closed"
    fake_serial.writes.clear()
    assert await _stateful(tmp_path).close_if_left_open() is False  # restart
    assert fake_serial.writes == []


async def test_startup_close_sent_when_left_open(tmp_path, fake_serial):
    """Crash after the open write, before the close: restart closes it."""
    opener = _stateful(tmp_path)
    opener._record_state("open")  # what _open_sync leaves if killed mid-cycle
    assert await _stateful(tmp_path).close_if_left_open() is True
    assert fake_serial.writes == [CLOSE]
    assert opener.last_state() == "closed"


async def test_open_records_open_before_close(tmp_path, fake_serial):
    opener = _stateful(tmp_path, delay=0.3)
    await opener.open()
    assert opener.last_state() == "open"
    await _wait_cycle(opener)
    assert opener.last_state() == "closed"


# --- item 11: second open during a cycle extends it (never dropped) ---

async def test_second_car_extends_cycle(tmp_path, fake_serial):
    """Next car paid while the boom is up: re-open and push the close back."""
    opener = _opener(tmp_path, delay=0.3)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert await opener.open() is True
    await asyncio.sleep(0.2)
    assert await opener.open() is True  # inside the first car's close delay
    await _wait_cycle(opener)
    assert fake_serial.writes == [OPEN, OPEN, CLOSE]
    assert loop.time() - t0 >= 0.45  # close waited a full delay after car 2


async def test_open_after_cycle_runs_new_cycle(tmp_path, fake_serial):
    opener = _opener(tmp_path, delay=0.05)
    assert await opener.open() is True
    await _wait_cycle(opener)
    assert await opener.open() is True
    await _wait_cycle(opener)
    assert fake_serial.writes == [OPEN, CLOSE, OPEN, CLOSE]


# --- item 12: presence check never opens the tty ---

def test_is_present_uses_path_only(tmp_path, monkeypatch):
    opener = _opener(tmp_path)

    def _boom(*a, **kw):
        raise AssertionError("is_present must not open the device")

    monkeypatch.setattr(go.os, "open", _boom)
    assert opener.is_present() is True
    link = tmp_path / "parking-gate"
    os.symlink(tmp_path / "gone", link)  # dangling udev link after unplug
    opener.device = str(link)
    assert opener.is_present() is False


# --- item 2: gate row cache ---

def test_gate_cache_roundtrip_and_wrong_gate(tmp_path):
    path = tmp_path / "gate.json"
    assert load_gate_cache(path, "GOUT-01") is None
    save_gate_cache(path, {"code": "GOUT-01", "hardware_config": {"open_command": "AA"}})
    assert load_gate_cache(path, "GOUT-01")["hardware_config"] == {"open_command": "AA"}
    assert load_gate_cache(path, "GOUT-02") is None  # booth.json gate changed


def test_gate_cache_unwritable_dir_is_not_fatal(tmp_path):
    save_gate_cache(tmp_path / "missing" / "gate.json", {"code": "X"})  # logs, no raise


# --- item 8: outbox drain ---

def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "err", None, io.BytesIO(b"bad"))


async def test_drain_quarantines_4xx_and_keeps_draining(tmp_path):
    ob = ResultOutbox(tmp_path)
    for i in (1, 2, 3):
        ob.put({"transaction_id": i, "status": "SUCCESS"})

    def post(payload):
        if payload["transaction_id"] == 1:
            raise _http_error(422)
        if payload["transaction_id"] == 2:
            raise ValueError("bad entry")  # unexpected: skip only this one
        return 200, "ok"

    await drain_outbox_once(ob, post)
    assert [p["transaction_id"] for p in ob.pending()] == [2]
    assert len(list(tmp_path.glob("*.rejected"))) == 1


async def test_drain_stops_on_network_error(tmp_path):
    ob = ResultOutbox(tmp_path)
    for i in (1, 2):
        ob.put({"transaction_id": i, "status": "SUCCESS"})
    calls = []

    def post(payload):
        calls.append(payload["transaction_id"])
        raise urllib.error.URLError(ConnectionRefusedError())

    await drain_outbox_once(ob, post)
    assert calls == [1]
    assert len(ob.pending()) == 2


# --- item 6: failed print reaches the POS ---

async def test_print_failure_broadcasts_print_failed():
    class Broken:
        def write_device(self, *a):
            raise OSError("printer unplugged")

    sent: list[dict] = []

    async def broadcast(payload):
        sent.append(payload)

    await run_print_job({"data_b64": "eA==", "device": "/dev/usb/lp0"}, Broken(), broadcast)
    assert sent and sent[0]["event"] == "print_failed"


# --- item 1 + 13: request_id echo and origin allowlist over a real socket ---

def test_allowed_origins_shapes():
    booth = allowed_origins("https://192.168.1.10")
    assert "https://192.168.1.10" in booth and "http://192.168.1.10" in booth
    combo = allowed_origins("http://localhost:8000")
    assert "http://localhost" in combo and "https://localhost" in combo
    assert "http://evil.example" not in booth


@pytest.mark.parametrize(
    ("origin", "ok"),
    [
        ("https://192.168.1.10", True),  # booth PC kiosk -> server
        ("http://localhost", True),  # combo kiosk
        ("http://evil.example", False),
    ],
)
async def test_ws_origin_check_and_request_id(unused_tcp_port, origin, ok):
    server = WebSocketServer(
        serial_manager=None,
        port=unused_tcp_port,
        origins=allowed_origins("https://192.168.1.10"),
    )
    await server.start()
    try:
        url = f"ws://localhost:{unused_tcp_port}/"
        if not ok:
            with pytest.raises(websockets.exceptions.InvalidStatus):
                async with websockets.connect(url, origin=origin):
                    pass
            return
        async with websockets.connect(url, origin=origin) as ws:
            await ws.send(json.dumps({"action": "open_gate", "request_id": "r1"}))
            reply = json.loads(await asyncio.wait_for(ws.recv(), 3))
        assert reply["request_id"] == "r1"
        assert reply["status"] is False  # no opener configured
        assert reply["error"]
    finally:
        await server.stop()


async def test_startup_close_waits_out_close_delay(tmp_path, fake_serial):
    """Crashed right after opening: the car still gets the normal close delay."""
    _stateful(tmp_path)._record_state("open")
    restarted = _stateful(tmp_path, delay=0.3)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert await restarted.close_if_left_open() is True
    assert loop.time() - t0 >= 0.25
    assert fake_serial.writes == [CLOSE]

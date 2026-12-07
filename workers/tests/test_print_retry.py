"""Print retry policy and network printer timeout."""

import pytest
from arq import Retry

from workers.critical import print_worker


async def test_entry_ticket_never_retries():
    # A retried ticket would come out for the next car: alert on first failure.
    result = await print_worker._retry_or_alert({"job_try": 1}, "GIN-01", "ticket", "boom")
    assert result["status"] == "failed"


async def test_receipt_retries_once_then_alerts():
    with pytest.raises(Retry):
        await print_worker._retry_or_alert({"job_try": 1}, "GOUT-01", "receipt", "boom")
    result = await print_worker._retry_or_alert({"job_try": 2}, "GOUT-01", "receipt", "boom")
    assert result["status"] == "failed"


def test_network_printer_uses_short_timeout(monkeypatch):
    seen = {}

    class _FakeNetwork:
        def __init__(self, host, port=9100, timeout=60):
            seen["timeout"] = timeout

        def _raw(self, data):
            pass

        def close(self):
            pass

    monkeypatch.setattr("escpos.printer.Network", _FakeNetwork)
    print_worker._print_via_network(b"x", {"printer_ip_address": "10.0.0.9"})
    assert seen["timeout"] == print_worker.NETWORK_PRINTER_TIMEOUT_S

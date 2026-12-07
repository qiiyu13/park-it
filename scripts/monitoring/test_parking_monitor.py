"""Check the error classifier of the site monitor."""

from scripts.monitoring.parking_monitor import SYSTEMD_FAIL, classify


def test_classify():
    assert classify("parking-api", '{"event": "db_down", "level": "error"}') == "parking-api:db_down"
    assert classify("x", '{"event": "ok", "level": "info"}') is None
    assert classify("x", "Traceback (most recent call last):") == "x:traceback"
    assert classify("x", "[2026] [1] [INFO] Error while closing socket") is None
    assert classify("x", "[2026] [1] [ERROR] Worker timeout") == "x:traceback"
    assert SYSTEMD_FAIL.search("Main process exited, code=killed, status=9/KILL")
    assert not SYSTEMD_FAIL.search("Main process exited, code=exited, status=0/SUCCESS")
    assert SYSTEMD_FAIL.search("parking-api.service: Failed with result 'exit-code'.")


def test_health_ok_parses_status(monkeypatch):
    import io

    from scripts.monitoring import parking_monitor

    class _Resp(io.BytesIO):
        status = 200

    for body, expected in [
        (b'{"status": "ok"}', True),
        (b'{"status": "degraded", "checks": {}}', False),
        (b"<html>bad gateway</html>", False),
    ]:
        monkeypatch.setattr(parking_monitor.urllib.request, "urlopen", lambda *a, b=body, **k: _Resp(b))
        assert parking_monitor.health_ok("http://x/api/health?detailed=true") is expected

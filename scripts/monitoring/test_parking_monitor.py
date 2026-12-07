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

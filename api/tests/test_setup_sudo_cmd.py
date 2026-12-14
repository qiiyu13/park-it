"""The udev "Pasang" button must call the script the way sudoers allows it.

installer sudoers: ``parking ALL=(root) NOPASSWD: <root>/scripts/detect-serial-devices.sh``.
Wrapping it as ``sudo -n bash <script>`` makes sudo see ``bash`` and refuse,
which surfaced on site as "udev gagal terpasang".
"""

import json

from api.app.routes import setup as setup_routes
from api.app.schemas.setup import WriteUdevRequest


async def test_write_udev_runs_script_directly_under_sudo(monkeypatch):
    seen: list[list[str]] = []

    async def fake_run(*cmd, timeout):
        seen.append(list(cmd))
        return True, json.dumps({"ok": True}), ""

    monkeypatch.setattr(setup_routes, "run_script_json", fake_run)
    monkeypatch.setattr(setup_routes, "_sudo_prefix", lambda: ["sudo", "-n"])

    await setup_routes.write_udev(WriteUdevRequest(role="gate", port="/dev/ttyUSB0"), auth=None)

    cmd = seen[0]
    assert cmd[:2] == ["sudo", "-n"]
    assert cmd[2].endswith("/scripts/detect-serial-devices.sh")
    assert "bash" not in cmd

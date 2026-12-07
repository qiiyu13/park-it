"""Local serial relay gate opener.

Writes open hex to the serial relay, sleeps, optionally writes close hex.
Mirrors legacy parking-system/gate_out.py behavior. Used by booth_bridge
for autonomous exit flows (UHF auto-success, eMoney auto-success).
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import serial

from shared.logging import get_logger

logger = get_logger("booth_gate_opener")

# One single-thread executor per relay device: serial writes to the same relay
# never interleave (two lanes can share one relay, and the refresher rebuilds
# openers), and a gate cycle never waits behind HTTP polls in the default pool.
_EXECUTORS: dict[str, ThreadPoolExecutor] = {}


def _executor_for(device: str) -> ThreadPoolExecutor:
    if device not in _EXECUTORS:
        _EXECUTORS[device] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gate_opener")
    return _EXECUTORS[device]


class GateOpener:
    """Holds gate relay config; opens + auto-closes the boom barrier."""

    def __init__(self, gate_config: dict[str, Any], state_path: Path | None = None) -> None:
        hw = gate_config.get("hardware_config") or {}
        # Last relay command written ("open"/"closed"), so a restart only
        # sends close when the boom may really be latched up (not on a car).
        self.state_path = state_path
        self.gate_id: str = gate_config.get("code", "")
        self.gate_db_id: int = gate_config.get("id", 0)
        self.device: str = gate_config.get("controller_device") or hw.get("device", "/dev/ttyUSB0")
        self.baudrate: int = int(gate_config.get("controller_baudrate") or hw.get("baudrate", 9600))
        self.open_command_hex: str = hw.get("open_command") or gate_config.get("open_command", "")
        self.close_command_hex: str = hw.get("close_command") or gate_config.get("close_command", "")
        self.close_delay_s: float = float(hw.get("close_delay_seconds", 3))
        # Open cycle in progress (open → delay → close) and its "open bytes
        # written" result; a second open() during the cycle reuses it.
        self._cycle: asyncio.Future | None = None
        self._opened: asyncio.Future | None = None
        # Cycle state shared with the executor thread (GIL-atomic attribute writes).
        self._close_at = 0.0
        self._reopen = False
        self._closing = False

        # Resolve commands at construction time so the tech sees in logs
        # exactly how each gate's open/close string was interpreted. A typo
        # like "*TRIG 1#" (space) decodes as 8 ASCII bytes including the
        # space — the log preview makes that visible before a real tap
        # silently misfires in the field.
        self._open_bytes, open_mode, open_warn = self._decode_command(self.open_command_hex)
        self._close_bytes, close_mode, close_warn = self._decode_command(self.close_command_hex)
        if self.open_command_hex:
            logger.info(
                "gate_open_command_decoded",
                gate_id=self.gate_id,
                mode=open_mode,
                source=self.open_command_hex,
                bytes_hex=self._open_bytes.hex(),
                length=len(self._open_bytes),
            )
            if open_warn:
                logger.warning("gate_open_command_suspicious", gate_id=self.gate_id, warning=open_warn)
        if self.close_command_hex:
            logger.info(
                "gate_close_command_decoded",
                gate_id=self.gate_id,
                mode=close_mode,
                source=self.close_command_hex,
                bytes_hex=self._close_bytes.hex(),
                length=len(self._close_bytes),
            )
            if close_warn:
                logger.warning("gate_close_command_suspicious", gate_id=self.gate_id, warning=close_warn)

    @staticmethod
    def _decode_command(value: str) -> tuple[bytes, str, str | None]:
        """Decode an open/close command into wire bytes.

        Returns ``(bytes, mode, warning)`` where ``mode`` is one of
        ``"empty"``, ``"hex"``, ``"ascii"`` and ``warning`` (when not None)
        flags a likely config typo for the boot log. Decoding never raises:
        the bridge boots even with a broken command so the tech can fix it
        from the admin UI without an SSH session — the warning surfaces in
        the journal instead.
        """
        if not value:
            return b"", "empty", None

        stripped = value.replace(" ", "").replace("\\x", "")
        hex_chars = sum(c in "0123456789abcdefABCDEF" for c in stripped)
        non_hex_chars = len(stripped) - hex_chars

        # Pure hex with even length → decode as hex.
        if non_hex_chars == 0 and len(stripped) > 0 and len(stripped) % 2 == 0:
            try:
                return bytes.fromhex(stripped), "hex", None
            except ValueError:
                # Should not happen given the char filter above, but fall
                # through to ASCII rather than crashing.
                pass

        # Odd-length all-hex is almost certainly a typo (missing digit). Fall
        # back to ASCII but surface the suspicion.
        warning: str | None = None
        if non_hex_chars == 0 and len(stripped) > 0 and len(stripped) % 2 == 1:
            warning = (
                f"value looks like hex but length is odd ({len(stripped)}) — "
                "is a digit missing?"
            )

        # Mixed hex chars + non-hex (e.g. "*TRIG1FF#"): could be a paste
        # accident. Common ASCII relay commands like "*TRIG1#" intentionally
        # mix letters and digits, so don't warn if the value matches a known
        # ASCII relay pattern.
        if hex_chars > 0 and non_hex_chars > 0 and warning is None:
            ascii_relay_like = value[0:1] in ("*", "O", "C") and value.isascii()
            if not ascii_relay_like:
                warning = (
                    "mixed hex/non-hex chars detected — verify this is the "
                    "intended ASCII relay command, not a corrupted hex string."
                )

        return value.encode(), "ascii", warning

    def _decode_hex(self, value: str) -> bytes:
        # Retained for compatibility with any callers that decode ad-hoc; the
        # init path uses _decode_command directly and caches the result.
        decoded, _, _ = self._decode_command(value)
        return decoded

    def is_present(self) -> bool:
        """True if the configured serial device exists.

        Resolves the udev symlink (``/dev/parking-gate``) so a dangling link
        left after an unplug reads as missing. Deliberately does NOT open the
        tty: this runs every 5s, and each open/close toggles DTR/RTS, which
        some relay boards treat as a trigger.
        """
        if not self.device:
            return False
        try:
            return os.path.exists(os.path.realpath(self.device))
        except OSError:
            return False

    async def open(self) -> bool:
        """Open boom barrier, schedule auto-close.

        Returns True as soon as the open bytes are written; the close runs on
        in the background. A call while a cycle is running returns that
        cycle's result instead of queueing a second open/close.
        """
        if self._cycle is not None and not self._cycle.done() and self._opened is not None:
            if not self._closing:
                # Next car while the boom is still up: push the close back and
                # re-send open (the cycle thread writes it), never drop it.
                self._close_at = time.monotonic() + self.close_delay_s
                self._reopen = True
                logger.info("gate_open_extended", gate_id=self.gate_id)
                return await asyncio.shield(self._opened)
            # Close already being written: let it finish, then run a new cycle.
            await asyncio.shield(self._cycle)
        loop = asyncio.get_running_loop()
        opened: asyncio.Future = loop.create_future()

        def _report(ok: bool) -> None:
            loop.call_soon_threadsafe(lambda: opened.done() or opened.set_result(ok))

        cycle = loop.run_in_executor(_executor_for(self.device), self._open_sync, _report)
        # Safety net: a cycle that dies before reporting counts as a failed open.
        cycle.add_done_callback(lambda _f: opened.done() or opened.set_result(False))
        self._cycle, self._opened = cycle, opened
        return await asyncio.shield(opened)

    def _record_state(self, state: str) -> None:
        if self.state_path is None:
            return
        try:
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"state": state, "at": datetime.now(UTC).isoformat()}))
            tmp.replace(self.state_path)
        except OSError as e:
            logger.warning("relay_state_write_failed", path=str(self.state_path), error=str(e))

    def last_state(self) -> str | None:
        """Last recorded relay state, or None when there is no readable record."""
        if self.state_path is None:
            return None
        try:
            return json.loads(self.state_path.read_text()).get("state")
        except (OSError, ValueError, AttributeError):
            return None

    async def close_if_left_open(self) -> bool:
        """Startup: send close only if the last write we recorded was an open.

        A crash between open and close leaves the relay latched up; but a
        blind close on every restart would drop the boom on a car passing
        under it. No record (first run / unreadable) -> do nothing.
        """
        state = self.last_state()
        if state != "open":
            logger.info("startup_close_skipped", gate_id=self.gate_id, last_state=state)
            return False
        # Crashed mid-cycle: the car may still be passing. Give it the rest of
        # the normal close delay before dropping the boom.
        wait = self.close_delay_s - self._seconds_since_record()
        if wait > 0:
            logger.warning("relay_left_open_waiting", gate_id=self.gate_id, wait_s=round(wait, 1))
            await asyncio.sleep(wait)
        logger.warning("relay_left_open_closing", gate_id=self.gate_id)
        return await self.send_close()

    def _seconds_since_record(self) -> float:
        try:
            at = json.loads(self.state_path.read_text())["at"]  # type: ignore[union-attr]
            return max(0.0, (datetime.now(UTC) - datetime.fromisoformat(at)).total_seconds())
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return 0.0

    async def send_close(self) -> bool:
        """Write the close command once."""
        if not self._close_bytes:
            return False
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_executor_for(self.device), self._close_sync)

    def _close_sync(self) -> bool:
        try:
            with serial.Serial(self.device, self.baudrate, timeout=1) as ser:
                ser.write(self._close_bytes)
            self._record_state("closed")
            logger.info("gate_close_sent", gate_id=self.gate_id, device=self.device)
            return True
        except Exception as e:
            logger.error("gate_close_send_failed", gate_id=self.gate_id, error=str(e))
            return False

    def _open_sync(self, report: Callable[[bool], None]) -> None:
        if not self._open_bytes:
            logger.error("gate_open_no_command", gate_id=self.gate_id)
            report(False)
            return
        try:
            ser = serial.Serial(self.device, self.baudrate, timeout=1)
        except Exception as e:
            logger.error("gate_serial_open_failed", gate_id=self.gate_id, error=str(e))
            report(False)
            return

        close_failed = False
        self._closing = False
        self._reopen = False
        self._close_at = time.monotonic() + self.close_delay_s
        try:
            try:
                ser.write(self._open_bytes)
            except Exception as e:
                logger.error("gate_write_failed", gate_id=self.gate_id, error=str(e))
                report(False)
                return
            self._record_state("open")
            logger.info("gate_opened", gate_id=self.gate_id, device=self.device)
            report(True)

            if self._close_bytes and self.close_delay_s > 0:
                # open() may extend _close_at / set _reopen while we wait.
                while True:
                    if self._reopen:
                        self._reopen = False
                        try:
                            ser.write(self._open_bytes)
                            logger.info("gate_reopened", gate_id=self.gate_id)
                        except Exception as e:
                            logger.error("gate_reopen_write_failed", gate_id=self.gate_id, error=str(e))
                    remaining = self._close_at - time.monotonic()
                    if remaining <= 0:
                        break
                    time.sleep(min(remaining, 0.1))
                self._closing = True
                try:
                    ser.write(self._close_bytes)
                    self._record_state("closed")
                    logger.info("gate_closed", gate_id=self.gate_id, after_s=self.close_delay_s)
                except Exception as e:
                    logger.error("gate_close_write_failed_retrying", gate_id=self.gate_id, error=str(e))
                    close_failed = True
        finally:
            try:
                ser.close()
            except Exception:
                pass
        # Reopen the port and retry once: a relay left latched keeps the
        # barrier up for every car behind.
        if close_failed and not self._close_sync():
            logger.error("gate_close_failed_relay_may_stay_open", gate_id=self.gate_id)

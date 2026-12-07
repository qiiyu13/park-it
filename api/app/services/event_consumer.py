"""Redis event consumer for server-side event processing.

Subscribes to parking.events.* and handles business logic for incoming gate events.
ticket_button_pressed is read from the daemons' parking.eventlog.{gate} streams
via a consumer group instead, so a press during a restart of this service is
processed when it comes back (Pub/Sub would drop it).
"""

import asyncio
import contextlib
import json
import time
from datetime import UTC, datetime

from shared.logging import get_logger
from shared.redis import redis_client

logger = get_logger("event_consumer")

EVENTLOG_PATTERN = "parking.eventlog.*"
EVENTLOG_GROUP = "event-consumer"
# Stable name: after a crash our own un-ACKed entries are re-read from the PEL.
EVENTLOG_CONSUMER = "event-consumer-1"
# The daemon gives up on PROCESSING after gate_open_timeout_s * 3 (30s by
# default). A press older than this is for a car that has been re-armed or
# left; creating a transaction + opening now would let the wrong car in.
TICKET_EVENT_MAX_AGE_S = 20.0

# Daemon/worker failure events -> OperatorAlert rows (alert_type <= 30 chars).
ALERT_EVENTS: dict[str, tuple[str, str]] = {
    "print_failed_alert": (
        "PRINT_FAILED",
        "Tiket gagal dicetak. Catat nomor tiket dan bantu pengendara.",
    ),
    "gate_open_failed": (
        "HARDWARE_FAILURE",
        "Palang gagal dibuka: controller tidak merespon. Buka manual.",
    ),
    "processing_timeout": (
        "TIMEOUT",
        "Tiket tidak diproses tepat waktu, lane di-reset. Cek pengendara.",
    ),
}


def _event_age_s(payload: dict) -> float | None:
    """Seconds since the daemon emitted the event (None if unknown)."""
    try:
        emitted = datetime.fromisoformat(payload["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None
    if emitted.tzinfo is None:
        emitted = emitted.replace(tzinfo=UTC)
    return (datetime.now(UTC) - emitted).total_seconds()


class EventConsumer:
    """Subscribe to Redis pub/sub and process events server-side."""

    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task | None = None
        self._beat_task: asyncio.Task | None = None
        self._stream_task: asyncio.Task | None = None
        # Last time psubscribe succeeded — the heartbeat only beats while
        # the subscribe loop is genuinely healthy, so parking-doctor's
        # "Event consumer alive" check catches a silently dead loop, not
        # just a live process.
        self._last_sub_ok: float = 0.0
        # Same for the event-log stream loop: it alone handles cash presses.
        self._last_stream_ok: float = 0.0
        # Event-log streams with a group; _rescan asks the stream loop to
        # SCAN now (a new gate's first press must not wait up to 30s).
        self._streams: dict[str, str] = {}
        self._rescan = False

    async def start(self) -> None:
        """Start the Redis pub/sub listener."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._listen())
        self._beat_task = asyncio.create_task(self._heartbeat())
        self._stream_task = asyncio.create_task(self._consume_eventlog())
        logger.info("event_consumer_started")

    async def stop(self) -> None:
        """Stop the Redis pub/sub listener."""
        self._running = False
        for task in (self._task, self._beat_task, self._stream_task):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        logger.info("event_consumer_stopped")

    async def _heartbeat(self) -> None:
        """Write heartbeat:event-consumer (TTL 90s) every 30s — but only
        while the subscribe loop has succeeded within the last 2 minutes."""
        import time as _time

        # Yield once so the subscribe loop gets a chance to set _last_sub_ok
        # before the first beat — otherwise a restart + immediate doctor run
        # reads a missing key and reports the consumer as dead for 30s.
        await asyncio.sleep(2)

        while self._running:
            try:
                now = _time.monotonic()
                if now - self._last_sub_ok < 120 and now - self._last_stream_ok < 120:
                    # ponytail: wait_for — a half-open pooled connection made
                    # set() hang forever, silently freezing the beat.
                    await asyncio.wait_for(
                        redis_client.set("heartbeat:event-consumer", "1", ex=90),
                        timeout=5,
                    )
                else:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(
                            redis_client.delete("heartbeat:event-consumer"),
                            timeout=5,
                        )
            except Exception as e:
                logger.warning("event_consumer_heartbeat_error", error=str(e))
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(redis_client.disconnect(), timeout=5)
            await asyncio.sleep(30)

    async def _listen(self) -> None:
        """Listen for Redis pub/sub messages, reconnecting on failure.

        A single Redis blip used to kill this task permanently while the
        process stayed "healthy" — every gate event (ticket button, RFID,
        vehicle detection) then silently stopped being processed until a
        manual restart. The reconnect loop makes the consumer self-heal.
        """
        delay = 1.0
        while self._running:
            pubsub = None
            try:
                await redis_client.connect()
                pubsub = redis_client.client.pubsub()
                await pubsub.psubscribe("parking.events.*")
                delay = 1.0  # healthy — reset backoff
                import time as _time

                self._last_sub_ok = _time.monotonic()

                while self._running:
                    # Poll with a timeout so an idle-but-healthy consumer can
                    # refresh its liveness stamp; `async for listen()` never
                    # yields when nothing is published, which made the beat
                    # expire 2 minutes after every start.
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=30.0
                    )
                    self._last_sub_ok = _time.monotonic()
                    if message is None:
                        continue
                    if message["type"] == "pmessage":
                        channel = message["channel"]
                        data = message["data"]
                        await self._handle_message(channel, data)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if not self._running:
                    break
                logger.error(
                    "event_consumer_listen_error_reconnecting",
                    error=str(e),
                    next_retry_s=delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
            finally:
                if pubsub is not None:
                    with contextlib.suppress(Exception):
                        await pubsub.punsubscribe("parking.events.*")
                        await pubsub.close()

    async def _consume_eventlog(self) -> None:
        """Read ticket_button_pressed from the per-gate event-log streams.

        Streams are found by SCAN (re-run every 30s for new gates). Groups are
        created at id 0: the replayed history is harmless because stale
        presses are dropped by age, and it closes the gap between a new
        gate's first event and its group being created.
        """
        streams = self._streams
        last_scan = 0.0
        delay = 1.0
        while self._running:
            try:
                await redis_client.connect()
                r = redis_client.client
                if self._rescan or time.monotonic() - last_scan > 30.0:
                    self._rescan = False
                    async for key in r.scan_iter(match=EVENTLOG_PATTERN, count=100):
                        if key in streams:
                            continue
                        try:
                            await r.xgroup_create(key, EVENTLOG_GROUP, id="0")
                        except Exception as e:
                            if "BUSYGROUP" not in str(e):
                                raise
                        streams[key] = "0"  # own PEL first, then new entries
                    last_scan = time.monotonic()
                if not streams:
                    self._last_stream_ok = time.monotonic()
                    await asyncio.sleep(5)
                    continue
                resp = await r.xreadgroup(
                    EVENTLOG_GROUP, EVENTLOG_CONSUMER, streams, count=100, block=5000
                )
                self._last_stream_ok = time.monotonic()
                delay = 1.0
                seen = dict(resp or [])
                for stream, cursor in list(streams.items()):
                    entries = seen.get(stream, [])
                    if cursor != ">":
                        # Walk our PEL; once it is empty switch to new entries.
                        streams[stream] = entries[-1][0] if entries else ">"
                    for msg_id, fields in entries:
                        await self._handle_eventlog_entry(stream, msg_id, fields)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if not self._running:
                    break
                if "NOGROUP" in str(e):
                    streams.clear()  # stream/group deleted: rescan recreates it
                    last_scan = 0.0
                # Entries of a half-handled batch sit un-ACKed in our PEL and
                # ">" never returns them: re-walk it (dedupe + age gate).
                for key in streams:
                    streams[key] = "0"
                logger.error("eventlog_consume_error", error=str(e), next_retry_s=delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def _handle_eventlog_entry(self, stream: str, msg_id: str, fields: dict) -> None:
        r = redis_client.client
        fields = fields or {}  # PEL entry already trimmed by MAXLEN
        try:
            payload = json.loads(fields.get("event", ""))
        except (TypeError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict) and payload.get("event_type") == "ticket_button_pressed":
            payload["_event_id"] = msg_id
            # Dedupe across PEL redelivery and the Pub/Sub copy: at most one
            # transaction per press. Old daemons send no _press_id.
            key = (
                f"evt:press:{payload['_press_id']}"
                if payload.get("_press_id")
                else f"evt:ticket:{stream}:{msg_id}"
            )
            if await r.set(key, "1", nx=True, ex=3600):
                await self._handle_ticket_button_pressed(payload)
            else:
                logger.info("ticket_event_duplicate_skipped", stream=stream, msg_id=msg_id)
        await r.xack(stream, EVENTLOG_GROUP, msg_id)

    async def _handle_message(self, channel: str, data: str) -> None:
        """Handle a Redis pub/sub message."""
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            logger.warning("event_consumer_invalid_json", channel=channel, data=data)
            return

        event_type = payload.get("event_type")
        if event_type is None:
            logger.warning("event_consumer_missing_event_type", channel=channel, payload=payload)
            return

        if event_type == "ticket_button_pressed":
            stream = f"parking.eventlog.{payload.get('gate_id', '')}"
            if stream not in self._streams:
                self._rescan = True  # new gate: group its stream now, not in 30s
            press_id = payload.get("_press_id")
            if press_id:
                # Same id is in the stream entry: whichever path claims it
                # first creates the transaction. Covers an XADD that wrote the
                # entry but raised (Pub/Sub copy then lacks _event_id).
                if await redis_client.client.set(
                    f"evt:press:{press_id}", "1", nx=True, ex=3600
                ):
                    await self._handle_ticket_button_pressed(payload)
            elif "_event_id" not in payload:
                # Old daemon: _event_id = XADD succeeded, so _consume_eventlog
                # owns the press; without it Pub/Sub is the only copy.
                await self._handle_ticket_button_pressed(payload)
        elif event_type == "rfid_card_read":
            await self._handle_rfid_card_read(payload)
        elif event_type == "vehicle_detected":
            await self._handle_vehicle_detected(payload)
        elif event_type == "help_button_pressed":
            await self._handle_help_button_pressed(payload)
        elif event_type in ALERT_EVENTS:
            await self._handle_operator_alert(payload, *ALERT_EVENTS[event_type])

    async def _handle_ticket_button_pressed(self, payload: dict) -> None:
        """Cash entry: create transaction, send print_ticket_then_open to daemon."""
        from sqlalchemy import select

        from api.app.models import Gate
        from api.app.services.gate_command import publish_command
        from api.app.services.transaction import (
            create_entry_transaction,
            generate_ticket_barcode,
        )
        from api.database import AsyncSessionLocal
        from shared.events import PrintTicketThenOpenCommand

        gate_code = payload.get("gate_id", "")
        logger.info("ticket_button_pressed_received", gate_id=gate_code)
        age = _event_age_s(payload)
        if age is not None and age > TICKET_EVENT_MAX_AGE_S:
            logger.warning(
                "ticket_event_stale_dropped",
                gate_id=gate_code,
                age_s=round(age, 1),
                event_id=payload.get("_event_id"),
            )
            return

        async with AsyncSessionLocal() as db:
            try:
                result = await db.execute(select(Gate).where(Gate.code == gate_code))
                gate = result.scalar_one_or_none()
                if gate is None:
                    logger.error("ticket_button_gate_not_found", gate_id=gate_code)
                    return

                barcode = await generate_ticket_barcode(db)
                tx = await create_entry_transaction(
                    db,
                    barcode=barcode,
                    gate_in_id=gate.id,
                    payment_method="CASH",
                )
                await db.commit()

                command = PrintTicketThenOpenCommand(
                    gate_id=gate_code,
                    barcode=tx.barcode,
                    gate_name=gate.name,
                )
                for attempt in (1, 2):
                    try:
                        await publish_command(command)
                        break
                    except Exception as e:
                        if attempt == 2:
                            # Committed ACTIVE transaction with no ticket and
                            # no open: the daemon times out and re-arms, the
                            # driver presses again and gets a second tx.
                            logger.error(
                                "cash_entry_command_publish_failed_orphan_tx",
                                gate_id=gate_code,
                                barcode=tx.barcode,
                                transaction_id=tx.id,
                                error=str(e),
                            )
                            return
                        logger.warning(
                            "cash_entry_command_publish_retry",
                            gate_id=gate_code,
                            barcode=tx.barcode,
                            error=str(e),
                        )
                logger.info("cash_entry_ticket_sent", gate_id=gate_code, barcode=tx.barcode)
            except Exception as e:
                logger.error("ticket_button_error", gate_id=gate_code, error=str(e))

    async def _handle_rfid_card_read(self, payload: dict) -> None:
        """RFID/UHF card read — branches on gate direction: entry creates tx, exit closes tx."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from sqlalchemy import func, select

        from api.app.models import Gate, Member, ParkingTransaction
        from api.app.services.gate_command import publish_command
        from api.app.services.transaction import create_entry_transaction
        from api.database import AsyncSessionLocal
        from shared.audio_tracks import (
            CARD_EXPIRED,
            CARD_NOT_REGISTERED,
            EXPIRES_IN_1_DAY,
            EXPIRES_IN_5_DAYS,
            MEMBER_INACTIVE,
            PLEASE_WAIT,
            UNCLOSED_TRANSACTION,
        )
        from shared.config import get_settings
        from shared.events import (
            DisplayTextCommand,
            OpenGateCommand,
            PlayAudioCommand,
            RejectCardCommand,
        )

        gate_code = payload.get("gate_id", "")
        card_number = payload.get("card_number", "")
        logger.info("rfid_card_read_received", gate_id=gate_code, card=card_number)

        async with AsyncSessionLocal() as db:
            try:
                gate_result = await db.execute(select(Gate).where(Gate.code == gate_code))
                gate = gate_result.scalar_one_or_none()
                if gate is None:
                    logger.error("rfid_gate_not_found", gate_id=gate_code)
                    return

                if gate.direction == "OUT":
                    # Exit: close active transaction, fee=0, open gate
                    from api.app.services.payment import process_rfid_payment
                    try:
                        from api.app.services.payment import run_exit_side_effects

                        result = await process_rfid_payment(
                            db,
                            gate_id=gate_code,
                            gate_out_id=gate.id,
                            card_number=card_number,
                        )
                        await db.commit()
                        await run_exit_side_effects(db, gate_code, result["transaction"].id, None)
                        # Daemon-driven OUT lane: the API must issue the open.
                        # Booth-driven exits open locally in booth_bridge, so
                        # this command is harmless there (no daemon consumes it).
                        await publish_command(OpenGateCommand(gate_id=gate_code))
                        logger.info("rfid_exit_gate_opened", gate_id=gate_code)
                    except ValueError as e:
                        msg = str(e)
                        if "No active transaction" in msg:
                            await publish_command(DisplayTextCommand(gate_id=gate_code, line1="Tidak Ada", line2="Transaksi Aktif"))
                        else:
                            await publish_command(DisplayTextCommand(gate_id=gate_code, line1="Kartu Tidak", line2="Valid"))
                        await publish_command(PlayAudioCommand(gate_id=gate_code, track=CARD_NOT_REGISTERED))
                        logger.warning("rfid_exit_rejected", gate_id=gate_code, reason=msg)
                    return

                # Entry: validate member, create transaction, open gate
                member_result = await db.execute(
                    select(Member).where(Member.card_number == card_number)
                )
                member = member_result.scalar_one_or_none()

                if member is None:
                    await publish_command(RejectCardCommand(gate_id=gate_code, line1="Kartu Tidak", line2="Terdaftar", audio_track=CARD_NOT_REGISTERED))
                    logger.info("rfid_member_not_found", gate_id=gate_code, card=card_number)
                    return

                if not member.is_active:
                    await publish_command(RejectCardCommand(gate_id=gate_code, line1="Kartu Tidak", line2="Aktif", audio_track=MEMBER_INACTIVE))
                    return

                local_today = datetime.now(
                    ZoneInfo(get_settings().app_timezone)
                ).date()
                if member.valid_until and member.valid_until < local_today:
                    await publish_command(RejectCardCommand(gate_id=gate_code, line1="Kartu Expired", line2="", audio_track=CARD_EXPIRED))
                    logger.info("rfid_member_expired", gate_id=gate_code, card=card_number)
                    return

                # Anti-passback / vehicle quota (configurable per site).
                from api.app.models.setting import Setting

                setting_rows = (
                    await db.execute(
                        select(Setting).where(
                            Setting.key.in_(
                                ["member_anti_passback", "member_max_vehicles"]
                            )
                        )
                    )
                ).scalars().all()
                setting_map = {row.key: row.value for row in setting_rows}
                anti_passback = str(
                    setting_map.get("member_anti_passback", "true")
                ).strip().lower() not in ("false", "0", "no", "off")
                try:
                    max_vehicles = int(setting_map.get("member_max_vehicles") or 1)
                except (TypeError, ValueError):
                    max_vehicles = 1

                active_count = (
                    await db.execute(
                        select(func.count())
                        .select_from(ParkingTransaction)
                        .where(
                            ParkingTransaction.card_number == card_number,
                            ParkingTransaction.status == "ACTIVE",
                        )
                    )
                ).scalar_one()

                if anti_passback and active_count > 0:
                    await publish_command(RejectCardCommand(gate_id=gate_code, line1="Transaksi", line2="Belum Selesai", audio_track=UNCLOSED_TRANSACTION))
                    logger.info(
                        "rfid_anti_passback_rejected",
                        gate_id=gate_code,
                        card=card_number,
                        active=active_count,
                    )
                    return

                if not anti_passback and max_vehicles > 0 and active_count >= max_vehicles:
                    await publish_command(RejectCardCommand(gate_id=gate_code, line1="Kuota", line2="Kendaraan Penuh", audio_track=PLEASE_WAIT))
                    logger.info(
                        "rfid_vehicle_quota_rejected",
                        gate_id=gate_code,
                        card=card_number,
                        active=active_count,
                        max_vehicles=max_vehicles,
                    )
                    return

                # Expiry warning — warn but allow entry (matches legacy MT00011/MT00012 behavior)
                if member.valid_until:
                    days_left = (member.valid_until - local_today).days
                    # Publish warnings without sleeping: this is the single
                    # consumer for every gate, so a 6s sleep here delayed all
                    # other lanes' card reads. The daemon queues display/audio
                    # before the open command, preserving the warning UX.
                    if days_left == 1:
                        await publish_command(DisplayTextCommand(gate_id=gate_code, line1="Kartu Habis", line2="Dalam 1 Hari"))
                        await publish_command(PlayAudioCommand(gate_id=gate_code, track=EXPIRES_IN_1_DAY))
                    elif days_left == 5:
                        await publish_command(DisplayTextCommand(gate_id=gate_code, line1="Kartu Habis", line2="Dalam 5 Hari"))
                        await publish_command(PlayAudioCommand(gate_id=gate_code, track=EXPIRES_IN_5_DAYS))

                await create_entry_transaction(
                    db,
                    card_number=card_number,
                    gate_in_id=gate.id,
                    payment_method="RFID_MEMBER",
                    member_id=member.id,
                    vehicle_type_id=member.vehicle_type_id,
                    plate_number=member.plate_number,
                )
                await db.commit()

                await publish_command(OpenGateCommand(gate_id=gate_code))
                logger.info("rfid_entry_gate_opened", gate_id=gate_code, member_id=member.id)
            except Exception as e:
                logger.error("rfid_card_read_error", gate_id=gate_code, error=str(e))

    async def _handle_help_button_pressed(self, payload: dict) -> None:
        """Help button at an entry gate: open one HELP_REQUEST alert for the POS.

        Repeat presses while a call is still open add nothing, so the POS shows
        one banner per gate until an operator marks it handled.
        """
        from sqlalchemy import select

        from api.app.models import Gate
        from api.app.models.operator_alert import OperatorAlert
        from api.database import AsyncSessionLocal

        gate_code = payload.get("gate_id", "")
        logger.warning("help_button_pressed", gate_id=gate_code)
        async with AsyncSessionLocal() as db:
            try:
                gate = (
                    await db.execute(select(Gate).where(Gate.code == gate_code))
                ).scalar_one_or_none()
                if gate is None:
                    logger.error("help_button_gate_not_found", gate_id=gate_code)
                    return
                open_call = (
                    await db.execute(
                        select(OperatorAlert.id).where(
                            OperatorAlert.gate_id == gate.id,
                            OperatorAlert.alert_type == "HELP_REQUEST",
                            OperatorAlert.is_resolved == False,  # noqa: E712
                        ).limit(1)
                    )
                ).scalar_one_or_none()
                if open_call is not None:
                    return
                db.add(
                    OperatorAlert(
                        gate_type=gate.direction.lower(),
                        gate_id=gate.id,
                        alert_type="HELP_REQUEST",
                        message=f"{gate.name} ({gate.code}) membutuhkan bantuan",
                    )
                )
                await db.commit()
            except Exception as e:
                logger.error("help_button_error", gate_id=gate_code, error=str(e))

    async def _handle_operator_alert(self, payload: dict, alert_type: str, message: str) -> None:
        """Persist a daemon/worker failure as an OperatorAlert row.

        The WS broadcaster already forwards the raw event to the gate's POS
        clients; the row is the durable record an operator can resolve.
        """
        from sqlalchemy import select

        from api.app.models import Gate, OperatorAlert
        from api.database import AsyncSessionLocal

        gate_code = payload.get("gate_id", "")
        logger.warning("operator_alert_event", gate_id=gate_code, alert_type=alert_type)
        if payload.get("error"):
            message = f"{message} ({payload.get('kind') or 'print'}: {payload['error']})"
        async with AsyncSessionLocal() as db:
            try:
                gate = (
                    await db.execute(select(Gate).where(Gate.code == gate_code))
                ).scalar_one_or_none()
                if gate is None:
                    logger.error("operator_alert_gate_not_found", gate_id=gate_code)
                    return
                db.add(
                    OperatorAlert(
                        gate_type=gate.direction.lower(),
                        gate_id=gate.id,
                        alert_type=alert_type,
                        message=message,
                    )
                )
                await db.commit()
            except Exception as e:
                logger.error("operator_alert_error", gate_id=gate_code, error=str(e))

    async def _handle_vehicle_detected(self, payload: dict) -> None:
        """Handle vehicle_detected event — logged for monitoring."""
        gate_id = payload.get("gate_id", "")
        logger.info("vehicle_detected_received", gate_id=gate_id)


# Global instance
event_consumer = EventConsumer()

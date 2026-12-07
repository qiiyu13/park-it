"""Tests for the Redis Pub/Sub event consumer."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.app.services.event_consumer import EventConsumer


class MockPubSub:
    """Mock aioredis pub/sub for testing."""

    def __init__(self, messages=None):
        self.messages = messages or []
        self.psubscribe_called = False
        self.punsubscribe_called = False
        self.closed = False
        self.pattern = None

    async def psubscribe(self, *args):
        self.psubscribe_called = True
        self.pattern = args[0] if args else None

    async def punsubscribe(self, *args):
        self.punsubscribe_called = True

    async def close(self):
        self.closed = True

    async def listen(self):
        for msg in self.messages:
            yield msg
        # Block until cancelled so the consumer task stays alive
        while True:
            await asyncio.sleep(0.05)


def _make_mock_redis_client(mock_pubsub):
    """Build a mock redis_client with async connect and a pubsub factory."""
    mock_redis = MagicMock()
    mock_redis.pubsub.return_value = mock_pubsub

    mock_rc = MagicMock()
    mock_rc.connect = AsyncMock()
    mock_rc.client = mock_redis
    return mock_rc


@pytest.mark.asyncio
async def test_event_consumer_subscribes_to_redis():
    """EventConsumer should psubscribe to parking.events.* on start."""
    mock_pubsub = MockPubSub()
    mock_rc = _make_mock_redis_client(mock_pubsub)

    with patch("api.app.services.event_consumer.redis_client", mock_rc):
        consumer = EventConsumer()
        await consumer.start()
        # Give the task a moment to reach psubscribe
        await asyncio.sleep(0.1)

        assert mock_pubsub.psubscribe_called is True
        assert mock_pubsub.pattern == "parking.events.*"
        assert mock_rc.connect.called is True

        await consumer.stop()
        assert mock_pubsub.punsubscribe_called is True
        assert mock_pubsub.closed is True


class _StreamRedis:
    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.acked: list[str] = []

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys.add(key)
        return True

    async def xack(self, stream, group, msg_id):
        self.acked.append(msg_id)
        return 1


def _ticket_entry() -> dict:
    import json
    from datetime import UTC, datetime

    return {
        "event": json.dumps({
            "event_type": "ticket_button_pressed",
            "gate_id": "GIN01",
            "timestamp": datetime.now(UTC).isoformat(),
        })
    }


@pytest.mark.asyncio
async def test_eventlog_ticket_handled_once_and_acked():
    fake = _StreamRedis()
    mock_rc = MagicMock(client=fake)
    with patch("api.app.services.event_consumer.redis_client", mock_rc):
        consumer = EventConsumer()
        consumer._handle_ticket_button_pressed = AsyncMock()
        stream = "parking.eventlog.GIN01"
        await consumer._handle_eventlog_entry(stream, "5-0", _ticket_entry())
        await consumer._handle_eventlog_entry(stream, "5-0", _ticket_entry())  # redelivery

    consumer._handle_ticket_button_pressed.assert_awaited_once()
    assert consumer._handle_ticket_button_pressed.await_args.args[0]["_event_id"] == "5-0"
    assert fake.acked == ["5-0", "5-0"]


@pytest.mark.asyncio
async def test_pubsub_ticket_left_to_stream_when_logged():
    import json

    consumer = EventConsumer()
    consumer._handle_ticket_button_pressed = AsyncMock()
    logged = {"event_type": "ticket_button_pressed", "gate_id": "GIN01", "_event_id": "5-0"}
    await consumer._handle_message("parking.events.GIN01", json.dumps(logged))
    consumer._handle_ticket_button_pressed.assert_not_awaited()

    # Daemon XADD failed (no _event_id): Pub/Sub is the only copy.
    del logged["_event_id"]
    await consumer._handle_message("parking.events.GIN01", json.dumps(logged))
    consumer._handle_ticket_button_pressed.assert_awaited_once()


@pytest.mark.asyncio
async def test_press_id_dedupes_pubsub_and_stream_paths():
    """XADD wrote but raised: Pub/Sub copy (no _event_id) and stream entry
    share _press_id, so only the first path creates a transaction."""
    import json

    fake = _StreamRedis()
    with patch("api.app.services.event_consumer.redis_client", MagicMock(client=fake)):
        consumer = EventConsumer()
        consumer._handle_ticket_button_pressed = AsyncMock()
        entry = _ticket_entry()
        payload = json.loads(entry["event"])
        payload["_press_id"] = "abc"
        entry["event"] = json.dumps(payload)
        await consumer._handle_message("parking.events.GIN01", json.dumps(payload))
        await consumer._handle_eventlog_entry("parking.eventlog.GIN01", "5-0", entry)

    consumer._handle_ticket_button_pressed.assert_awaited_once()
    assert fake.acked == ["5-0"]


@pytest.mark.asyncio
async def test_pubsub_press_from_unknown_gate_triggers_rescan():
    import json

    consumer = EventConsumer()
    consumer._handle_ticket_button_pressed = AsyncMock()
    consumer._streams["parking.eventlog.GIN01"] = ">"
    msg = {"event_type": "ticket_button_pressed", "gate_id": "GIN01", "_event_id": "1-0"}
    await consumer._handle_message("parking.events.GIN01", json.dumps(msg))
    assert consumer._rescan is False
    msg["gate_id"] = "GIN02"
    await consumer._handle_message("parking.events.GIN02", json.dumps(msg))
    assert consumer._rescan is True



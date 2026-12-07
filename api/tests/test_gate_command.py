"""Command streams are bounded so a dead daemon cannot grow Redis forever."""

from unittest.mock import AsyncMock, MagicMock, patch

from api.app.services.gate_command import publish_command
from shared.events import OpenGateCommand


async def test_publish_command_caps_stream_length():
    client = MagicMock(xadd=AsyncMock(return_value="1-0"))
    rc = MagicMock(connect=AsyncMock(), client=client)
    with patch("api.app.services.gate_command.redis_client", rc):
        assert await publish_command(OpenGateCommand(gate_id="GIN01")) == "1-0"
    kwargs = client.xadd.await_args.kwargs
    assert kwargs == {"maxlen": 1000, "approximate": True}

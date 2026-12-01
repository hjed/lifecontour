"""Unit tests for StreamConsumer surviving a Redis that cannot set up its group yet.

A consumer that starts while Redis is down or still loading its dataset must keep
retrying its consumer-group setup inside the read loop, rather than dying before
the loop and leaving its group unconsumed.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.exceptions import BusyLoadingError
from structlog.testing import capture_logs

from core_shared import stream_consumer
from core_shared.stream_client import StreamClient, StreamEvent
from core_shared.stream_consumer import EventRoute, StreamConsumer

STREAM_NAME = "pms:domain-events"
GROUP_NAME = "test-group"
CONSUMER_NAME = "test-consumer-1"

_EVENT = StreamEvent(
    message_id="1-0",
    event_id="evt-1",
    event_type="contact.created",
    aggregate_id=42,
    event_data={"contact_id": 42},
    occurred_at="2024-01-01T12:00:00Z",
)


def _make_stream_client() -> MagicMock:
    client = MagicMock(spec=StreamClient)
    client.ensure_consumer_group = AsyncMock()
    client.read_events = AsyncMock(return_value=[])
    client.acknowledge = AsyncMock()
    client.get_pending_entries = AsyncMock(return_value=[])
    client.claim_pending = AsyncMock(return_value=[])
    return client


def _make_consumer(
    stream_client: MagicMock, handled: list[StreamEvent]
) -> StreamConsumer:
    async def handle(event: StreamEvent) -> None:
        handled.append(event)

    return StreamConsumer(
        stream_client=stream_client,
        stream_name=STREAM_NAME,
        group_name=GROUP_NAME,
        consumer_name=CONSUMER_NAME,
        routes=[EventRoute("contact.", handle)],
    )


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    sleep = AsyncMock()
    monkeypatch.setattr(stream_consumer.asyncio, "sleep", sleep)
    return sleep


class TestConsumerGroupSetupRetry:
    @pytest.mark.asyncio
    async def test_group_setup_failure_is_retried_then_events_are_handled(
        self, no_sleep: AsyncMock
    ) -> None:
        client = _make_stream_client()
        client.ensure_consumer_group.side_effect = [
            BusyLoadingError("Redis is loading the dataset in memory"),
            None,
        ]
        handled: list[StreamEvent] = []
        consumer = _make_consumer(client, handled)

        async def read_once_then_stop(**_: object) -> list[StreamEvent]:
            consumer.stop()
            return [_EVENT]

        client.read_events.side_effect = read_once_then_stop

        await consumer.start()

        assert handled == [_EVENT]
        client.acknowledge.assert_awaited_once_with(STREAM_NAME, GROUP_NAME, "1-0")
        assert client.ensure_consumer_group.await_count == 2
        no_sleep.assert_awaited_once_with(1)

    @pytest.mark.asyncio
    async def test_consumer_does_not_read_or_report_started_while_group_setup_fails(
        self, no_sleep: AsyncMock
    ) -> None:
        client = _make_stream_client()
        consumer = _make_consumer(client, [])
        attempts = 0

        async def fail_three_times_then_stop(*_: object, **_kwargs: object) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 3:
                consumer.stop()
            raise BusyLoadingError("Redis is loading the dataset in memory")

        client.ensure_consumer_group.side_effect = fail_three_times_then_stop

        with capture_logs() as logs:
            await consumer.start()

        client.read_events.assert_not_awaited()
        assert "Stream consumer started" not in [log["event"] for log in logs]
        assert no_sleep.await_count == 3

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("no_sleep")
    async def test_read_error_after_group_is_ready_does_not_set_up_group_again(
        self,
    ) -> None:
        client = _make_stream_client()
        handled: list[StreamEvent] = []
        consumer = _make_consumer(client, handled)
        reads = 0

        async def fail_then_stop(**_: object) -> list[StreamEvent]:
            nonlocal reads
            reads += 1
            if reads == 1:
                raise ConnectionError("connection reset")
            consumer.stop()
            return [_EVENT]

        client.read_events.side_effect = fail_then_stop

        with capture_logs() as logs:
            await consumer.start()

        client.ensure_consumer_group.assert_awaited_once_with(
            STREAM_NAME, GROUP_NAME, start_id="0"
        )
        assert handled == [_EVENT]
        assert [log["event"] for log in logs].count("Stream consumer started") == 1

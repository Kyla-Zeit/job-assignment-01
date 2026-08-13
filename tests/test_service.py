import asyncio
from datetime import datetime, timezone

import pytest

from telemetry_gateway.models import (
    BootRegistrationResult,
    DeviceState,
    IngestResult,
    TelemetryInput,
)
from telemetry_gateway.service import TelemetryService


class FakeRepository:
    def __init__(
        self,
        result: IngestResult | None = None,
        error: Exception | None = None,
        calls: list[str] | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls = calls
        self.ingest_calls = 0

    def register_boot(self, _event):
        return BootRegistrationResult("device-01", "boot-a", 1, True)

    def ingest(self, _event, _received_at):
        self.ingest_calls += 1
        if self.error is not None:
            raise self.error
        assert self.result is not None
        if self.calls is not None:
            self.calls.append("commit")
        return self.result

    def list_current_states(self):
        return []

    def list_events(self, _limit):
        return []

    def ping(self):
        return True


class RecordingPublisher:
    def __init__(self, calls: list[str] | None = None) -> None:
        self.calls = calls
        self.states: list[DeviceState] = []

    async def publish(self, state: DeviceState) -> None:
        if self.calls is not None:
            self.calls.append("publish")
        self.states.append(state)


def make_event() -> TelemetryInput:
    return TelemetryInput.model_validate(
        {
            "deviceId": "device-01",
            "bootId": "boot-a",
            "sequence": 1,
            "deviceTime": "2026-08-12T09:00:00Z",
            "metric": "temperature",
            "value": 21.4,
        }
    )


def make_state() -> DeviceState:
    return DeviceState(
        device_id="device-01",
        boot_id="boot-a",
        generation=1,
        sequence=1,
        device_time="2026-08-12T09:00:00+00:00",
        received_at="2026-08-12T09:00:01+00:00",
        metric="temperature",
        value=21.4,
    )


def make_service(
    repository: FakeRepository, publisher: RecordingPublisher
) -> TelemetryService:
    return TelemetryService(
        repository,
        publisher,
        now=lambda: datetime(2026, 8, 12, 9, 0, 1, tzinfo=timezone.utc),
    )


def test_service_publishes_only_after_changed_state_is_committed() -> None:
    event = make_event()
    state = make_state()
    calls: list[str] = []
    repository = FakeRepository(IngestResult(False, True, state), calls=calls)
    publisher = RecordingPublisher(calls)
    service = make_service(repository, publisher)

    result = asyncio.run(service.ingest(event))

    assert result.current_changed is True
    assert repository.ingest_calls == 1
    assert publisher.states == [state]
    assert calls == ["commit", "publish"]


@pytest.mark.parametrize(
    "result",
    [
        IngestResult(duplicate=True, current_changed=False),
        IngestResult(duplicate=False, current_changed=False),
    ],
)
def test_service_does_not_publish_duplicate_or_stale_events(
    result: IngestResult,
) -> None:
    repository = FakeRepository(result)
    publisher = RecordingPublisher()
    service = make_service(repository, publisher)

    assert asyncio.run(service.ingest(make_event())) == result
    assert publisher.states == []


def test_service_does_not_publish_when_the_transaction_fails() -> None:
    sqlite_error = RuntimeError("commit failed")
    repository = FakeRepository(error=sqlite_error)
    publisher = RecordingPublisher()
    service = make_service(repository, publisher)

    with pytest.raises(RuntimeError, match="commit failed") as caught:
        asyncio.run(service.ingest(make_event()))

    assert caught.value is sqlite_error
    assert publisher.states == []

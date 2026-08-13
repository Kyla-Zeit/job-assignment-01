import asyncio

import pytest

from telemetry_gateway.models import DeviceState
from telemetry_gateway.realtime import RealtimeHub


def state(sequence: int) -> DeviceState:
    return DeviceState(
        device_id="device-01",
        boot_id="boot-a",
        generation=1,
        sequence=sequence,
        device_time=f"2026-08-12T09:00:{sequence:02d}+00:00",
        received_at=f"2026-08-12T09:00:{sequence:02d}+00:00",
        metric="temperature",
        value=20.0 + sequence,
    )


class FakeSocket:
    def __init__(
        self,
        *,
        send_gate: asyncio.Event | None = None,
        fail_send: bool = False,
        send_delay: float = 0,
    ) -> None:
        self.send_gate = send_gate
        self.fail_send = fail_send
        self.send_delay = send_delay
        self.accepted = False
        self.closed_with: list[int] = []
        self.sent: list[dict] = []
        self.send_started = asyncio.Event()
        self.active_sends = 0
        self.max_active_sends = 0

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, message: dict) -> None:
        self.active_sends += 1
        self.max_active_sends = max(self.max_active_sends, self.active_sends)
        self.send_started.set()
        try:
            if self.fail_send:
                raise RuntimeError("transport failed")
            if self.send_gate is not None:
                await self.send_gate.wait()
            if self.send_delay:
                await asyncio.sleep(self.send_delay)
            self.sent.append(message)
        finally:
            self.active_sends -= 1

    async def close(self, code: int) -> None:
        self.closed_with.append(code)


async def wait_until(predicate, timeout: float = 0.5) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(poll(), timeout=timeout)


def test_slow_client_is_bounded_and_does_not_block_healthy_client() -> None:
    async def scenario() -> None:
        hub = RealtimeHub(max_pending_messages=2, close_timeout_seconds=0.1)
        blocked = asyncio.Event()
        slow = FakeSocket(send_gate=blocked)
        healthy = FakeSocket()
        await hub.connect(slow)  # type: ignore[arg-type]
        await hub.connect(healthy)  # type: ignore[arg-type]

        await asyncio.wait_for(hub.publish(state(1)), timeout=0.05)
        await asyncio.wait_for(slow.send_started.wait(), timeout=0.1)
        await wait_until(lambda: len(healthy.sent) == 1)

        await hub.publish(state(2))
        await wait_until(lambda: len(healthy.sent) == 2)
        await hub.publish(state(3))
        await wait_until(lambda: len(healthy.sent) == 3)
        await asyncio.wait_for(hub.publish(state(4)), timeout=0.05)

        await wait_until(lambda: len(healthy.sent) == 4)
        await wait_until(lambda: slow.closed_with == [1013])
        assert hub.size == 1

        await hub.publish(state(5))
        await wait_until(lambda: len(healthy.sent) == 5)
        assert [message["data"]["sequence"] for message in healthy.sent] == [
            1,
            2,
            3,
            4,
            5,
        ]
        await hub.close()

    asyncio.run(scenario())


def test_failing_client_is_removed_without_affecting_other_clients() -> None:
    async def scenario() -> None:
        hub = RealtimeHub(max_pending_messages=2, close_timeout_seconds=0.1)
        failing = FakeSocket(fail_send=True)
        healthy = FakeSocket()
        await hub.connect(failing)  # type: ignore[arg-type]
        await hub.connect(healthy)  # type: ignore[arg-type]

        await hub.publish(state(1))
        await wait_until(lambda: hub.size == 1)
        await wait_until(lambda: len(healthy.sent) == 1)
        assert failing.closed_with == [1011]

        await hub.publish(state(2))
        await wait_until(lambda: len(healthy.sent) == 2)
        await hub.close()

    asyncio.run(scenario())


def test_each_client_has_exactly_one_serial_sender() -> None:
    async def scenario() -> None:
        hub = RealtimeHub(max_pending_messages=8)
        client = FakeSocket(send_delay=0.001)
        await hub.connect(client)  # type: ignore[arg-type]

        for sequence in range(1, 7):
            await hub.publish(state(sequence))
        await wait_until(lambda: len(client.sent) == 6)

        assert client.max_active_sends == 1
        assert [message["data"]["sequence"] for message in client.sent] == list(
            range(1, 7)
        )
        await hub.disconnect(client)  # type: ignore[arg-type]
        await hub.disconnect(client)  # type: ignore[arg-type]
        assert hub.size == 0

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("max_pending_messages", "close_timeout_seconds"),
    [(0, 1.0), (-1, 1.0), (1, 0), (1, -1)],
)
def test_realtime_limits_must_be_positive(
    max_pending_messages: int, close_timeout_seconds: float
) -> None:
    with pytest.raises(ValueError):
        RealtimeHub(max_pending_messages, close_timeout_seconds)

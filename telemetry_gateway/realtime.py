from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import WebSocket

from telemetry_gateway.models import DeviceState


class StatePublisher(Protocol):
    async def publish(self, state: DeviceState) -> None: ...


@dataclass(slots=True)
class _Client:
    socket: WebSocket
    queue: asyncio.Queue[dict[str, Any]]
    sender: asyncio.Task[None] | None = None


class RealtimeHub:
    def __init__(
        self,
        max_pending_messages: int = 32,
        close_timeout_seconds: float = 1.0,
    ) -> None:
        if max_pending_messages <= 0:
            raise ValueError("max_pending_messages must be positive")
        if close_timeout_seconds <= 0:
            raise ValueError("close_timeout_seconds must be positive")

        self._max_pending_messages = max_pending_messages
        self._close_timeout_seconds = close_timeout_seconds
        self._clients: dict[WebSocket, _Client] = {}
        self._cleanup_tasks: set[asyncio.Task[None]] = set()

    async def connect(self, socket: WebSocket) -> None:
        await socket.accept()
        client = _Client(
            socket=socket,
            queue=asyncio.Queue(maxsize=self._max_pending_messages),
        )
        self._clients[socket] = client
        client.sender = asyncio.create_task(self._send(client))

    async def disconnect(self, socket: WebSocket) -> None:
        client = self._clients.pop(socket, None)
        if client is None:
            return
        await self._cancel_sender(client)

    async def publish(self, state: DeviceState) -> None:
        message = {"type": "device.state.changed", "data": state.to_api()}
        for client in tuple(self._clients.values()):
            try:
                client.queue.put_nowait(message)
            except asyncio.QueueFull:
                self._drop_slow_client(client)

    async def close(self) -> None:
        clients = tuple(self._clients.values())
        self._clients.clear()
        for client in clients:
            if client.sender is not None:
                client.sender.cancel()
        await asyncio.gather(
            *(self._cancel_sender(client) for client in clients),
            return_exceptions=True,
        )
        await asyncio.gather(
            *(self._close_socket(client.socket, code=1001) for client in clients),
            return_exceptions=True,
        )
        if self._cleanup_tasks:
            await asyncio.gather(*tuple(self._cleanup_tasks), return_exceptions=True)

    async def _send(self, client: _Client) -> None:
        try:
            while True:
                message = await client.queue.get()
                await client.socket.send_json(message)
        except asyncio.CancelledError:
            raise
        except Exception:
            if self._clients.pop(client.socket, None) is client:
                await self._close_socket(client.socket, code=1011)

    def _drop_slow_client(self, client: _Client) -> None:
        if self._clients.pop(client.socket, None) is not client:
            return
        if client.sender is not None:
            client.sender.cancel()
        cleanup = asyncio.create_task(self._retire(client, code=1013))
        self._cleanup_tasks.add(cleanup)
        cleanup.add_done_callback(self._cleanup_tasks.discard)

    async def _retire(self, client: _Client, code: int) -> None:
        await self._cancel_sender(client)
        await self._close_socket(client.socket, code=code)

    @staticmethod
    async def _cancel_sender(client: _Client) -> None:
        if client.sender is None:
            return
        client.sender.cancel()
        with suppress(asyncio.CancelledError):
            await client.sender

    async def _close_socket(self, socket: WebSocket, code: int) -> None:
        with suppress(Exception):
            await asyncio.wait_for(
                socket.close(code=code),
                timeout=self._close_timeout_seconds,
            )

    @property
    def size(self) -> int:
        return len(self._clients)

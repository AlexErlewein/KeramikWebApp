"""Simple WebSocket hub that pushes live updates to all connected displays."""

import asyncio
import logging
from typing import Any

from fastapi import WebSocket

log = logging.getLogger(__name__)


class Broadcaster:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def send(self, ws: WebSocket, message: dict[str, Any]) -> None:
        try:
            await ws.send_json(message)
        except Exception:  # client went away
            self.disconnect(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        if self._clients:
            await asyncio.gather(*(self.send(ws, message) for ws in list(self._clients)))


broadcaster = Broadcaster()

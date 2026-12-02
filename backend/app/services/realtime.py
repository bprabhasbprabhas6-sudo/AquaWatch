"""Lightweight real-time refresh notifications over WebSockets."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket

from .log_service import log_event
from ..database.base import SessionLocal


class RealtimeManager:
    """Tracks dashboard WebSocket clients and broadcasts refresh signals."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)
        await websocket.send_json({"type": "connected", "message": "AquaWatch live updates ready"})

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for connection in list(self._connections):
            try:
                await connection.send_json(payload)
            except Exception:
                stale.append(connection)
        for connection in stale:
            self.disconnect(connection)

    def notify(self, payload: dict[str, Any]) -> None:
        """Thread-safe notification from synchronous route handlers."""
        if self._loop is None or not self._connections:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)
        except RuntimeError:
            with SessionLocal() as db:
                log_event(db, "Real-time notification skipped: event loop unavailable", module="websocket")
                db.commit()


realtime_manager = RealtimeManager()

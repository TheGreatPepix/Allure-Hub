import asyncio

from fastapi import WebSocket

SEND_TIMEOUT_SECONDS = 10


class ReportNotifier:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def broadcast(
        self,
        report_id: str,
        status: str,
        error: str | None = None,
    ) -> None:
        async with self._lock:
            connections = list(self._connections)
        if not connections:
            return
        message = {
            "type": "report-status",
            "report_id": report_id,
            "status": status,
            "url": f"/r/{report_id}/",
            "error": error,
        }
        async def send(connection: WebSocket) -> None:
            try:
                await asyncio.wait_for(
                    connection.send_json(message),
                    timeout=SEND_TIMEOUT_SECONDS,
                )
            except Exception:
                await self.disconnect(connection)

        await asyncio.gather(*(send(connection) for connection in connections))


report_notifier = ReportNotifier()

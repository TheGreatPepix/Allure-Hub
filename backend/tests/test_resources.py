import asyncio
import time

from app import notifications
from app.notifications import ReportNotifier
from app.rate_limit import SlidingWindowRateLimiter


def test_rate_limiter_prunes_inactive_keys():
    limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=0)
    for key in range(1000):
        assert limiter.allow(str(key))
    limiter.allow("latest")
    assert len(limiter._hits) == 1


async def test_websocket_send_timeout_disconnects_slow_client(monkeypatch):
    class SlowConnection:
        async def send_json(self, _message):
            await asyncio.sleep(10)

    monkeypatch.setattr(notifications, "SEND_TIMEOUT_SECONDS", 0.01)
    notifier = ReportNotifier()
    connection = SlowConnection()
    notifier._connections.add(connection)

    started = time.monotonic()
    await notifier.broadcast("report-id", "ready")

    assert time.monotonic() - started < 1
    assert not notifier._connections

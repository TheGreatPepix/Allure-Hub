import asyncio
import functools
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import TypeVar

from app.config import get_settings

T = TypeVar("T")


class FileQueueFull(Exception):
    pass


class FileExecutor:
    def __init__(self) -> None:
        settings = get_settings()
        self._executor = ThreadPoolExecutor(
            max_workers=settings.file_workers,
            thread_name_prefix="allure-hub-files",
        )
        self._limit = settings.file_workers + settings.file_queue_size
        self._pending = 0

    @property
    def full(self) -> bool:
        return self._pending >= self._limit

    async def run(self, function: Callable[..., T], *args: object) -> T:
        if self.full:
            raise FileQueueFull("Очередь файловых операций заполнена")
        self._pending += 1
        try:
            future = asyncio.get_running_loop().run_in_executor(
                self._executor,
                functools.partial(function, *args),
            )
            try:
                return await asyncio.shield(future)
            except asyncio.CancelledError:
                with suppress(Exception):
                    await future
                raise
        finally:
            self._pending -= 1

    async def close(self) -> None:
        await asyncio.to_thread(self._executor.shutdown, wait=True)


file_executor = FileExecutor()

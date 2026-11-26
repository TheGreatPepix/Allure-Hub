import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select

from app.database import SessionLocal
from app.file_executor import FileQueueFull, file_executor
from app.models import Project, Report, ReportStatus
from app.notifications import report_notifier
from app.storage import (
    create_report_archive,
    remove_report_archive,
    remove_report_directory,
    report_archive_path,
    report_path,
    restore_report_files,
)
from app.time import utcnow

logger = logging.getLogger(__name__)


class ReportTaskManager:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def synchronized(self) -> AsyncIterator[None]:
        async with self._lock:
            yield

    async def start_restore(self, report_id: str) -> ReportStatus:
        async with self._lock:
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is None:
                    raise LookupError(report_id)
                status = ReportStatus(report.status)
                existing = self._tasks.get(report_id)
                if existing and not existing.done():
                    logger.debug("Restore of report %s already in progress, skipping", report_id)
                    return status
                if status in (ReportStatus.READY, ReportStatus.ARCHIVING):
                    logger.debug("Skipping restore of report %s, status is %s", report_id, status)
                    return status
                if file_executor.full:
                    raise FileQueueFull("Очередь восстановления заполнена")
                report.status = ReportStatus.RESTORING
                report.restore_error = None
                await session.commit()
            task = asyncio.create_task(self._restore(report_id))
            self._tasks[report_id] = task
            task.add_done_callback(lambda done: self._forget(report_id, done))

        logger.info("Starting restore of report %s", report_id)
        await report_notifier.broadcast(report_id, ReportStatus.RESTORING)
        return ReportStatus.RESTORING

    async def start_archive(self, report_id: str) -> ReportStatus:
        async with self._lock:
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is None:
                    raise LookupError(report_id)
                status = ReportStatus(report.status)
                existing = self._tasks.get(report_id)
                if existing and not existing.done():
                    logger.debug("Archive of report %s already in progress, skipping", report_id)
                    return status
                if status in (ReportStatus.ARCHIVED, ReportStatus.ARCHIVING):
                    logger.debug("Skipping archive of report %s, status is %s", report_id, status)
                    return status
                if status == ReportStatus.RESTORING:
                    logger.debug("Skipping archive of report %s, restore is in progress", report_id)
                    return status
                if file_executor.full:
                    raise FileQueueFull("Очередь архивации заполнена")
                report.status = ReportStatus.ARCHIVING
                report.restore_error = None
                await session.commit()
            task = asyncio.create_task(self._archive(report_id))
            self._tasks[report_id] = task
            task.add_done_callback(lambda done: self._forget(report_id, done))

        logger.info("Starting archive of report %s", report_id)
        await report_notifier.broadcast(report_id, ReportStatus.ARCHIVING)
        return ReportStatus.ARCHIVING

    def _forget(self, report_id: str, task: asyncio.Task) -> None:
        if self._tasks.get(report_id) is task:
            self._tasks.pop(report_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error(
                "Report task %s terminated unexpectedly",
                report_id,
                exc_info=(type(error), error, error.__traceback__),
            )

    async def _archive(self, report_id: str) -> None:
        started = time.monotonic()
        try:
            async with SessionLocal() as session:
                result = await session.execute(
                    select(Report, Project.slug)
                    .join(Project, Report.project_id == Project.id)
                    .where(Report.id == report_id)
                )
                _, project_slug = result.one()

            archive_size = await create_report_archive(project_slug, report_id)
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is None:
                    return
                report.status = ReportStatus.ARCHIVED
                report.size_bytes = archive_size
                await session.commit()
            await remove_report_directory(project_slug, report_id)
            logger.info(
                "Archived report %s (%d bytes, %.2fs)",
                report_id,
                archive_size,
                time.monotonic() - started,
            )
            await report_notifier.broadcast(report_id, ReportStatus.ARCHIVED)
        except Exception as error:
            logger.exception(
                "Failed to archive report %s after %.2fs",
                report_id,
                time.monotonic() - started,
            )
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is not None:
                    report.status = ReportStatus.READY
                    await session.commit()
            await report_notifier.broadcast(report_id, ReportStatus.READY, str(error))

    async def _restore(self, report_id: str) -> None:
        started = time.monotonic()
        try:
            async with SessionLocal() as session:
                result = await session.execute(
                    select(Report, Project.slug)
                    .join(Project, Report.project_id == Project.id)
                    .where(Report.id == report_id)
                )
                row = result.one()
                report, project_slug = row

            size_bytes = await restore_report_files(project_slug, report_id)
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is None:
                    return
                report.status = ReportStatus.READY
                report.size_bytes = size_bytes
                report.last_accessed_at = utcnow()
                report.restore_error = None
                await session.commit()
            await remove_report_archive(project_slug, report_id)
            logger.info(
                "Restored report %s (%d bytes, %.2fs)",
                report_id,
                size_bytes,
                time.monotonic() - started,
            )
            await report_notifier.broadcast(report_id, ReportStatus.READY)
        except Exception as error:
            logger.exception(
                "Failed to restore report %s after %.2fs",
                report_id,
                time.monotonic() - started,
            )
            async with SessionLocal() as session:
                report = await session.get(Report, report_id)
                if report is not None:
                    report.status = ReportStatus.ARCHIVED
                    report.restore_error = str(error)
                    await session.commit()
            await report_notifier.broadcast(
                report_id,
                ReportStatus.ARCHIVED,
                str(error),
            )

    async def recover(self) -> None:
        async with SessionLocal() as session:
            result = await session.execute(
                select(Report, Project.slug)
                .join(Project, Report.project_id == Project.id)
                .where(Report.status.in_([ReportStatus.ARCHIVING, ReportStatus.RESTORING]))
            )
            interrupted = result.all()
            for report, project_slug in interrupted:
                archive_exists, directory_exists = await asyncio.gather(
                    asyncio.to_thread(report_archive_path(project_slug, report.id).exists),
                    asyncio.to_thread(report_path(project_slug, report.id).exists),
                )
                if archive_exists and not directory_exists:
                    report.status = ReportStatus.ARCHIVED
                else:
                    report.status = ReportStatus.READY
            await session.commit()
        if interrupted:
            logger.info(
                "Recovered %d interrupted report task(s) after restart",
                len(interrupted),
            )

    async def close(self) -> None:
        async with self._lock:
            tasks = list(self._tasks.values())
            for task in tasks:
                task.cancel()
        if tasks:
            logger.info("Cancelling %d background report task(s) on shutdown", len(tasks))
            await asyncio.gather(*tasks, return_exceptions=True)


report_task_manager = ReportTaskManager()

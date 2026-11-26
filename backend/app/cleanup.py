import asyncio
import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.file_executor import FileQueueFull
from app.models import Project, Report, ReportStatus
from app.report_tasks import report_task_manager
from app.settings_store import get_app_settings
from app.storage import cleanup_storage, remove_report
from app.time import utcnow

logger = logging.getLogger(__name__)
DELETE_BATCH_SIZE = 100
ACTIVE_STATUSES = (ReportStatus.ARCHIVING, ReportStatus.RESTORING)


class ReportBusy(RuntimeError):
    pass


async def delete_reports(
    session: AsyncSession,
    reports: list[tuple[Report, str]],
) -> None:
    if not reports:
        return
    async with report_task_manager.synchronized():
        for report, _ in reports:
            await session.refresh(report)
            if ReportStatus(report.status) in ACTIVE_STATUSES:
                raise ReportBusy(f"Отчёт {report.id} сейчас архивируется или восстанавливается")
        for report, _ in reports:
            await session.delete(report)
        await session.commit()

    for report, project_slug in reports:
        try:
            await remove_report(project_slug, report.id)
        except (OSError, FileQueueFull):
            logger.exception(
                "Failed to remove files for deleted report %s; storage reconciliation will retry",
                report.id,
            )


async def delete_report(session: AsyncSession, report: Report, project_slug: str) -> None:
    await delete_reports(session, [(report, project_slug)])


async def enforce_project_limit(session: AsyncSession, project: Project) -> None:
    settings = await get_app_settings(session)
    limit = project.max_reports
    if limit is None:
        limit = settings.max_reports_per_project
    if limit == 0:
        return

    removed = 0
    while True:
        result = await session.execute(
            select(Report)
            .where(
                Report.project_id == project.id,
                Report.status.not_in(ACTIVE_STATUSES),
            )
            .order_by(Report.created_at.desc(), Report.id.desc())
            .offset(limit)
            .limit(DELETE_BATCH_SIZE)
        )
        reports = [(report, project.slug) for report in result.scalars().all()]
        if not reports:
            break
        await delete_reports(session, reports)
        removed += len(reports)
        if len(reports) < DELETE_BATCH_SIZE:
            break
    if removed:
        logger.info(
            "Project %s: removed %d report(s) exceeding the limit of %d",
            project.slug,
            removed,
            limit,
        )


async def enforce_all_project_limits(session: AsyncSession) -> None:
    settings = await get_app_settings(session)
    ranked = (
        select(
            Report.id.label("report_id"),
            func.row_number()
            .over(
                partition_by=Report.project_id,
                order_by=(Report.created_at.desc(), Report.id.desc()),
            )
            .label("position"),
        )
        .where(Report.status.not_in(ACTIVE_STATUSES))
        .subquery()
    )
    effective_limit = func.coalesce(Project.max_reports, settings.max_reports_per_project)
    result = await session.execute(
        select(Report, Project.slug)
        .join(Project, Report.project_id == Project.id)
        .join(ranked, ranked.c.report_id == Report.id)
        .where(effective_limit > 0, ranked.c.position > effective_limit)
        .limit(10 * DELETE_BATCH_SIZE)
    )
    reports = list(result.all())
    await delete_reports(session, reports)
    if reports:
        logger.info("Removed %d report(s) exceeding project limits", len(reports))


async def cleanup_once() -> None:
    async with SessionLocal() as session:
        expired = await session.execute(
            select(Report, Project.slug)
            .join(Project, Report.project_id == Project.id)
            .where(
                Report.expires_at.is_not(None),
                Report.expires_at <= utcnow(),
                Report.status.not_in(ACTIVE_STATUSES),
            )
        )
        expired_reports = list(expired.all())
        await delete_reports(session, expired_reports)
        if expired_reports:
            logger.info("Removed %d expired report(s)", len(expired_reports))

        await enforce_all_project_limits(session)


async def archive_old_reports() -> None:
    async with SessionLocal() as session:
        settings = await get_app_settings(session)
        if settings.archive_after_days == 0:
            return
        cutoff = utcnow() - timedelta(days=settings.archive_after_days)
        result = await session.execute(
            select(Report.id).where(
                Report.status == ReportStatus.READY,
                func.coalesce(Report.last_accessed_at, Report.created_at) <= cutoff,
            )
        )
        candidates = list(result.scalars().all())
        if not candidates:
            return
        logger.info(
            "Found %d report(s) idle for more than %d day(s), archiving",
            len(candidates),
            settings.archive_after_days,
        )

    for report_id in candidates:
        try:
            await report_task_manager.start_archive(report_id)
        except FileQueueFull:
            logger.info("File operation queue is full; remaining reports will be archived later")
            break
        except LookupError:
            continue


async def cleanup_storage_once() -> None:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Project.slug, Report.id).outerjoin(Report, Report.project_id == Project.id)
        )
        expected_reports: dict[str, set[str]] = {}
        for project_slug, report_id in result.all():
            expected_reports.setdefault(project_slug, set())
            if report_id is not None:
                expected_reports[project_slug].add(report_id)

    try:
        temporary_removed, orphans_removed = await cleanup_storage(expected_reports)
    except FileQueueFull:
        logger.info("File operation queue is full; storage cleanup postponed")
        return
    if temporary_removed or orphans_removed:
        logger.info(
            "Storage cleanup removed %d temporary item(s) and %d orphan item(s)",
            temporary_removed,
            orphans_removed,
        )


async def cleanup_loop() -> None:
    logger.info("Cleanup loop started")
    while True:
        async with SessionLocal() as session:
            settings = await get_app_settings(session)
            interval = settings.cleanup_interval_seconds
        for operation in (cleanup_once, archive_old_reports, cleanup_storage_once):
            try:
                await operation()
            except Exception:
                logger.exception("%s failed", operation.__name__)
        await asyncio.sleep(interval)


def expiration_for_project(project: Project, default_retention_days: int):
    retention = project.retention_days
    if retention is None:
        retention = default_retention_days
    return utcnow() + timedelta(days=retention) if retention > 0 else None

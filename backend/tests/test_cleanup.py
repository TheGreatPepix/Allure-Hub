import asyncio
import threading
import uuid
from datetime import timedelta

from sqlalchemy import select

from app import storage
from app.cleanup import archive_old_reports, cleanup_once
from app.database import SessionLocal
from app.file_executor import file_executor
from app.models import Report, ReportStatus
from app.report_tasks import report_task_manager
from app.settings_store import get_app_settings
from app.storage import report_archive_path, report_path
from app.time import utcnow


async def add_report(project, old: bool = False) -> Report:
    report = Report(
        id=str(uuid.uuid4()),
        project_id=project.id,
        status=ReportStatus.READY,
        size_bytes=6,
        archive_size_bytes=10,
        file_count=1,
        created_at=utcnow() - timedelta(days=8) if old else utcnow(),
    )
    async with SessionLocal() as session:
        session.add(report)
        await session.commit()
        await session.refresh(report)
    path = report_path(project.slug, report.id)
    path.mkdir(parents=True)
    (path / "index.html").write_text("report")
    return report


async def test_archive_backlog_waits_for_capacity_and_retries(project_with_token, monkeypatch):
    project, _ = project_with_token
    reports = [await add_report(project, old=True) for _ in range(3)]
    async with SessionLocal() as session:
        settings = await get_app_settings(session)
        settings.archive_after_days = 7
        await session.commit()

    monkeypatch.setattr(file_executor, "_limit", 1)
    original_create = storage._create_archive
    started = threading.Event()
    release = threading.Event()

    def slow_create(*args):
        started.set()
        assert release.wait(5)
        return original_create(*args)

    monkeypatch.setattr(storage, "_create_archive", slow_create)
    await report_task_manager.start_archive(reports[0].id)
    first_task = report_task_manager._tasks[reports[0].id]
    assert await asyncio.to_thread(started.wait, 1)

    await archive_old_reports()

    async with SessionLocal() as session:
        remaining = await session.execute(
            select(Report).where(Report.id.in_([report.id for report in reports[1:]]))
        )
        assert all(report.status == ReportStatus.READY for report in remaining.scalars())

    release.set()
    await first_task
    monkeypatch.setattr(storage, "_create_archive", original_create)

    for _ in range(3):
        await archive_old_reports()
        tasks = list(report_task_manager._tasks.values())
        if tasks:
            await asyncio.gather(*tasks)

    async with SessionLocal() as session:
        result = await session.execute(select(Report))
        assert all(report.status == ReportStatus.ARCHIVED for report in result.scalars())
    for report in reports:
        assert report_archive_path(project.slug, report.id).is_file()
        assert not report_path(project.slug, report.id).exists()


async def test_project_limit_uses_batches_and_keeps_newest(project_with_token):
    project, _ = project_with_token
    async with SessionLocal() as session:
        stored_project = await session.get(type(project), project.id)
        stored_project.max_reports = 2
        await session.commit()
    reports = [await add_report(project) for _ in range(4)]
    async with SessionLocal() as session:
        for position, report in enumerate(reports):
            stored = await session.get(Report, report.id)
            stored.created_at = utcnow() - timedelta(minutes=position)
        await session.commit()

    await cleanup_once()

    async with SessionLocal() as session:
        result = await session.execute(select(Report).order_by(Report.created_at.desc()))
        remaining = list(result.scalars())
        assert [report.id for report in remaining] == [reports[0].id, reports[1].id]

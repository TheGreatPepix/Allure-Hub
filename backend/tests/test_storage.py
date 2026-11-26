import asyncio
import io
import os
import tarfile
import threading
import time
import uuid
import zipfile

import pytest
from fastapi import UploadFile

from app import storage
from app.config import get_settings
from app.database import SessionLocal
from app.file_executor import FileQueueFull, file_executor
from app.settings_store import get_app_settings
from app.storage import (
    StorageError,
    cleanup_storage,
    create_report_archive,
    remove_report_directory,
    report_archive_path,
    report_path,
    restore_report_files,
    store_report,
)


def zip_report() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("allure-report/index.html", "<html><body>Report</body></html>")
        bundle.writestr("allure-report/data/result.json", '{"status":"passed"}')
    return buffer.getvalue()


async def test_upload_archive_restore_roundtrip(project_with_token):
    project, _ = project_with_token
    report_id = str(uuid.uuid4())
    async with SessionLocal() as session:
        settings = await get_app_settings(session)
    upload = UploadFile(filename="report.zip", file=io.BytesIO(zip_report()))

    extracted = await store_report(upload, project.slug, report_id, settings)
    destination = report_path(project.slug, report_id)
    assert extracted.file_count == 2
    assert (destination / "index.html").is_file()
    assert not list(get_settings().temp_dir.glob("upload-*"))

    archive_size = await create_report_archive(project.slug, report_id)
    archive = report_archive_path(project.slug, report_id)
    assert archive.stat().st_size == archive_size
    await remove_report_directory(project.slug, report_id)
    assert not destination.exists()

    restored_size = await restore_report_files(project.slug, report_id)
    assert restored_size == extracted.size_bytes
    assert (destination / "data/result.json").read_text() == '{"status":"passed"}'


async def test_tar_file_limit_stops_extraction(project_with_token):
    project, _ = project_with_token
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as bundle:
        for name in ("index.html", "second.txt"):
            data = name.encode()
            member = tarfile.TarInfo(name)
            member.size = len(data)
            bundle.addfile(member, io.BytesIO(data))
    buffer.seek(0)
    async with SessionLocal() as session:
        settings = await get_app_settings(session)
        settings.max_files_per_report = 1
    report_id = str(uuid.uuid4())

    with pytest.raises(StorageError, match="more than 1 files"):
        await store_report(
            UploadFile(filename="report.tar", file=buffer),
            project.slug,
            report_id,
            settings,
        )
    assert not report_path(project.slug, report_id).exists()


async def test_scheduled_storage_cleanup(project_with_token):
    project, _ = project_with_token
    settings = get_settings()
    stale = settings.temp_dir / "upload-stale"
    stale.write_bytes(b"stale")
    active = settings.temp_dir / "restore-active"
    active.mkdir()
    storage._active_temporary_paths.add(active)
    orphan_id = str(uuid.uuid4())
    orphan = report_path(project.slug, orphan_id)
    orphan.mkdir(parents=True)
    (orphan / "index.html").write_text("orphan")
    old = time.time() - 3 * 24 * 3600
    os.utime(stale, (old, old))
    os.utime(active, (old, old))
    os.utime(orphan, (old, old))

    try:
        temporary_removed, orphans_removed = await cleanup_storage({project.slug: set()})
    finally:
        storage._active_temporary_paths.discard(active)

    assert temporary_removed == 1
    assert orphans_removed == 1
    assert not stale.exists()
    assert active.is_dir()
    assert not orphan.exists()
    active.rmdir()


async def test_file_executor_waits_for_worker_on_cancellation():
    started = threading.Event()
    finished = threading.Event()

    def operation() -> None:
        started.set()
        time.sleep(0.05)
        finished.set()

    task = asyncio.create_task(file_executor.run(operation))
    assert await asyncio.to_thread(started.wait, 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()


async def test_file_executor_rejects_overflow(monkeypatch):
    monkeypatch.setattr(file_executor, "_limit", 1)
    started = threading.Event()
    release = threading.Event()

    def operation() -> None:
        started.set()
        assert release.wait(2)

    task = asyncio.create_task(file_executor.run(operation))
    assert await asyncio.to_thread(started.wait, 1)
    with pytest.raises(FileQueueFull):
        await file_executor.run(lambda: None)
    release.set()
    await task

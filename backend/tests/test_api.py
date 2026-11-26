import io
import tarfile
import uuid
import zipfile

import httpx
from sqlalchemy import text

from app.database import SessionLocal, engine
from app.file_executor import file_executor
from app.main import app
from app.models import Report, ReportStatus
from app.storage import report_archive_path, report_path
from app.time import utcnow


def report_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("index.html", "<html><body>Report</body></html>")
    return buffer.getvalue()


async def test_upload_serve_and_throttle_last_access(project_with_token):
    project, token = project_with_token
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/v1/projects/{project.slug}/reports",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("report.zip", report_zip(), "application/zip")},
        )
        assert response.status_code == 201
        report = response.json()["report"]

        first_view = await client.get(f"/r/{report['id']}/")
        second_view = await client.get(f"/r/{report['id']}/")
        assert first_view.status_code == 200
        assert "← Allure Hub" in first_view.text

    async with SessionLocal() as session:
        stored = await session.get(Report, report["id"])
        assert stored.last_accessed_at is not None
        first_access = stored.last_accessed_at
    assert second_view.status_code == 200
    async with SessionLocal() as session:
        stored = await session.get(Report, report["id"])
        assert stored.last_accessed_at == first_access
    assert report_path(project.slug, report["id"]).is_dir()


async def test_download_is_available_only_for_archived_report(project_with_token):
    project, _ = project_with_token
    report_id = str(uuid.uuid4())
    async with SessionLocal() as session:
        session.add(
            Report(
                id=report_id,
                project_id=project.id,
                status=ReportStatus.READY,
                size_bytes=1,
                archive_size_bytes=1,
                file_count=1,
                created_at=utcnow(),
            )
        )
        await session.commit()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/api/v1/reports/{report_id}/download")
        assert response.status_code == 409

        async with SessionLocal() as session:
            stored = await session.get(Report, report_id)
            stored.status = ReportStatus.ARCHIVED
            await session.commit()

        response = await client.get(f"/api/v1/reports/{report_id}/download")
        assert response.status_code == 404

        archive = report_archive_path(project.slug, report_id)
        archive.parent.mkdir(parents=True, exist_ok=True)
        payload = b"<html><body>Report</body></html>"
        with tarfile.open(archive, "w:gz") as bundle:
            member = tarfile.TarInfo("index.html")
            member.size = len(payload)
            bundle.addfile(member, io.BytesIO(payload))

        response = await client.get(f"/api/v1/reports/{report_id}/download")
        assert response.status_code == 200
        assert response.content == archive.read_bytes()
        assert response.headers["content-type"] == "application/gzip"
        assert f'allure-report-{report_id}.tar.gz' in response.headers["content-disposition"]

        missing = await client.get(f"/api/v1/reports/{uuid.uuid4()}/download")
        assert missing.status_code == 404


async def test_active_report_cannot_be_deleted(project_with_token):
    project, _ = project_with_token
    report_id = str(uuid.uuid4())
    async with SessionLocal() as session:
        session.add(
            Report(
                id=report_id,
                project_id=project.id,
                status=ReportStatus.ARCHIVING,
                size_bytes=1,
                archive_size_bytes=1,
                file_count=1,
                created_at=utcnow(),
            )
        )
        await session.commit()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.delete(
            f"/api/v1/reports/{report_id}",
            headers={"Authorization": "Bearer test-admin-token"},
        )
        assert response.status_code == 409


async def test_existing_database_receives_cleanup_indexes():
    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'ix_reports_%'")
        )
        names = {row[0] for row in result}
    assert {
        "ix_reports_created_at",
        "ix_reports_expires_at",
        "ix_reports_archive_candidates",
    } <= names


async def test_upload_returns_503_when_file_queue_is_full(project_with_token, monkeypatch):
    project, token = project_with_token
    monkeypatch.setattr(file_executor, "_limit", 0)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/v1/projects/{project.slug}/reports",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("report.zip", report_zip(), "application/zip")},
        )
    assert response.status_code == 503

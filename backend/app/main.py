import asyncio
import gzip
import logging
import mimetypes
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from sqlalchemy import select

from app.api import router
from app.cleanup import cleanup_loop
from app.config import get_settings
from app.database import SessionLocal, engine, init_db
from app.file_executor import FileQueueFull, file_executor
from app.models import Project, Report, ReportStatus
from app.notifications import report_notifier
from app.report_tasks import report_task_manager
from app.settings_store import init_app_settings
from app.storage import report_path
from app.time import utcnow

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

logger = logging.getLogger(__name__)
LAST_ACCESS_UPDATE_INTERVAL = timedelta(minutes=15)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    logger.info(
        "Starting Allure Hub (storage=%s, temp=%s)",
        settings.storage_dir,
        settings.temp_dir,
    )
    await asyncio.to_thread(settings.storage_dir.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(settings.temp_dir.mkdir, parents=True, exist_ok=True)
    await init_db()
    logger.info("Database initialized")
    await init_app_settings()
    await report_task_manager.recover()
    cleanup_task = asyncio.create_task(cleanup_loop())
    logger.info("Allure Hub is ready")
    try:
        yield
    finally:
        logger.info("Shutting down Allure Hub")
        cleanup_task.cancel()
        try:
            await report_task_manager.close()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
        finally:
            await file_executor.close()
            await engine.dispose()
        logger.info("Shutdown complete")


app = FastAPI(
    title="Allure Hub",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.include_router(router)


@app.websocket("/ws")
async def report_events(websocket: WebSocket) -> None:
    await report_notifier.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await report_notifier.disconnect(websocket)


def _read_html(path) -> str:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as compressed:
            return compressed.read()
    return path.read_text(encoding="utf-8")


def _with_hub_link(html: str) -> str:
    link = (
        '<a href="/" aria-label="Вернуться в Allure Hub" '
        'style="position:fixed;right:18px;bottom:18px;z-index:99999;'
        "padding:10px 16px;border-radius:8px;background:#5b5bd6;color:#fff;"
        'font:600 14px sans-serif;text-decoration:none;box-shadow:0 4px 16px #0003">'
        "← Allure Hub</a>"
    )
    if "</body>" in html:
        return html.replace("</body>", f"{link}</body>", 1)
    return html + link


def _iter_gzip(path):
    with gzip.open(path, "rb") as compressed:
        while chunk := compressed.read(1024 * 1024):
            yield chunk


def _locate_report_file(
    project_slug: str,
    report_id: str,
    file_path: str,
) -> tuple[Path, Path, bool, bool]:
    root = report_path(project_slug, report_id).resolve()
    requested_file = (root / (file_path or "index.html")).resolve()
    compressed_file = requested_file.with_name(f"{requested_file.name}.gz")
    if not requested_file.is_relative_to(root):
        raise ValueError(file_path)
    return requested_file, compressed_file, requested_file.is_file(), compressed_file.is_file()


@app.get("/r/{report_id}/{file_path:path}", include_in_schema=False)
async def serve_report(report_id: str, request: Request, file_path: str = "") -> Response:
    try:
        uuid.UUID(report_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Отчёт не найден") from error

    async with SessionLocal() as session:
        result = await session.execute(
            select(Report, Project.slug)
            .join(Project, Report.project_id == Project.id)
            .where(Report.id == report_id)
        )
        row = result.one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Отчёт не найден")
        report, project_slug = row
        report_status = ReportStatus(report.status)
        if report_status == ReportStatus.READY and not file_path:
            now = utcnow()
            last_accessed_at = report.last_accessed_at
            if last_accessed_at is not None and last_accessed_at.tzinfo is None:
                last_accessed_at = last_accessed_at.replace(tzinfo=UTC)
            if (
                last_accessed_at is None
                or now - last_accessed_at >= LAST_ACCESS_UPDATE_INTERVAL
            ):
                report.last_accessed_at = now
                await session.commit()

    if report_status in (ReportStatus.ARCHIVED, ReportStatus.RESTORING) and not file_path:
        if report_status == ReportStatus.ARCHIVED:
            try:
                await report_task_manager.start_restore(report_id)
            except FileQueueFull as error:
                raise HTTPException(
                    status_code=503,
                    detail="Очередь восстановления заполнена. Попробуйте позже.",
                ) from error
        return HTMLResponse(
            """<!doctype html><html lang="ru"><head><meta charset="utf-8">
            <meta http-equiv="refresh" content="2"><title>Восстановление отчёта</title></head>
            <body style="font-family:sans-serif;display:grid;place-items:center;min-height:100vh">
            <div><h2>Отчёт распаковывается…</h2><p>Страница обновится автоматически.</p>
            <a href="/">← Вернуться в Allure Hub</a></div></body></html>""",
            status_code=202,
        )

    try:
        requested_file, compressed_file, file_exists, compressed_exists = await asyncio.to_thread(
            _locate_report_file,
            project_slug,
            report_id,
            file_path,
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Файл не найден") from error

    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-cache"
        if requested_file.name == "index.html"
        else "public, max-age=3600",
    }
    if file_exists:
        if requested_file.name == "index.html":
            html = await asyncio.to_thread(_read_html, requested_file)
            return HTMLResponse(_with_hub_link(html), headers=headers)
        return FileResponse(requested_file, headers=headers)
    if not compressed_exists:
        raise HTTPException(status_code=404, detail="Файл не найден")

    media_type = mimetypes.guess_type(requested_file.name)[0] or "application/octet-stream"
    headers["Vary"] = "Accept-Encoding"
    if requested_file.name == "index.html":
        html = await asyncio.to_thread(_read_html, compressed_file)
        return HTMLResponse(_with_hub_link(html), headers=headers)
    if "gzip" in request.headers.get("Accept-Encoding", "").lower():
        headers["Content-Encoding"] = "gzip"
        return FileResponse(compressed_file, media_type=media_type, headers=headers)
    return StreamingResponse(_iter_gzip(compressed_file), media_type=media_type, headers=headers)

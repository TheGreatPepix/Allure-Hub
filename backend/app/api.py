import asyncio
import hmac
import logging
import uuid
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cleanup import ReportBusy, delete_report, enforce_project_limit, expiration_for_project
from app.config import get_settings
from app.database import get_session
from app.file_executor import FileQueueFull
from app.models import AppSettings, Project, Report, ReportStatus
from app.rate_limit import archive_rate_limiter
from app.report_tasks import report_task_manager
from app.schemas import (
    MetaOut,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    ProjectWithToken,
    ReportList,
    ReportOut,
    ReportStatusResponse,
    SettingsUpdate,
    StatsOut,
    UploadResponse,
)
from app.security import bearer, hash_token, new_project_token, require_admin
from app.settings_store import get_app_settings
from app.storage import (
    StorageError,
    UploadTooLarge,
    remove_project,
    report_archive_path,
    store_report,
)

router = APIRouter(prefix="/api/v1")
admin_router = APIRouter(dependencies=[Depends(require_admin)])
Session = Annotated[AsyncSession, Depends(get_session)]

logger = logging.getLogger(__name__)
ReportSortField = Literal[
    "title",
    "status",
    "project_slug",
    "branch",
    "created_at",
    "expires_at",
    "size_bytes",
]


def report_out(report: Report, project_slug: str) -> ReportOut:
    return ReportOut(
        id=report.id,
        project_slug=project_slug,
        title=report.title,
        branch=report.branch,
        commit_sha=report.commit_sha,
        pipeline_id=report.pipeline_id,
        pipeline_url=report.pipeline_url,
        status=report.status,
        size_bytes=report.size_bytes,
        archive_size_bytes=report.archive_size_bytes,
        file_count=report.file_count,
        created_at=report.created_at,
        last_accessed_at=report.last_accessed_at,
        expires_at=report.expires_at,
        restore_error=report.restore_error,
        url=f"/r/{report.id}/",
    )


async def get_project(session: AsyncSession, slug: str) -> Project:
    result = await session.execute(select(Project).where(Project.slug == slug))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Проект не найден")
    return project


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@admin_router.get("/session")
async def admin_session() -> dict[str, str]:
    return {"status": "ok"}


def meta_out(settings: AppSettings) -> MetaOut:
    return MetaOut(
        version="0.1.0",
        default_retention_days=settings.default_retention_days,
        archive_after_days=settings.archive_after_days,
        max_reports_per_project=settings.max_reports_per_project,
        max_upload_size=settings.max_upload_size,
        max_extracted_size=settings.max_extracted_size,
        max_files_per_report=settings.max_files_per_report,
        cleanup_interval_seconds=settings.cleanup_interval_seconds,
    )


@router.get("/meta", response_model=MetaOut)
async def meta(session: Session) -> MetaOut:
    return meta_out(await get_app_settings(session))


@admin_router.patch("/meta", response_model=MetaOut)
async def update_meta(payload: SettingsUpdate, session: Session) -> MetaOut:
    settings = await get_app_settings(session)
    for key, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(settings, key, value)
    await session.commit()
    await session.refresh(settings)
    return meta_out(settings)


@router.get("/stats", response_model=StatsOut)
async def stats(session: Session) -> StatsOut:
    projects = await session.scalar(select(func.count(Project.id)))
    reports, size = (
        await session.execute(
            select(func.count(Report.id), func.coalesce(func.sum(Report.size_bytes), 0))
        )
    ).one()
    return StatsOut(projects=projects or 0, reports=reports or 0, size_bytes=size or 0)


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(session: Session) -> list[ProjectOut]:
    result = await session.execute(
        select(
            Project,
            func.count(Report.id).label("report_count"),
            func.coalesce(func.sum(Report.size_bytes), 0).label("size_bytes"),
            func.max(Report.created_at).label("latest_report_at"),
        )
        .outerjoin(Report, Report.project_id == Project.id)
        .group_by(Project.id)
        .order_by(Project.name)
    )
    return [
        ProjectOut(
            **{
                key: getattr(project, key)
                for key in ("id", "name", "slug", "retention_days", "max_reports", "created_at")
            },
            report_count=count,
            size_bytes=size,
            latest_report_at=latest,
        )
        for project, count, size, latest in result.all()
    ]


@admin_router.post(
    "/projects", response_model=ProjectWithToken, status_code=status.HTTP_201_CREATED
)
async def create_project(payload: ProjectCreate, session: Session) -> ProjectWithToken:
    token = new_project_token()
    project = Project(
        name=payload.name.strip(),
        slug=payload.slug,
        token_hash=hash_token(token),
        retention_days=payload.retention_days,
        max_reports=payload.max_reports,
    )
    session.add(project)
    try:
        await session.commit()
    except Exception as error:
        await session.rollback()
        if "unique" in str(error).lower():
            raise HTTPException(status_code=409, detail="Такой slug уже занят") from error
        raise
    await session.refresh(project)
    return ProjectWithToken(project=ProjectOut.model_validate(project), token=token)


@admin_router.patch("/projects/{slug}", response_model=ProjectOut)
async def update_project(slug: str, payload: ProjectUpdate, session: Session) -> ProjectOut:
    project = await get_project(session, slug)
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(project, key, value.strip() if key == "name" and value else value)
    await session.commit()
    await session.refresh(project)
    return ProjectOut.model_validate(project)


@admin_router.post("/projects/{slug}/token", response_model=ProjectWithToken)
async def rotate_token(slug: str, session: Session) -> ProjectWithToken:
    project = await get_project(session, slug)
    token = new_project_token()
    project.token_hash = hash_token(token)
    await session.commit()
    return ProjectWithToken(project=ProjectOut.model_validate(project), token=token)


@admin_router.delete("/projects/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(slug: str, session: Session) -> None:
    async with report_task_manager.synchronized():
        project = await get_project(session, slug)
        active_reports = await session.scalar(
            select(func.count(Report.id)).where(
                Report.project_id == project.id,
                Report.status.in_([ReportStatus.ARCHIVING, ReportStatus.RESTORING]),
            )
        )
        if active_reports:
            raise HTTPException(
                status_code=409,
                detail="Дождитесь завершения архивации и восстановления отчётов проекта",
            )
        await session.delete(project)
        await session.commit()
    try:
        await remove_project(slug)
    except (OSError, FileQueueFull):
        logger.exception(
            "Failed to remove files for deleted project %s; reconciliation will retry",
            slug,
        )


@router.post(
    "/projects/{slug}/reports",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_report(
    slug: str,
    request: Request,
    session: Session,
    file: Annotated[UploadFile, File()],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    title: Annotated[str | None, Form(max_length=200)] = None,
    branch: Annotated[str | None, Form(max_length=255)] = None,
    commit_sha: Annotated[str | None, Form(max_length=64)] = None,
    pipeline_id: Annotated[str | None, Form(max_length=100)] = None,
    pipeline_url: Annotated[str | None, Form(max_length=2000)] = None,
) -> UploadResponse:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Укажите токен проекта")
    project = await get_project(session, slug)
    valid_project_token = hmac.compare_digest(
        hash_token(credentials.credentials), project.token_hash
    )
    valid_admin_token = hmac.compare_digest(credentials.credentials, get_settings().admin_token)
    if not valid_project_token and not valid_admin_token:
        raise HTTPException(status_code=401, detail="Недействительный токен загрузки")

    report_id = str(uuid.uuid4())
    app_settings = await get_app_settings(session)
    try:
        extracted = await store_report(file, slug, report_id, app_settings)
    except FileQueueFull as error:
        raise HTTPException(
            status_code=503,
            detail="Очередь обработки отчётов заполнена. Попробуйте позже.",
        ) from error
    except UploadTooLarge as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    report = Report(
        id=report_id,
        project_id=project.id,
        title=title,
        branch=branch,
        commit_sha=commit_sha,
        pipeline_id=pipeline_id,
        pipeline_url=pipeline_url,
        size_bytes=extracted.size_bytes,
        archive_size_bytes=extracted.archive_size_bytes,
        file_count=extracted.file_count,
        expires_at=expiration_for_project(project, app_settings.default_retention_days),
    )
    session.add(report)
    try:
        await session.commit()
        await session.refresh(report)
    except Exception:
        await session.rollback()
        from app.storage import remove_report

        try:
            await remove_report(slug, report_id)
        except (OSError, FileQueueFull):
            logger.exception(
                "Failed to roll back files for report %s; reconciliation will retry",
                report_id,
            )
        raise

    await enforce_project_limit(session, project)
    logger.info(
        "Uploaded report %s to project %s (%d files, %d bytes)",
        report_id,
        slug,
        extracted.file_count,
        extracted.size_bytes,
    )
    settings = get_settings()
    base_url = settings.public_url.rstrip("/") or str(request.base_url).rstrip("/")
    return UploadResponse(report=report_out(report, slug), url=f"{base_url}/r/{report.id}/")


@router.get("/reports", response_model=ReportList)
async def list_reports(
    session: Session,
    project: str | None = None,
    branch: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort_by: Annotated[ReportSortField, Query()] = "created_at",
    sort_order: Annotated[Literal["asc", "desc"], Query()] = "desc",
) -> ReportList:
    filters = []
    if project:
        filters.append(Project.slug == project)
    if branch:
        filters.append(Report.branch == branch)

    sort_columns = {
        "title": func.coalesce(Report.title, Report.pipeline_id, Report.id),
        "status": Report.status,
        "project_slug": Project.slug,
        "branch": Report.branch,
        "created_at": Report.created_at,
        "expires_at": Report.expires_at,
        "size_bytes": Report.size_bytes,
    }
    sort_column = sort_columns[sort_by]
    order = sort_column.asc() if sort_order == "asc" else sort_column.desc()

    total = await session.scalar(
        select(func.count(Report.id)).join(Project, Report.project_id == Project.id).where(*filters)
    )
    result = await session.execute(
        select(Report, Project.slug)
        .join(Project, Report.project_id == Project.id)
        .where(*filters)
        .order_by(order, Report.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return ReportList(
        items=[report_out(report, slug) for report, slug in result.all()],
        total=total or 0,
        page=page,
        page_size=page_size,
    )


@router.get("/reports/{report_id}", response_model=ReportOut)
async def get_report(report_id: str, session: Session) -> ReportOut:
    result = await session.execute(
        select(Report, Project.slug)
        .join(Project, Report.project_id == Project.id)
        .where(Report.id == report_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    report, project_slug = row
    return report_out(report, project_slug)


@router.get("/reports/{report_id}/download", response_class=FileResponse)
async def download_report(report_id: str, session: Session) -> FileResponse:
    result = await session.execute(
        select(Report, Project.slug)
        .join(Project, Report.project_id == Project.id)
        .where(Report.id == report_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    report, project_slug = row
    if ReportStatus(report.status) != ReportStatus.ARCHIVED:
        raise HTTPException(
            status_code=409,
            detail="Скачивание доступно только для заархивированного отчёта",
        )
    archive = report_archive_path(project_slug, report_id)
    if not await asyncio.to_thread(archive.is_file):
        raise HTTPException(status_code=404, detail="Архив отчёта не найден")
    return FileResponse(
        archive,
        media_type="application/gzip",
        filename=f"allure-report-{report_id}.tar.gz",
    )


def client_ip(request: Request) -> str:
    if request.client is not None:
        return request.client.host
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return "unknown"


@router.post(
    "/reports/{report_id}/archive",
    response_model=ReportStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def archive_report(report_id: str, request: Request) -> ReportStatusResponse:
    ip = client_ip(request)
    if not archive_rate_limiter.allow(ip):
        logger.warning("Archive rate limit exceeded for IP %s", ip)
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов архивации (не более 10 в час). Попробуйте позже.",
        )
    try:
        report_status = await report_task_manager.start_archive(report_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail="Отчёт не найден") from error
    except FileQueueFull as error:
        raise HTTPException(
            status_code=503,
            detail="Очередь архивации заполнена. Попробуйте позже.",
        ) from error
    return ReportStatusResponse(
        report_id=report_id,
        status=report_status,
        url=f"/r/{report_id}/",
    )


@router.post(
    "/reports/{report_id}/restore",
    response_model=ReportStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def restore_report(report_id: str) -> ReportStatusResponse:
    try:
        report_status = await report_task_manager.start_restore(report_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail="Отчёт не найден") from error
    except FileQueueFull as error:
        raise HTTPException(
            status_code=503,
            detail="Очередь восстановления заполнена. Попробуйте позже.",
        ) from error
    return ReportStatusResponse(
        report_id=report_id,
        status=report_status,
        url=f"/r/{report_id}/",
    )


@admin_router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_report_endpoint(report_id: str, session: Session) -> None:
    result = await session.execute(
        select(Report, Project.slug)
        .join(Project, Report.project_id == Project.id)
        .where(Report.id == report_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    report, project_slug = row
    try:
        await delete_report(session, report, project_slug)
    except ReportBusy as error:
        raise HTTPException(
            status_code=409,
            detail="Дождитесь завершения архивации или восстановления отчёта",
        ) from error


router.include_router(admin_router)

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import ReportStatus


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$",
    )
    retention_days: int | None = Field(default=None, ge=0, le=3650)
    max_reports: int | None = Field(default=None, ge=0, le=100_000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    retention_days: int | None = Field(default=None, ge=0, le=3650)
    max_reports: int | None = Field(default=None, ge=0, le=100_000)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    slug: str
    retention_days: int | None
    max_reports: int | None
    created_at: datetime
    report_count: int = 0
    size_bytes: int = 0
    latest_report_at: datetime | None = None


class ProjectWithToken(BaseModel):
    project: ProjectOut
    token: str


class ReportOut(BaseModel):
    id: str
    project_slug: str
    title: str | None
    branch: str | None
    commit_sha: str | None
    pipeline_id: str | None
    pipeline_url: str | None
    status: ReportStatus
    size_bytes: int
    archive_size_bytes: int
    file_count: int
    created_at: datetime
    last_accessed_at: datetime | None
    expires_at: datetime | None
    restore_error: str | None
    url: str


class ReportList(BaseModel):
    items: list[ReportOut]
    total: int
    page: int
    page_size: int


class UploadResponse(BaseModel):
    report: ReportOut
    url: str


class ReportStatusResponse(BaseModel):
    report_id: str
    status: ReportStatus
    url: str


class StatsOut(BaseModel):
    projects: int
    reports: int
    size_bytes: int


class SettingsUpdate(BaseModel):
    default_retention_days: int | None = Field(default=None, ge=0, le=3650)
    archive_after_days: int | None = Field(default=None, ge=0, le=3650)
    max_reports_per_project: int | None = Field(default=None, ge=0, le=100_000)
    max_upload_size: int | None = Field(default=None, gt=0)
    max_extracted_size: int | None = Field(default=None, gt=0)
    max_files_per_report: int | None = Field(default=None, gt=0)
    cleanup_interval_seconds: int | None = Field(default=None, ge=60)


class MetaOut(BaseModel):
    version: str
    default_retention_days: int
    archive_after_days: int
    max_reports_per_project: int
    max_upload_size: int
    max_extracted_size: int
    max_files_per_report: int
    cleanup_interval_seconds: int

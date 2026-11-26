import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, column, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.time import utcnow


class Base(DeclarativeBase):
    pass


class ReportStatus(StrEnum):
    READY = "ready"
    ARCHIVING = "archiving"
    ARCHIVED = "archived"
    RESTORING = "restoring"


class AppSettings(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    default_retention_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    archive_after_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    max_reports_per_project: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    max_upload_size: Mapped[int] = mapped_column(Integer, default=2 * 1024**3, nullable=False)
    max_extracted_size: Mapped[int] = mapped_column(Integer, default=4 * 1024**3, nullable=False)
    max_files_per_report: Mapped[int] = mapped_column(Integer, default=20_000, nullable=False)
    cleanup_interval_seconds: Mapped[int] = mapped_column(Integer, default=3600, nullable=False)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_reports: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    reports: Mapped[list["Report"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
    )


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        Index("ix_reports_project_created", "project_id", "created_at"),
        Index("ix_reports_branch", "branch"),
        Index("ix_reports_created_at", "created_at"),
        Index("ix_reports_expires_at", "expires_at"),
        Index(
            "ix_reports_archive_candidates",
            "status",
            func.coalesce(column("last_accessed_at"), column("created_at")),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pipeline_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pipeline_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=ReportStatus.READY, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    archive_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_accessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    restore_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped[Project] = relationship(back_populates="reports")

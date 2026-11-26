from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.models import Base

settings = get_settings()

if settings.database_url.startswith("sqlite"):
    from pathlib import Path

    database_path = make_url(settings.database_url).database
    if database_path and database_path != ":memory:":
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)

engine = create_async_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine.sync_engine, "connect")
    def configure_sqlite(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


async def init_db() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if settings.database_url.startswith("sqlite"):
            columns = {
                row[1] for row in await connection.execute(text("PRAGMA table_info(reports)"))
            }
            migrations = {
                "status": (
                    "ALTER TABLE reports ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'ready'"
                ),
                "last_accessed_at": "ALTER TABLE reports ADD COLUMN last_accessed_at DATETIME",
                "restore_error": "ALTER TABLE reports ADD COLUMN restore_error TEXT",
            }
            for column, statement in migrations.items():
                if column not in columns:
                    await connection.execute(text(statement))
            indexes = {
                "ix_reports_created_at": "CREATE INDEX IF NOT EXISTS ix_reports_created_at "
                "ON reports (created_at)",
                "ix_reports_expires_at": "CREATE INDEX IF NOT EXISTS ix_reports_expires_at "
                "ON reports (expires_at)",
                "ix_reports_archive_candidates": (
                    "CREATE INDEX IF NOT EXISTS ix_reports_archive_candidates "
                    "ON reports (status, COALESCE(last_accessed_at, created_at))"
                ),
            }
            for statement in indexes.values():
                await connection.execute(text(statement))


async def get_session():
    async with SessionLocal() as session:
        yield session

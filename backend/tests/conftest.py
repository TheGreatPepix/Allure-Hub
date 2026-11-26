import os
import tempfile
from pathlib import Path

import pytest

_RUNTIME = tempfile.TemporaryDirectory(prefix="allure-hub-tests-")
_ROOT = Path(_RUNTIME.name)
os.environ["ALLURE_HUB_DATABASE_URL"] = f"sqlite+aiosqlite:///{(_ROOT / 'test.db').as_posix()}"
os.environ["ALLURE_HUB_STORAGE_DIR"] = str(_ROOT / "storage")
os.environ["ALLURE_HUB_ADMIN_TOKEN"] = "test-admin-token"
os.environ["ALLURE_HUB_FILE_WORKERS"] = "2"
os.environ["ALLURE_HUB_FILE_QUEUE_SIZE"] = "8"

from app.config import get_settings
from app.database import SessionLocal, engine, init_db
from app.file_executor import file_executor
from app.models import Project
from app.report_tasks import report_task_manager
from app.security import hash_token
from app.settings_store import init_app_settings


@pytest.fixture(scope="session", autouse=True)
async def initialize_application():
    settings = get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    await init_db()
    await init_app_settings()
    yield
    await report_task_manager.close()
    await file_executor.close()
    await engine.dispose()
    _RUNTIME.cleanup()


@pytest.fixture(autouse=True)
async def clean_database():
    async with engine.begin() as connection:
        await connection.exec_driver_sql("DELETE FROM reports")
        await connection.exec_driver_sql("DELETE FROM projects")
        await connection.exec_driver_sql("DELETE FROM app_settings")
    await init_app_settings()
    yield
    await report_task_manager.close()


@pytest.fixture
async def project_with_token():
    token = "project-test-token"
    async with SessionLocal() as session:
        project = Project(
            name="Test project",
            slug="test-project",
            token_hash=hash_token(token),
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)
        return project, token

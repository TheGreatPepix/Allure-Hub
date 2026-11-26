from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.models import AppSettings


async def get_app_settings(session: AsyncSession) -> AppSettings:
    settings = await session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
        await session.commit()
        await session.refresh(settings)
    return settings


async def init_app_settings() -> None:
    async with SessionLocal() as session:
        await get_app_settings(session)

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Setting
from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_worker_auth)],
)


class SettingSchema(BaseModel):
    key: str
    value: str


class SettingValueSchema(BaseModel):
    value: str


@router.get("", response_model=dict[str, str])
async def get_all_settings(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    result = await db.execute(select(Setting))
    return {item.key: item.value for item in result.scalars().all()}


@router.get("/{key}", response_model=SettingSchema)
async def get_setting(key: str, db: AsyncSession = Depends(get_db)) -> SettingSchema:
    setting = await db.get(Setting, key)
    if setting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Setting '{key}' not found",
        )
    return SettingSchema(key=setting.key, value=setting.value)


@router.post("", response_model=SettingSchema)
async def save_setting(
    body: SettingSchema,
    db: AsyncSession = Depends(get_db),
) -> SettingSchema:
    setting = await db.get(Setting, body.key)
    if setting is None:
        setting = Setting(key=body.key, value=body.value)
        db.add(setting)
    else:
        setting.value = body.value

    await db.commit()
    await db.refresh(setting)
    return SettingSchema(key=setting.key, value=setting.value)


@router.put("/{key}", response_model=SettingSchema)
async def upsert_setting(
    key: str,
    body: SettingValueSchema,
    db: AsyncSession = Depends(get_db),
) -> SettingSchema:
    return await save_setting(SettingSchema(key=key, value=body.value), db)

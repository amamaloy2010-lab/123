from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import License

router = APIRouter(prefix="/api/license", tags=["license"])


class LicenseCheckResponse(BaseModel):
    active: bool
    expires_at: str | None = None
    message: str


class LicenseActivateRequest(BaseModel):
    worker_key: str
    days: int = 30
    user_telegram_id: int | None = None


class LicenseActivateResponse(BaseModel):
    active: bool
    worker_key: str
    expires_at: str
    message: str


@router.get("/check", response_model=LicenseCheckResponse)
async def check_license(
    worker_key: str | None = Query(default=None),
    telegram_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> LicenseCheckResponse:
    if not settings.billing_enabled:
        return LicenseCheckResponse(
            active=True,
            expires_at="2099-12-31T23:59:59",
            message="Free mode",
        )

    stmt = None
    if worker_key:
        stmt = select(License).where(License.worker_key == worker_key.strip())
    elif telegram_id is not None:
        stmt = select(License).where(License.user_telegram_id == telegram_id)

    if stmt is None:
        return LicenseCheckResponse(active=False, message="Subscription expired")

    result = await db.execute(stmt)
    lic = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if lic is None or not lic.is_active:
        return LicenseCheckResponse(active=False, message="Subscription expired")

    expires_at = lic.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= now:
        return LicenseCheckResponse(active=False, message="Subscription expired")

    return LicenseCheckResponse(
        active=True,
        expires_at=expires_at.isoformat(),
        message="Active",
    )


@router.post("/activate", response_model=LicenseActivateResponse)
async def activate_license(
    body: LicenseActivateRequest,
    db: AsyncSession = Depends(get_db),
) -> LicenseActivateResponse:
    key = body.worker_key.strip()
    now = datetime.now(timezone.utc)

    result = await db.execute(select(License).where(License.worker_key == key))
    lic = result.scalar_one_or_none()

    if lic is None:
        new_expires = now + timedelta(days=body.days)
        lic = License(
            worker_key=key,
            user_telegram_id=body.user_telegram_id,
            expires_at=new_expires,
            is_active=True,
        )
        db.add(lic)
    else:
        current_exp = lic.expires_at
        if current_exp.tzinfo is None:
            current_exp = current_exp.replace(tzinfo=timezone.utc)
        base_time = current_exp if (lic.is_active and current_exp > now) else now
        lic.expires_at = base_time + timedelta(days=body.days)
        lic.is_active = True
        if body.user_telegram_id is not None:
            lic.user_telegram_id = body.user_telegram_id

    await db.commit()
    await db.refresh(lic)

    return LicenseActivateResponse(
        active=True,
        worker_key=lic.worker_key,
        expires_at=lic.expires_at.isoformat(),
        message="Activated",
    )

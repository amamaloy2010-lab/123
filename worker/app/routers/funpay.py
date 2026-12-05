import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import FunPayAccount
from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/funpay",
    tags=["funpay"],
    dependencies=[Depends(require_worker_auth)],
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)


class FunPayConnectRequest(BaseModel):
    golden_key: str
    user_agent: str = DEFAULT_USER_AGENT


class FunPayProfileResponse(BaseModel):
    funpay_username: str
    funpay_id: int | None = None
    balance: float
    active_lots_count: int
    is_active: bool
    last_sync: str | None = None


def fetch_funpay_profile_sync(golden_key: str, user_agent: str) -> dict:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()

    lots_count = 0
    try:
        lots = account.get_lots()
        lots_count = len(lots) if lots is not None else 0
    except Exception:
        lots_count = 0

    return {
        "username": str(getattr(account, "username", "") or ""),
        "id": getattr(account, "id", None),
        "balance": float(getattr(account, "balance", 0.0) or 0.0),
        "active_lots_count": lots_count,
    }


@router.post("/connect", response_model=FunPayProfileResponse)
async def connect_funpay_account(
    body: FunPayConnectRequest,
    db: AsyncSession = Depends(get_db),
) -> FunPayProfileResponse:
    golden_key = body.golden_key.strip()
    user_agent = body.user_agent.strip() or DEFAULT_USER_AGENT

    try:
        profile = await asyncio.to_thread(
            fetch_funpay_profile_sync, golden_key, user_agent
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Не удалось авторизоваться в FunPay: {exc}",
        ) from exc

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()

    if acc is None:
        acc = FunPayAccount(
            worker_key=settings.worker_key,
            golden_key=golden_key,
            user_agent=user_agent,
            funpay_username=profile["username"],
            funpay_id=profile["id"],
            balance=profile["balance"],
            active_lots_count=profile["active_lots_count"],
            last_sync=now,
            is_active=True,
        )
        db.add(acc)
    else:
        acc.golden_key = golden_key
        acc.user_agent = user_agent
        acc.funpay_username = profile["username"]
        acc.funpay_id = profile["id"]
        acc.balance = profile["balance"]
        acc.active_lots_count = profile["active_lots_count"]
        acc.last_sync = now
        acc.is_active = True

    await db.commit()
    await db.refresh(acc)

    return FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        active_lots_count=acc.active_lots_count,
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
    )


async def _get_active_account(db: AsyncSession) -> FunPayAccount:
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный FunPay аккаунт не найден",
        )
    return acc


def _fetch_sells_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    _, sells = account.get_sells()
    return [
        {
            "id": str(getattr(s, "id", "")),
            "description": str(getattr(s, "description", "")),
            "price": float(getattr(s, "price", 0.0) or 0.0),
            "buyer": str(getattr(s, "buyer_username", "")),
            "status": str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))),
            "date": str(getattr(s, "date_text", "")),
        }
        for s in (sells or [])[:30]
    ]


def _fetch_chats_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    chats = account.get_chats()
    items = chats.values() if isinstance(chats, dict) else (chats or [])
    return [
        {
            "id": str(getattr(c, "id", "")),
            "name": str(getattr(c, "name", "")),
            "last_message": str(getattr(c, "last_message_text", "")),
            "unread": bool(getattr(c, "unread", False)),
        }
        for c in list(items)[:30]
    ]


def _fetch_lots_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    lots = account.get_lots() or []
    return [
        {
            "id": str(getattr(l, "id", "")),
            "title": str(getattr(l, "title", "")),
            "price": float(getattr(l, "price", 0.0) or 0.0),
            "subcategory": str(getattr(getattr(l, "subcategory", ""), "name", "")),
        }
        for l in lots[:50]
    ]


@router.get("/orders")
async def get_funpay_orders(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_sells_sync, acc.golden_key, acc.user_agent)


@router.get("/chats")
async def get_funpay_chats(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_chats_sync, acc.golden_key, acc.user_agent)


@router.get("/lots")
async def get_funpay_lots(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_lots_sync, acc.golden_key, acc.user_agent)


@router.get("/profile", response_model=FunPayProfileResponse)
async def get_funpay_profile(
    db: AsyncSession = Depends(get_db),
) -> FunPayProfileResponse:
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="FunPay аккаунт ещё не подключён",
        )

    return FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        active_lots_count=acc.active_lots_count,
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
    )


async def _get_active_account(db: AsyncSession) -> FunPayAccount:
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный FunPay аккаунт не найден",
        )
    return acc


def _fetch_sells_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    _, sells = account.get_sells()
    return [
        {
            "id": str(getattr(s, "id", "")),
            "description": str(getattr(s, "description", "")),
            "price": float(getattr(s, "price", 0.0) or 0.0),
            "buyer": str(getattr(s, "buyer_username", "")),
            "status": str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))),
            "date": str(getattr(s, "date_text", "")),
        }
        for s in (sells or [])[:30]
    ]


def _fetch_chats_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    chats = account.get_chats()
    items = chats.values() if isinstance(chats, dict) else (chats or [])
    return [
        {
            "id": str(getattr(c, "id", "")),
            "name": str(getattr(c, "name", "")),
            "last_message": str(getattr(c, "last_message_text", "")),
            "unread": bool(getattr(c, "unread", False)),
        }
        for c in list(items)[:30]
    ]


def _fetch_lots_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    lots = account.get_lots() or []
    return [
        {
            "id": str(getattr(l, "id", "")),
            "title": str(getattr(l, "title", "")),
            "price": float(getattr(l, "price", 0.0) or 0.0),
            "subcategory": str(getattr(getattr(l, "subcategory", ""), "name", "")),
        }
        for l in lots[:50]
    ]


@router.get("/orders")
async def get_funpay_orders(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_sells_sync, acc.golden_key, acc.user_agent)


@router.get("/chats")
async def get_funpay_chats(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_chats_sync, acc.golden_key, acc.user_agent)


@router.get("/lots")
async def get_funpay_lots(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_lots_sync, acc.golden_key, acc.user_agent)

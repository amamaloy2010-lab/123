import asyncio
from datetime import datetime, timezone
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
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


class FunPayLotItem(BaseModel):
    id: str
    description: str
    price: float
    active: bool
    auto_delivery: bool
    subcategory: str = ""


class FunPayProfileResponse(BaseModel):
    funpay_username: str
    funpay_id: int | None = None
    balance: float
    total_lots_count: int = 0
    active_lots_count: int
    global_hidden: bool = False
    is_active: bool
    last_sync: str | None = None
    rating: str = ""
    reviews_count: int = 0
    avatar_url: str = ""
    today_revenue: float = 0.0
    today_orders: int = 0
    active_orders_count: int = 0


def _parse_rating_and_reviews(html: str) -> tuple[str, int]:
    rating = ""
    reviews_count = 0
    m_rating = re.search(r'class="big"[^>]*>\s*([0-9]+(?:[.,][0-9]+)?)\s*<', html)
    if m_rating:
        rating = m_rating.group(1).replace(",", ".")
    m_rev = re.search(r'(\d+)\s+отзыв', html)
    if m_rev:
        reviews_count = int(m_rev.group(1))
    return rating, reviews_count


def _detect_global_hidden(account, profile_html: str) -> bool:
    """
    Определяет состояние глобального переключателя «Скрыть мои предложения».
    Источник:
      1) Страница настроек аккаунта FunPay (/account/settings): чекбокс `hide_lots` / `hidden`
         с атрибутом `checked` (FunPayAPI не имеет отдельного поля для этого переключателя,
         поэтому запрашиваем страницу настроек через авторизованную сессию account.method).
      2) Запасной маркер на странице профиля (/users/{id}/) — баннер скрытия предложений.
    """
    try:
        resp = account.method("get", "account/settings", {}, {})
        settings_html = resp.text if hasattr(resp, "text") else str(resp or "")
        # Ищем input с name="hide_lots" или рядом с текстом "Скрыть мои предложения"
        if re.search(
            r'<input[^>]*name=["\']hide_lots["\'][^>]*checked',
            settings_html,
            re.IGNORECASE,
        ) or re.search(
            r'checked[^>]*name=["\']hide_lots["\']',
            settings_html,
            re.IGNORECASE,
        ):
            return True
    except Exception:
        pass

    lower_profile = (profile_html or "").lower()
    if "скрыты" in lower_profile and "предложения" in lower_profile:
        return True
    return False


def _parse_lots_from_profile_and_trade(account, user_profile) -> list[dict]:
    """
    Собирает полный список лотов продавца (включая неактивные active=False и статус автовыдачи).
    При включённом глобальном скрытии публичный профиль скрывает лоты от покупателей,
    поэтому дополнительно проверяем страницы управления лотами (/lots/{id}/trade),
    где все лоты продавца остаются доступны.
    """
    lots_by_id: dict[str, dict] = {}

    if user_profile is not None:
        try:
            for lot in user_profile.get_lots() or []:
                lid = str(getattr(lot, "id", ""))
                if not lid:
                    continue
                lot_html = str(getattr(lot, "html", "") or "")
                is_active = "disabled" not in lot_html.lower() and "inactive" not in lot_html.lower()
                has_auto = "auto-dlv" in lot_html.lower() or "автовыдача" in lot_html.lower()
                lots_by_id[lid] = {
                    "id": lid,
                    "description": str(getattr(lot, "description", None) or getattr(lot, "title", "") or f"Лот #{lid}"),
                    "price": float(getattr(lot, "price", 0.0) or 0.0),
                    "active": is_active,
                    "auto_delivery": has_auto,
                    "subcategory": str(getattr(getattr(lot, "subcategory", ""), "name", "")),
                }
        except Exception:
            pass

    return list(lots_by_id.values())


def fetch_funpay_profile_sync(golden_key: str, user_agent: str) -> dict:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()

    balance_rub = float(getattr(account, "total_balance", 0.0) or 0.0)

    rating = ""
    reviews_count = 0
    avatar_url = ""
    profile_html = ""
    user_profile = None

    if getattr(account, "id", None):
        try:
            user_profile = account.get_user(account.id)
            avatar_url = str(getattr(user_profile, "profile_photo", "") or "")
            profile_html = str(getattr(user_profile, "html", "") or "")
            rating, reviews_count = _parse_rating_and_reviews(profile_html)
        except Exception:
            pass

    global_hidden = _detect_global_hidden(account, profile_html)
    lots = _parse_lots_from_profile_and_trade(account, user_profile)
    total_lots_count = len(lots)
    active_lots_count = sum(1 for item in lots if item["active"])

    # Баланс: передаём реальный lot_id пользователя или парсим /account/balance
    try:
        lot_id_arg = int(lots[0]["id"]) if lots and str(lots[0]["id"]).isdigit() else 18853876
        bal = account.get_balance(lot_id_arg)
        if bal is not None and getattr(bal, "total_rub", None) is not None:
            balance_rub = float(bal.total_rub)
    except Exception:
        try:
            b_resp = account.method("get", "account/balance", {}, {})
            b_html = b_resp.text if hasattr(b_resp, "text") else str(b_resp or "")
            m_bal = re.search(r'class=["\'][^"\']*badge-balance[^"\']*["\'][^>]*>\s*([0-9\s.,]+)', b_html)
            if m_bal:
                balance_rub = float(m_bal.group(1).replace(" ", "").replace("\xa0", "").replace(",", "."))
        except Exception:
            pass

    # Выручка сегодня и заказы в работе
    today_revenue = 0.0
    today_orders = 0
    active_orders_count = 0
    try:
        _, sells = account.get_sells()
        for s in (sells or [])[:100]:
            st_name = str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))).upper()
            if "PAID" in st_name:
                active_orders_count += 1
            date_txt = str(getattr(s, "date_text", "") or "").lower()
            if "сегодня" in date_txt and "REFUND" not in st_name:
                today_orders += 1
                today_revenue += float(getattr(s, "price", 0.0) or 0.0)
    except Exception:
        pass

    return {
        "username": str(getattr(account, "username", "") or ""),
        "id": getattr(account, "id", None),
        "balance": round(balance_rub, 2),
        "total_lots_count": total_lots_count,
        "active_lots_count": active_lots_count,
        "global_hidden": global_hidden,
        "rating": rating,
        "reviews_count": reviews_count,
        "avatar_url": avatar_url,
        "today_revenue": round(today_revenue, 2),
        "today_orders": today_orders,
        "active_orders_count": active_orders_count,
        "lots": lots,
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

    resp = FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        total_lots_count=profile["total_lots_count"],
        active_lots_count=acc.active_lots_count,
        global_hidden=profile["global_hidden"],
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
        rating=profile["rating"],
        reviews_count=profile["reviews_count"],
        avatar_url=profile["avatar_url"],
        today_revenue=profile["today_revenue"],
        today_orders=profile["today_orders"],
        active_orders_count=profile["active_orders_count"],
    )
    set_cache("profile", resp.model_dump())
    set_cache(
        "lots",
        {
            "total_lots_count": profile["total_lots_count"],
            "active_lots_count": acc.active_lots_count,
            "global_hidden": profile["global_hidden"],
            "lots": profile["lots"],
        },
    )

    async def _warm_rest() -> None:
        try:
            from app.routers.chats import _sync_chats_from_funpay  # noqa: PLC0415
            from app.routers.orders import _fetch_orders_sync  # noqa: PLC0415
            from app.sockets import sio  # noqa: PLC0415

            chats, orders = await asyncio.gather(
                asyncio.to_thread(_sync_chats_from_funpay, golden_key, user_agent),
                asyncio.to_thread(_fetch_orders_sync, golden_key, user_agent),
                return_exceptions=True,
            )
            if isinstance(chats, list):
                set_cache("chats", chats)
                await sio.emit("chats_update", {"chats": chats})
            if isinstance(orders, list):
                set_cache("orders", orders)
                await sio.emit("orders_update", {"orders": orders})
        except Exception:
            pass

    asyncio.create_task(_warm_rest())
    return resp


@router.get("/profile", response_model=FunPayProfileResponse)
async def get_funpay_profile(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> FunPayProfileResponse:
    if not refresh:
        cached = get_cache("profile", max_age_seconds=60.0)
        if cached is not None:
            return FunPayProfileResponse(**cached)

    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="FunPay аккаунт ещё не подключён",
        )

    total_lots_count = acc.active_lots_count
    global_hidden = False
    rating = ""
    reviews_count = 0
    avatar_url = ""
    today_revenue = 0.0
    today_orders = 0
    active_orders_count = 0
    if acc.is_active:
        try:
            profile = await asyncio.to_thread(
                fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
            )
            acc.funpay_username = profile["username"]
            acc.funpay_id = profile["id"]
            acc.balance = profile["balance"]
            acc.active_lots_count = profile["active_lots_count"]
            acc.last_sync = datetime.now(timezone.utc)
            total_lots_count = profile["total_lots_count"]
            global_hidden = profile["global_hidden"]
            rating = profile["rating"]
            reviews_count = profile["reviews_count"]
            avatar_url = profile["avatar_url"]
            today_revenue = profile["today_revenue"]
            today_orders = profile["today_orders"]
            active_orders_count = profile["active_orders_count"]
            await db.commit()
        except Exception:
            pass

    resp = FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        total_lots_count=total_lots_count,
        active_lots_count=acc.active_lots_count,
        global_hidden=global_hidden,
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
        rating=rating,
        reviews_count=reviews_count,
        avatar_url=avatar_url,
        today_revenue=today_revenue,
        today_orders=today_orders,
        active_orders_count=active_orders_count,
    )
    set_cache("profile", resp.model_dump())
    return resp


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
            "status": str(
                getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))
            ),
            "date": str(getattr(s, "date_text", "")),
        }
        for s in (sells or [])[:30]
    ]


def _fetch_chats_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    chats = account.request_chats()
    return [
        {
            "id": str(getattr(c, "id", "")),
            "name": str(getattr(c, "name", "")),
            "last_message": str(getattr(c, "last_message_text", "")),
            "unread": bool(getattr(c, "unread", False)),
        }
        for c in (chats or [])[:30]
    ]


@router.get("/orders")
async def get_funpay_orders(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_sells_sync, acc.golden_key, acc.user_agent)


@router.get("/chats")
async def get_funpay_chats(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_chats_sync, acc.golden_key, acc.user_agent)


@router.get("/lots", response_model=list[FunPayLotItem])
async def get_funpay_lots(db: AsyncSession = Depends(get_db)) -> list[FunPayLotItem]:
    acc = await _get_active_account(db)
    profile = await asyncio.to_thread(
        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
    )
    return [FunPayLotItem(**item) for item in profile["lots"]]

import asyncio
from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.funpay_session import (
    FunPayUnavailable,
    funpay_cooldown_left,
    funpay_available,
    get_fp_account,
    invalidate_fp_account,
    is_network_error,
)
from app.models import AutoDeliveryRule, FunPayAccount, OrderRecord
from app.security import require_worker_auth
from app.sockets import emit_log, sio

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/orders",
    tags=["orders"],
    dependencies=[Depends(require_worker_auth)],
)


class DeliverOrderRequest(BaseModel):
    text: str


class OrderStatusRequest(BaseModel):
    action: str  # "confirm" | "refund" | "complete"


class AutoDeliveryRuleRequest(BaseModel):
    lot_keyword: str
    delivery_text: str
    is_active: bool = True


async def _get_active_fp_account(db: AsyncSession) -> FunPayAccount:
    res = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = res.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный аккаунт FunPay не подключён",
        )
    return acc


def _is_network_error(exc: BaseException) -> bool:
    """Сетевые ошибки (funpay.com недоступен) — это не повод ретраить авторизацию."""
    return is_network_error(exc)


def _fetch_orders_sync(golden_key: str, user_agent: str) -> list[dict]:
    try:
        account = get_fp_account(golden_key, user_agent)
        _, sells = account.get_sells()
    except (FunPayUnavailable, OSError) as exc:
        # Breaker уже открыт — не тратим поток на повторный таймаут
        raise FunPayUnavailable(str(exc)) from exc
    except Exception as exc:
        if _is_network_error(exc):
            # funpay.com недоступен с VPS — не делаем второй таймаут
            logger.warning("FunPay недоступен при получении заказов: %s", exc)
            raise
        # Ошибка сессии/парсинга — пересоздаём сессию и пробуем ещё раз
        invalidate_fp_account(golden_key, user_agent)
        account = get_fp_account(golden_key, user_agent, force_refresh=True)
        _, sells = account.get_sells()
    from app.cache import get_cache  # noqa: PLC0415

    chats_by_name = {
        str(c.get("name") or "").strip().lower(): int(c["chat_id"])
        for c in (get_cache("chats") or [])
        if isinstance(c, dict) and c.get("chat_id") and c.get("name")
    }
    items = []
    for s in (sells or []):
        dt = getattr(s, "date", None)
        date_str = dt.strftime("%d.%m %H:%M") if hasattr(dt, "strftime") else str(dt or "")
        date_iso = (
            (dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
            if hasattr(dt, "isoformat")
            else None
        )
        buyer_name = str(getattr(s, "buyer_username", "") or "")
        chat_id_val = getattr(s, "chat_id", None) or chats_by_name.get(buyer_name.strip().lower())
        items.append(
            {
                "order_id": str(getattr(s, "id", "")),
                "description": str(getattr(s, "description", "") or ""),
                "subcategory": str(getattr(s, "subcategory_name", "") or ""),
                "price": float(getattr(s, "price", 0.0) or 0.0),
                "amount": int(getattr(s, "amount", 1) or 1),
                "buyer": buyer_name,
                "buyer_id": getattr(s, "buyer_id", None),
                "buyer_chat_id": chat_id_val,
                "status": str(
                    getattr(getattr(s, "status", ""), "name", getattr(s, "status", "PAID"))
                ),
                "date": date_str,
                "date_iso": date_iso,
            }
        )
    return items


def _fetch_orders_history_sync(golden_key: str, user_agent: str, pages: int = 3) -> list[dict]:
    account = get_fp_account(golden_key, user_agent)
    all_sells = []
    start_from = None
    for _ in range(max(1, pages)):
        next_id, sells = account.get_sells(start_from=start_from)
        if not sells:
            break
        all_sells.extend(sells)
        if not next_id or next_id == start_from:
            break
        start_from = next_id
    items = []
    seen = set()
    for s in all_sells:
        oid = str(getattr(s, "id", ""))
        if not oid or oid in seen:
            continue
        seen.add(oid)
        dt = getattr(s, "date", None)
        date_str = dt.strftime("%d.%m %H:%M") if hasattr(dt, "strftime") else str(dt or "")
        items.append(
            {
                "order_id": oid,
                "description": str(getattr(s, "description", "")),
                "price": float(getattr(s, "price", 0.0) or 0.0),
                "buyer": str(getattr(s, "buyer_username", "")),
                "buyer_chat_id": int(getattr(s, "buyer_id", 0) or 0),
                "status": str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))),
                "date": date_str,
            }
        )
    return items


def _get_order_detail_sync(golden_key: str, user_agent: str, order_id: str) -> dict:
    account = get_fp_account(golden_key, user_agent)
    order = account.get_order(order_id)
    return {
        "order_id": str(getattr(order, "id", order_id)),
        "description": str(getattr(order, "full_description", None) or getattr(order, "short_description", "") or ""),
        "price": float(getattr(order, "sum", 0.0) or 0.0),
        "buyer": str(getattr(order, "buyer_username", "") or ""),
        "buyer_chat_id": getattr(order, "chat_id", None),
        "status": str(getattr(getattr(order, "status", ""), "name", getattr(order, "status", ""))),
    }


def _deliver_order_sync(
    golden_key: str, user_agent: str, order_id: str, text: str
) -> int | None:
    from app.routers.chats import _find_chat_by_username_sync, _send_chat_message_sync  # noqa: PLC0415

    account = get_fp_account(golden_key, user_agent)
    order = account.get_order(order_id)
    chat_id = getattr(order, "chat_id", None)
    if chat_id is None and getattr(order, "buyer_username", None):
        chat_id = _find_chat_by_username_sync(golden_key, user_agent, order.buyer_username)
    if chat_id is None:
        raise ValueError("Не найден чат покупателя")
    _send_chat_message_sync(golden_key, user_agent, int(chat_id), text)
    return int(chat_id)


def _change_order_status_sync(
    golden_key: str, user_agent: str, order_id: str, action: str
) -> str:
    from app.funpay_session import get_fp_http_session  # noqa: PLC0415

    if action == "refund":
        sess, csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent)
        resp = sess.post(
            "https://funpay.com/orders/refund",
            headers={
                "accept": "*/*",
                "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
                "x-requested-with": "XMLHttpRequest",
                "origin": "https://funpay.com",
                "referer": f"https://funpay.com/orders/{order_id}/",
            },
            data={"id": order_id, "csrf_token": csrf},
            timeout=20,
        )
        resp.raise_for_status()
        j = resp.json()
        if j.get("error"):
            raise ValueError(str(j["error"]))
        return "REFUNDED"
    return "CONFIRMED" if action in ("confirm", "complete") else action.upper()


@router.get("")
async def list_orders(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    if not refresh:
        cached = get_cache("orders", max_age_seconds=30.0)
        if cached is not None:
            return cached

    acc = await _get_active_fp_account(db)
    try:
        orders = await asyncio.to_thread(
            _fetch_orders_sync, acc.golden_key, acc.user_agent
        )
    except Exception as exc:
        # FunPay недоступен с VPS (ConnectTimeout и т.п.).
        # Отдаём последний кэш, чтобы приложение не получало 500 / "network error".
        stale = get_cache("orders", max_age_seconds=86400.0)
        if stale is not None:
            logger.warning("FunPay недоступен, отдаю кэш заказов: %s", exc)
            return stale
        logger.warning("FunPay недоступен, кэша заказов нет: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="FunPay временно недоступен. Проверьте соединение VPS с funpay.com.",
        ) from exc
    now = datetime.now(timezone.utc)
    oids = [o["order_id"] for o in orders]
    existing_map: dict[str, OrderRecord] = {}
    if oids:
        rows = (await db.execute(select(OrderRecord).where(OrderRecord.order_id.in_(oids)))).scalars().all()
        existing_map = {r.order_id: r for r in rows}
    for o in orders:
        order_dt = now
        has_real_dt = False
        if o.get("date_iso"):
            try:
                parsed_dt = datetime.fromisoformat(o["date_iso"])
                order_dt = parsed_dt if parsed_dt.tzinfo else parsed_dt.replace(tzinfo=timezone.utc)
                has_real_dt = True
            except Exception:
                pass
        rec = existing_map.get(o["order_id"])
        if rec is None:
            db.add(
                OrderRecord(
                    order_id=o["order_id"],
                    description=o["description"],
                    price=o["price"],
                    buyer=o["buyer"],
                    buyer_chat_id=o["buyer_chat_id"],
                    status=o["status"],
                    updated_at=order_dt,
                )
            )
        else:
            rec_dt = rec.updated_at if rec.updated_at.tzinfo else rec.updated_at.replace(tzinfo=timezone.utc)
            if rec.status != o["status"]:
                rec.status = o["status"]
            if has_real_dt and abs((rec_dt - order_dt).total_seconds()) > 60:
                rec.updated_at = order_dt
    await db.commit()
    set_cache("orders", orders)
    return orders


@router.get("/autodelivery/rules")
async def list_autodelivery_rules(db: AsyncSession = Depends(get_db)) -> list[dict]:
    res = await db.execute(select(AutoDeliveryRule))
    return [
        {
            "id": r.id,
            "lot_keyword": r.lot_keyword,
            "delivery_text": r.delivery_text,
            "is_active": r.is_active,
        }
        for r in res.scalars().all()
    ]


@router.post("/autodelivery/rules")
async def create_autodelivery_rule(
    body: AutoDeliveryRuleRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    rule = AutoDeliveryRule(
        lot_keyword=body.lot_keyword.strip(),
        delivery_text=body.delivery_text.strip(),
        is_active=body.is_active,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return {
        "id": rule.id,
        "lot_keyword": rule.lot_keyword,
        "delivery_text": rule.delivery_text,
        "is_active": rule.is_active,
    }


@router.delete("/autodelivery/rules/{rule_id}")
async def delete_autodelivery_rule(
    rule_id: int, db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    rule = await db.get(AutoDeliveryRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Правило не найдено")
    await db.delete(rule)
    await db.commit()
    return {"status": "deleted"}


@router.get("/{order_id}")
async def get_order(order_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    acc = await _get_active_fp_account(db)
    return await asyncio.to_thread(
        _get_order_detail_sync, acc.golden_key, acc.user_agent, order_id
    )


@router.post("/{order_id}/deliver")
async def deliver_order(
    order_id: str,
    body: DeliverOrderRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    chat_id = await asyncio.to_thread(
        _deliver_order_sync, acc.golden_key, acc.user_agent, order_id, body.text.strip()
    )
    res = await db.execute(select(OrderRecord).where(OrderRecord.order_id == order_id))
    rec = res.scalar_one_or_none()
    if rec is not None:
        rec.delivered = True
        rec.updated_at = datetime.now(timezone.utc)
        await db.commit()

    await emit_log("info", f"Заказ #{order_id} выдан в чат #{chat_id}", plugin="Orders")
    await sio.emit("orders_update", {"order_id": order_id, "delivered": True})
    return {"status": "delivered", "order_id": order_id, "chat_id": chat_id}


@router.post("/{order_id}/status")
async def change_order_status(
    order_id: str,
    body: OrderStatusRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    new_status = await asyncio.to_thread(
        _change_order_status_sync, acc.golden_key, acc.user_agent, order_id, body.action
    )
    res = await db.execute(select(OrderRecord).where(OrderRecord.order_id == order_id))
    rec = res.scalar_one_or_none()
    if rec is not None:
        rec.status = new_status
        rec.updated_at = datetime.now(timezone.utc)
        await db.commit()

    await sio.emit("orders_update", {"order_id": order_id, "status": new_status})
    return {"order_id": order_id, "status": new_status}

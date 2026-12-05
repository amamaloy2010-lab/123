import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.models import AutoDeliveryRule, FunPayAccount, OrderRecord
from app.security import require_worker_auth
from app.sockets import emit_log, sio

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


def _fetch_orders_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    _, sells = account.get_sells()
    return [
        {
            "order_id": str(getattr(s, "id", "")),
            "description": str(getattr(s, "description", "") or ""),
            "price": float(getattr(s, "price", 0.0) or 0.0),
            "buyer": str(getattr(s, "buyer_username", "") or ""),
            "buyer_chat_id": getattr(s, "chat_id", None),
            "status": str(
                getattr(getattr(s, "status", ""), "name", getattr(s, "status", "PAID"))
            ),
            "date": str(getattr(s, "date_text", "") or ""),
        }
        for s in (sells or [])[:40]
    ]


def _get_order_detail_sync(golden_key: str, user_agent: str, order_id: str) -> dict:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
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
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    order = account.get_order(order_id)
    chat_id = getattr(order, "chat_id", None)
    if chat_id is None and getattr(order, "buyer_username", None):
        chat = account.get_chat_by_name(order.buyer_username, make_request=True)
        chat_id = getattr(chat, "id", None)
    if chat_id is None:
        raise ValueError("Не найден чат покупателя")
    account.send_message(chat_id, text)
    return chat_id


def _change_order_status_sync(
    golden_key: str, user_agent: str, order_id: str, action: str
) -> str:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    if action == "refund":
        account.refund(order_id)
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
    orders = await asyncio.to_thread(
        _fetch_orders_sync, acc.golden_key, acc.user_agent
    )
    now = datetime.now(timezone.utc)
    for o in orders:
        res = await db.execute(
            select(OrderRecord).where(OrderRecord.order_id == o["order_id"])
        )
        rec = res.scalar_one_or_none()
        if rec is None:
            db.add(
                OrderRecord(
                    order_id=o["order_id"],
                    description=o["description"],
                    price=o["price"],
                    buyer=o["buyer"],
                    buyer_chat_id=o["buyer_chat_id"],
                    status=o["status"],
                    updated_at=now,
                )
            )
        else:
            rec.status = o["status"]
            rec.updated_at = now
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

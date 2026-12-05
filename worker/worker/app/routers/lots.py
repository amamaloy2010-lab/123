import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import clear_cache, get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.models import FunPayAccount
from app.routers.funpay import fetch_funpay_profile_sync
from app.security import require_worker_auth
from app.sockets import emit_log, sio

router = APIRouter(
    prefix="/api/lots",
    tags=["lots"],
    dependencies=[Depends(require_worker_auth)],
)


class LotToggleRequest(BaseModel):
    active: bool


class LotPriceRequest(BaseModel):
    price: float


class BulkLotsRequest(BaseModel):
    lot_ids: list[int]
    active: bool | None = None
    price: float | None = None


class RaiseLotsRequest(BaseModel):
    category_ids: list[int] | None = None


class GlobalHideRequest(BaseModel):
    hidden: bool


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


def _update_lot_sync(
    golden_key: str,
    user_agent: str,
    lot_id: int,
    active: bool | None = None,
    price: float | None = None,
) -> dict:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    lot_fields = account.get_lot_fields(lot_id)

    if active is not None:
        lot_fields.active = active
        if hasattr(lot_fields, "fields"):
            if active:
                lot_fields.fields["active"] = "on"
            else:
                lot_fields.fields.pop("active", None)

    if price is not None:
        lot_fields.price = price
        if hasattr(lot_fields, "fields"):
            lot_fields.fields["price"] = str(price)

    account.save_lot(lot_fields)
    return {"lot_id": lot_id, "active": active, "price": price}


def _raise_lots_sync(
    golden_key: str, user_agent: str, category_ids: list[int] | None
) -> list[int]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    targets = category_ids or []
    if not targets and getattr(account, "id", None):
        user_profile = account.get_user(account.id)
        seen: set[int] = set()
        for lot in user_profile.get_lots() or []:
            sub = getattr(lot, "subcategory", None)
            cat = getattr(sub, "category", None)
            cid = getattr(cat, "id", None)
            if cid and cid not in seen:
                seen.add(cid)
                targets.append(cid)

    raised: list[int] = []
    for cid in targets:
        try:
            account.raise_lots(cid)
            raised.append(cid)
        except Exception:
            pass
    return raised


def _set_global_hide_sync(golden_key: str, user_agent: str, hidden: bool) -> bool:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    page_resp = account.method("get", "account/settings", {}, {})
    html = page_resp.text if hasattr(page_resp, "text") else str(page_resp or "")
    csrf_match = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', html)
    payload: dict[str, str] = {}
    if csrf_match:
        payload["csrf_token"] = csrf_match.group(1)
    if hidden:
        payload["hide_lots"] = "on"
    account.method("post", "account/settings", {}, payload)
    return hidden


@router.get("")
async def list_lots(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not refresh:
        cached = get_cache("lots", max_age_seconds=90.0)
        if cached is not None:
            return cached

    acc = await _get_active_fp_account(db)
    profile = await asyncio.to_thread(
        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
    )
    data = {
        "total_lots_count": profile["total_lots_count"],
        "active_lots_count": profile["active_lots_count"],
        "global_hidden": profile["global_hidden"],
        "lots": profile["lots"],
    }
    set_cache("lots", data)
    return data


@router.post("/{lot_id}/toggle")
async def toggle_lot(
    lot_id: int,
    body: LotToggleRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    res = await asyncio.to_thread(
        _update_lot_sync, acc.golden_key, acc.user_agent, lot_id, body.active, None
    )
    await sio.emit("lots_update", {"action": "toggle", **res})
    clear_cache("lots")
    return res


@router.patch("/{lot_id}/price")
async def update_lot_price(
    lot_id: int,
    body: LotPriceRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    res = await asyncio.to_thread(
        _update_lot_sync, acc.golden_key, acc.user_agent, lot_id, None, body.price
    )
    await sio.emit("lots_update", {"action": "price", **res})
    return res


@router.post("/bulk")
async def bulk_edit_lots(
    body: BulkLotsRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    updated: list[dict] = []
    for lid in body.lot_ids:
        res = await asyncio.to_thread(
            _update_lot_sync,
            acc.golden_key,
            acc.user_agent,
            lid,
            body.active,
            body.price,
        )
        updated.append(res)
    await sio.emit("lots_update", {"action": "bulk", "updated": updated})
    return {"updated_count": len(updated), "updated": updated}


@router.post("/raise")
async def raise_lots(
    body: RaiseLotsRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    cids = body.category_ids if body else None
    raised = await asyncio.to_thread(
        _raise_lots_sync, acc.golden_key, acc.user_agent, cids
    )
    await emit_log("info", f"Подняты лоты в категориях: {raised}", plugin="AutoRaise")
    await sio.emit("raise_log", {"raised_categories": raised})
    return {"raised_categories": raised}


@router.post("/global-hide")
async def set_global_hide(
    body: GlobalHideRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    hidden = await asyncio.to_thread(
        _set_global_hide_sync, acc.golden_key, acc.user_agent, body.hidden
    )
    await sio.emit("lots_update", {"action": "global_hide", "global_hidden": hidden})
    return {"global_hidden": hidden}

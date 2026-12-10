"""FastAPI router for AutoRobux API plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth
from app.funpay_session import funpay_available, funpay_cooldown_left

router = APIRouter(
    prefix="/api/autorobux",
    tags=["autorobux"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoRobux API":
            return p
    raise HTTPException(status_code=404, detail="AutoRobux API plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class TestSaleReq(BaseModel):
    robux: int = 30


class MerchantUpsertReq(BaseModel):
    id: str | None = None
    name: str | None = None
    rate: float | str = 0.0
    api_key: str | None = None
    enabled: bool = True


@router.get("/state")
async def autorobux_state(request: Request, refresh: bool = False) -> dict[str, Any]:
    p = _get_plugin(request)
    if p._has_any_api_key():
        await p.fetch_rbx_market(force=refresh)
    if refresh and funpay_available():
        try:
            import asyncio  # noqa: PLC0415
            from sqlalchemy import select  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import FunPayAccount  # noqa: PLC0415
            from app.routers.orders import _fetch_orders_history_sync  # noqa: PLC0415

            async with async_session_factory() as db:
                acc = (
                    await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
                ).scalar_one_or_none()
            if acc:
                hist = await asyncio.to_thread(_fetch_orders_history_sync, acc.golden_key, acc.user_agent, 4)
                acc_dict = {
                    "id": acc.id,
                    "username": acc.funpay_username,
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent,
                }
                for o in hist:
                    await p._ensure_order_record(o, acc_dict, notify_buyer=False)
        except Exception:
            pass
    state = p.get_state()
    # Диагностика связи с FunPay — видно прямо в приложении
    state["funpay_link"] = {
        "available": funpay_available(),
        "retry_in_sec": funpay_cooldown_left(),
    }
    return state


@router.post("/config")
async def autorobux_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoRobux API")
        else:
            await mgr.stop_plugin("AutoRobux API")
    return p.update_config(req.patch)


@router.delete("/key")
async def autorobux_delete_key(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    return p.delete_key()


@router.post("/check-rbx")
async def autorobux_check_rbx(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    market = await p.fetch_rbx_market(force=True)
    return {"market": market, "state": p.get_state()}


@router.post("/merchants")
async def autorobux_upsert_merchant(req: MerchantUpsertReq, request: Request) -> dict[str, Any]:
    """Добавить или обновить мерчанта RBXCRATE с привязкой курса ($/1k)."""
    p = _get_plugin(request)
    try:
        _, mid = p.upsert_merchant(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    chk = await p.check_merchant_balance(mid)
    if not p._market_cache.get("ok"):
        await p.fetch_rbx_market(force=True)
    return {"ok": True, "merchant_id": mid, "check": chk, "state": p.get_state()}


@router.delete("/merchants/{merchant_id}")
async def autorobux_delete_merchant(merchant_id: str, request: Request) -> dict[str, Any]:
    """Удалить мерчанта из лесенки курсов."""
    p = _get_plugin(request)
    return p.delete_merchant(merchant_id)


@router.post("/merchants/{merchant_id}/check")
async def autorobux_check_merchant(merchant_id: str, request: Request) -> dict[str, Any]:
    """Проверить баланс конкретного ключа мерчанта."""
    p = _get_plugin(request)
    chk = await p.check_merchant_balance(merchant_id)
    return {**chk, "state": p.get_state()}


@router.post("/orders/{order_id}/sync")
async def autorobux_sync_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    return await p.sync_order(order_id)


@router.post("/orders/{order_id}/force")
async def autorobux_force_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    return await p.force_order(order_id)


@router.post("/orders/{order_id}/cancel")
async def autorobux_cancel_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    return await p.cancel_order(order_id)


@router.post("/orders/{order_id}/pause")
async def autorobux_pause_order(order_id: str, request: Request) -> dict[str, Any]:
    """Остановить или возобновить автовыдачу по конкретному заказу."""
    p = _get_plugin(request)
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    paused = bool(body.get("paused", True))
    return p.pause_order(order_id, paused=paused)


class RobuxUpdateReq(BaseModel):
    ordered_robux: int | None = None
    provider_robux: int | None = None


class ManualDeliverReq(BaseModel):
    roblox_username: str
    place_input: str | int
    provider_robux: int | None = None
    ordered_robux: int | None = None
    buyer_username: str = ""
    buyer_chat_id: int = 0
    description: str = ""
    notify_buyer: bool = True
    check_ownership: bool | None = None
    allow_ambiguous_price: bool = False


class ClearOrdersReq(BaseModel):
    order_ids: list[str] | None = None
    mode: str = "selected"  # selected | done | all


async def _load_active_fp_dict() -> dict[str, Any] | None:
    try:
        from sqlalchemy import select  # noqa: PLC0415
        from app.database import async_session_factory  # noqa: PLC0415
        from app.models import FunPayAccount  # noqa: PLC0415

        async with async_session_factory() as db:
            acc = (
                await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
            ).scalar_one_or_none()
        if acc:
            return {
                "id": acc.id,
                "username": acc.funpay_username,
                "golden_key": acc.golden_key,
                "user_agent": acc.user_agent,
            }
    except Exception:
        pass
    return None


@router.post("/orders/{order_id}/reset")
async def autorobux_reset_order(order_id: str, request: Request) -> dict[str, Any]:
    """Сбросить данные заказа и начать автовыдачу полностью заново."""
    p = _get_plugin(request)
    acc_dict = await _load_active_fp_dict()
    try:
        res = await p.reset_order(order_id, account=acc_dict)
        return {**res, "state": p.get_state()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "order_id": order_id}


@router.post("/orders/{order_id}/robux")
async def autorobux_update_order_robux(
    order_id: str, req: RobuxUpdateReq, request: Request
) -> dict[str, Any]:
    """Изменить количество Robux в заказе, перевести в ожидание !выдать и уведомить покупателя."""
    p = _get_plugin(request)
    acc_dict = await _load_active_fp_dict()
    try:
        res = await p.update_order_robux(
            order_id,
            ordered_robux=req.ordered_robux,
            provider_robux=req.provider_robux,
            account=acc_dict,
        )
        return {**res, "state": p.get_state()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "order_id": order_id}


@router.post("/orders/{order_id}/manual-deliver")
async def autorobux_manual_deliver(
    order_id: str, req: ManualDeliverReq, request: Request
) -> dict[str, Any]:
    """Ручной ввод ника и Place ID в приложении для выдачи R$ через RBXCRATE и оповещения покупателя."""
    p = _get_plugin(request)
    acc_dict = await _load_active_fp_dict()
    try:
        res = await p.manual_deliver(
            order_id,
            roblox_username=req.roblox_username,
            place_input=req.place_input,
            provider_robux=req.provider_robux,
            ordered_robux=req.ordered_robux,
            buyer_username=req.buyer_username,
            buyer_chat_id=req.buyer_chat_id,
            description=req.description,
            notify_buyer=req.notify_buyer,
            check_ownership=req.check_ownership,
            allow_ambiguous_price=req.allow_ambiguous_price,
            account=acc_dict,
        )
        return {**res, "state": p.get_state()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "order_id": order_id}


@router.post("/orders/{order_id}/greet")
async def autorobux_greet_order(order_id: str, request: Request) -> dict[str, Any]:
    """Вручную отправить покупателю стартовое сообщение по заказу (если бот промолчал)."""
    p = _get_plugin(request)
    acc_dict = await _load_active_fp_dict()
    try:
        sent = await p.send_opener(order_id, account=acc_dict, force=True)
        return {"ok": sent, "order_id": order_id, "state": p.get_state()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "order_id": order_id}


@router.get("/inspect-roblox")
async def autorobux_inspect_roblox(target: str, request: Request) -> dict[str, Any]:
    """Проверить Place / GamePass в Roblox API и вернуть список продаваемых пассов."""
    p = _get_plugin(request)
    return await p.inspect_roblox_target(target)


@router.post("/orders/clear")
async def autorobux_clear_orders(req: ClearOrdersReq, request: Request) -> dict[str, Any]:
    """Удалить выбранные, завершённые или все заказы из очереди."""
    p = _get_plugin(request)
    removed = p.clear_orders(order_ids=req.order_ids, mode=req.mode)
    return {"ok": True, "removed": removed, "state": p.get_state()}


@router.post("/resume-orders")
async def autorobux_resume_orders(request: Request) -> dict[str, Any]:
    """Принудительно дослать стартовые сообщения по всем или выбранным незавершённым заказам."""
    p = _get_plugin(request)
    body: dict[str, Any] = {}
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
        except Exception:
            body = {}
    order_ids = body.get("order_ids")
    force = bool(body.get("force", False))
    sent = await p.resume_stale_orders(
        order_ids=order_ids if isinstance(order_ids, list) else None,
        force=force,
    )
    return {"sent": sent, "state": p.get_state()}


@router.post("/test-sale")
async def autorobux_test_sale(req: TestSaleReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    rec = p.create_test_sale(max(1, req.robux))
    return {"order": rec, "state": p.get_state()}

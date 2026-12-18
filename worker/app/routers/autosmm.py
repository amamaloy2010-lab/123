"""FastAPI router for AutoSMM plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/autosmm",
    tags=["autosmm"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoSMM":
            return p
    raise HTTPException(status_code=404, detail="AutoSMM plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class ManualOrderReq(BaseModel):
    service_id: int
    link: str
    quantity: int
    api_slot: str = "api1"


class SubmitLinkReq(BaseModel):
    link: str
    auto_start: bool = True


class ClearOrdersReq(BaseModel):
    mode: str = "done"


@router.get("/state")
async def autosmm_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def autosmm_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoSMM")
        else:
            await mgr.stop_plugin("AutoSMM")
    try:
        return p.update_config(req.patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/secrets/{kind}")
async def autosmm_clear_secret(kind: str, request: Request) -> dict[str, Any]:
    try:
        return _get_plugin(request).clear_secret(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/balances")
async def autosmm_check_balances(request: Request) -> dict[str, Any]:
    try:
        return await _get_plugin(request).check_balances()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/services/{slot}")
async def autosmm_get_services(slot: str, request: Request) -> dict[str, Any]:
    if slot not in ("api1", "api2"):
        raise HTTPException(status_code=400, detail="Укажите slot api1 или api2")
    try:
        services = await _get_plugin(request).fetch_services(slot)
        return {"ok": True, "slot": slot, "services": services}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/manual-order")
async def autosmm_manual_order(req: ManualOrderReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.manual_create_order(req.service_id, req.link, req.quantity, req.api_slot)
        return {"ok": rec.get("status") in ("in_progress", "completed"), "order": rec, "state": p.get_state()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/submit-link")
async def autosmm_submit_link(order_id: str, req: SubmitLinkReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.submit_order_link(order_id, req.link, req.auto_start)
        return {"ok": rec.get("status") in ("in_progress", "completed", "pending"), "order": rec, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/retry")
async def autosmm_retry_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if order_id not in p.orders:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    try:
        rec = await p._submit_to_smm(order_id)
        return {"ok": rec.get("status") == "in_progress", "order": rec, "state": p.get_state()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/check")
async def autosmm_check_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.check_order_now(order_id)
        return {"ok": True, "order": rec, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/refill")
async def autosmm_refill_order(order_id: str, request: Request) -> dict[str, Any]:
    try:
        return await _get_plugin(request).refill_order_now(order_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/cancel")
async def autosmm_cancel_order(order_id: str, request: Request) -> dict[str, Any]:
    try:
        return await _get_plugin(request).cancel_order_now(order_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/clear")
async def autosmm_clear_orders(req: ClearOrdersReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    removed = p.clear_orders(req.mode)
    return {"ok": True, "removed": removed, "state": p.get_state()}


@router.post("/lots/refresh")
async def autosmm_refresh_lots(request: Request) -> dict[str, Any]:
    try:
        return await _get_plugin(request).refresh_and_inspect_lots()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/lots/inspect-tags")
async def autosmm_inspect_tags(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    res = await p.inspect_bound_lots()
    return {"ok": True, **res, "state": p.get_state()}

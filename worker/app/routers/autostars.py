"""FastAPI router for AutoStars plugin UI & controls."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/autostars",
    tags=["autostars"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoStars":
            return p
    raise HTTPException(status_code=404, detail="AutoStars plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class PreflightReq(BaseModel):
    test_username: str = ""


class ManualDeliverReq(BaseModel):
    username: str
    quantity: int
    order_id: str = ""


class ResolveUserReq(BaseModel):
    username: str


class ClearOrdersReq(BaseModel):
    mode: str = "done"


@router.get("/state")
async def autostars_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def autostars_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoStars")
        else:
            await mgr.stop_plugin("AutoStars")
    try:
        return p.update_config(req.patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/secrets/{kind}")
async def autostars_clear_secret(kind: str, request: Request) -> dict[str, Any]:
    try:
        return _get_plugin(request).clear_secret(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/preflight")
async def autostars_preflight(req: PreflightReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.run_preflight(req.test_username or None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/manual-deliver")
async def autostars_manual_deliver(req: ManualDeliverReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.manual_deliver(req.username, req.quantity, req.order_id)
        return {"ok": rec.get("status") == "completed", "order": rec, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/recheck")
async def autostars_recheck_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.recheck_unknown_order(order_id)
        return {"ok": True, "order": rec, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/retry")
async def autostars_retry_order(order_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    rec = p.orders.get(order_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    if rec.get("status") in ("completed", "unknown", "processing"):
        raise HTTPException(status_code=400, detail=f"Заказ #{order_id} уже в статусе {rec.get('status')}")
    try:
        out = await p._deliver_order_record(order_id)
        return {"ok": out.get("status") == "completed", "order": out, "state": p.get_state()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/resolve-username")
async def autostars_resolve_username(order_id: str, req: ResolveUserReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        rec = await p.resolve_order_username(order_id, req.username)
        return {"ok": rec.get("status") == "completed", "order": rec, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/clear")
async def autostars_clear_orders(req: ClearOrdersReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    removed = p.clear_orders(req.mode)
    return {"ok": True, "removed": removed, "state": p.get_state()}


@router.post("/lots/refresh")
async def autostars_refresh_lots(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.refresh_and_inspect_lots()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/lots/inspect-tags")
async def autostars_inspect_lots_tags(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    res = await p.inspect_bound_lots()
    return {"ok": True, **res, "state": p.get_state()}


@router.post("/install-tonutils")
async def autostars_install_tonutils(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "pip",
        "install",
        "-q",
        "tonutils==0.5.8",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _out, err = await asyncio.wait_for(proc.communicate(), timeout=120.0)
    if proc.returncode != 0:
        msg = err.decode("utf-8", "ignore") or f"pip exited with code {proc.returncode}"
        raise HTTPException(status_code=500, detail=f"Не удалось установить tonutils: {msg[:300]}")
    p._add_log("Модуль tonutils==0.5.8 установлен")
    return {"ok": True, "state": p.get_state()}

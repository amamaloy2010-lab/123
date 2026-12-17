"""FastAPI router for AutoTicket plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/autoticket",
    tags=["autoticket"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoTicket":
            return p
    raise HTTPException(status_code=404, detail="AutoTicket plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class SendTicketReq(BaseModel):
    order_ids: list[str] | None = None
    respect_cooldown: bool = False
    message_override: str = ""


class ClearCooldownReq(BaseModel):
    order_id: str | None = None


@router.get("/state")
async def autoticket_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def autoticket_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoTicket")
        else:
            await mgr.stop_plugin("AutoTicket")
    return p.update_config(req.patch)


@router.post("/test-connection")
async def autoticket_test_connection(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.test_support_connection()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scan")
async def autoticket_scan_overdue(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.scan_overdue_orders()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/send")
async def autoticket_send_ticket(req: SendTicketReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.send_ticket(
            req.order_ids,
            mode="manual",
            respect_cooldown=bool(req.respect_cooldown),
            message_override=req.message_override,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cooldown/clear")
async def autoticket_clear_cooldown(req: ClearCooldownReq, request: Request) -> dict[str, Any]:
    return _get_plugin(request).clear_order_cooldown(req.order_id)


@router.post("/history/clear")
async def autoticket_clear_history(request: Request) -> dict[str, Any]:
    return _get_plugin(request).clear_history()

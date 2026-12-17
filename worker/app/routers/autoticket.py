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


def _raise_http_for_exc(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    msg = str(exc) or exc.__class__.__name__
    low = msg.lower()
    sc = getattr(exc, "status_code", None)
    if sc is None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            sc = getattr(resp, "status_code", None)
    if sc == 429 or "429" in msg or "too many requests" in low or "ограничил запросы" in low:
        detail = msg if isinstance(exc, ValueError) else (
            "FunPay временно ограничил запросы (429 Too Many Requests). Подождите 1–2 минуты или проверьте прокси."
        )
        raise HTTPException(status_code=429, detail=detail) from exc
    if isinstance(exc, ValueError):
        if "на паузе" in low or "таймаут/сеть" in low:
            raise HTTPException(status_code=503, detail=msg) from exc
        raise HTTPException(status_code=400, detail=msg) from exc
    if sc in (401, 403, 428) or "428" in msg or "unauthorized" in low:
        raise HTTPException(
            status_code=503,
            detail=f"FunPay отклонил запрос ({sc or 428}). Проверьте golden_key, User-Agent и прокси.",
        ) from exc
    raise HTTPException(status_code=503, detail=f"Ошибка связи с FunPay: {msg[:240]}") from exc


@router.post("/test-connection")
async def autoticket_test_connection(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.test_support_connection()
    except Exception as exc:
        _raise_http_for_exc(exc)


@router.post("/scan")
async def autoticket_scan_overdue(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        return await p.scan_overdue_orders()
    except Exception as exc:
        _raise_http_for_exc(exc)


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
    except Exception as exc:
        _raise_http_for_exc(exc)


@router.post("/cooldown/clear")
async def autoticket_clear_cooldown(req: ClearCooldownReq, request: Request) -> dict[str, Any]:
    return _get_plugin(request).clear_order_cooldown(req.order_id)


@router.post("/history/clear")
async def autoticket_clear_history(request: Request) -> dict[str, Any]:
    return _get_plugin(request).clear_history()

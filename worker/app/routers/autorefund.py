"""FastAPI router for AutoRefund plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/autorefund",
    tags=["autorefund"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoRefund":
            return p
    raise HTTPException(status_code=404, detail="AutoRefund plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class BlacklistAddReq(BaseModel):
    username: str
    reason: str = "Добавлен вручную"


@router.get("/state")
async def autorefund_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def autorefund_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoRefund")
        else:
            await mgr.stop_plugin("AutoRefund")
    return p.update_config(req.patch)


@router.post("/blacklist")
async def autorefund_add_blacklist(req: BlacklistAddReq, request: Request) -> dict[str, Any]:
    try:
        return _get_plugin(request).add_to_blacklist(req.username, req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/blacklist/{username}")
async def autorefund_remove_blacklist(username: str, request: Request) -> dict[str, Any]:
    return _get_plugin(request).remove_from_blacklist(username)


@router.post("/history/clear")
async def autorefund_clear_history(request: Request) -> dict[str, Any]:
    return _get_plugin(request).clear_history()

"""FastAPI router for AutoResponder plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/autoresponder",
    tags=["autoresponder"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "AutoResponder":
            return p
    raise HTTPException(status_code=404, detail="AutoResponder plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class TestReq(BaseModel):
    chat_id: int
    kind: str = "greeting"
    rating: int = 5


class SimulateReq(BaseModel):
    text: str
    buyer_name: str = "Покупатель"


@router.get("/state")
async def autoresponder_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def autoresponder_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("AutoResponder")
        else:
            await mgr.stop_plugin("AutoResponder")
    return p.update_config(req.patch)


@router.post("/simulate")
async def autoresponder_simulate(req: SimulateReq, request: Request) -> dict[str, Any]:
    """Проверить без отправки в чат, какое правило AutoResponder сработает на текст."""
    return _get_plugin(request).simulate_message(req.text, buyer_name=req.buyer_name)


@router.post("/test")
async def autoresponder_test(req: TestReq, request: Request) -> dict[str, Any]:
    """Отправить тестовое сообщение (приветствие или ответ на отзыв) в указанный чат."""
    p = _get_plugin(request)
    if req.kind == "review":
        p.config["_test_rating"] = str(req.rating)
    return await p.send_test(req.chat_id, kind=req.kind)

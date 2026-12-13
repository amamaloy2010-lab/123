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
    state = p.update_config(req.patch)

    if "review_templates" in req.patch or "reviews_enabled" in req.patch or "review_enabled_stars" in req.patch:
        try:
            import json  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import Setting  # noqa: PLC0415

            async with async_session_factory() as db:
                row = await db.get(Setting, "cardinal_features")
                cfg = json.loads(row.value) if row and row.value else {}
                if not isinstance(cfg, dict):
                    cfg = {}
                revs = cfg.get("reviews") if isinstance(cfg.get("reviews"), dict) else {}
                pl_cfg = state.get("config") or {}
                rt = pl_cfg.get("review_templates") or {}
                rs = pl_cfg.get("review_enabled_stars") or {}
                rev_on = bool(pl_cfg.get("reviews_enabled"))
                for s in ("1", "2", "3", "4", "5"):
                    cur_item = revs.get(s) if isinstance(revs.get(s), dict) else {}
                    txt = str(rt.get(s) if s in rt else cur_item.get("text") or "")
                    star_en = bool(rs.get(s, True))
                    revs[s] = {
                        "enabled": bool(rev_on and star_en),
                        "text": txt,
                    }
                cfg["reviews"] = revs
                raw_val = json.dumps(cfg, ensure_ascii=False)
                if row is None:
                    db.add(Setting(key="cardinal_features", value=raw_val))
                else:
                    row.value = raw_val
                await db.commit()
        except Exception:
            pass

    return state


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

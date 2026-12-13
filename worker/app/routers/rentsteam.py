"""FastAPI router for RentSteam plugin UI & controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/rentsteam",
    tags=["rentsteam"],
    dependencies=[Depends(require_worker_auth)],
)


def _get_plugin(request: Request):
    mgr = request.app.state.plugin_manager
    for p in mgr.plugins:
        if p.name == "RentSteam":
            return p
    raise HTTPException(status_code=404, detail="RentSteam plugin not loaded")


class ConfigPatchReq(BaseModel):
    patch: dict[str, Any]


class GroupReq(BaseModel):
    name: str = ""
    game_name: str = ""
    rent_minutes: int = 60
    review_bonus_minutes: int = 0
    max_codes_per_rent: int = 0
    max_active_per_buyer: int = 0
    lot_ids: list[Any] = []
    lot_keywords: str = ""
    auto_hide_empty: bool = False
    notes: str = ""


class BulkAccountsReq(BaseModel):
    group_id: str = ""
    lines_text: str = ""
    mafiles: list[dict[str, Any]] = []


class GrantBonusReq(BaseModel):
    add_minutes: int | None = None
    rating: int = 5
    notify_chat: bool = True


class BlacklistReq(BaseModel):
    buyer: str = ""
    chat_id: str = ""
    reason: str = ""


class AccountReq(BaseModel):
    group_id: str = ""
    label: str = ""
    login: str = ""
    password: str = ""
    shared_secret: str = ""
    identity_secret: str = ""
    steam_id: str = ""
    mafile_json: str = ""
    status: str = "free"


class ParseMaFileReq(BaseModel):
    raw: str


class ReleaseAccountReq(BaseModel):
    new_password: str = ""
    generate_password: bool = False


class ManualRentalReq(BaseModel):
    group_id: str
    buyer: str = "Покупатель"
    chat_id: str | int = ""
    order_id: str = ""
    minutes: int | None = None
    account_id: str = ""
    notify_chat: bool = True


class ExtendRentalReq(BaseModel):
    add_minutes: int = 60
    notify_chat: bool = True


class FinishRentalReq(BaseModel):
    notify_chat: bool = True


class SimulateCmdReq(BaseModel):
    text: str
    chat_id: str = ""
    buyer: str = "Покупатель"


@router.get("/state")
async def rentsteam_state(request: Request) -> dict[str, Any]:
    return _get_plugin(request).get_state()


@router.post("/config")
async def rentsteam_update_config(req: ConfigPatchReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    if "enabled" in req.patch:
        mgr = request.app.state.plugin_manager
        if req.patch["enabled"]:
            await mgr.start_plugin("RentSteam")
        else:
            await mgr.stop_plugin("RentSteam")
    return p.update_config(req.patch)


@router.post("/config/reset-templates")
async def rentsteam_reset_templates(request: Request) -> dict[str, Any]:
    return _get_plugin(request).reset_templates()


@router.post("/groups")
async def rentsteam_create_group(req: GroupReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.create_group(req.model_dump())
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/groups/{group_id}")
async def rentsteam_update_group(group_id: str, req: GroupReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.update_group(group_id, req.model_dump())
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/groups/{group_id}")
async def rentsteam_delete_group(group_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.delete_group(group_id)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/parse-mafile")
async def rentsteam_parse_mafile(req: ParseMaFileReq) -> dict[str, str]:
    from plugins.steam_rental.plugin import parse_mafile_payload  # noqa: PLC0415

    try:
        return parse_mafile_payload(req.raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts")
async def rentsteam_create_account(req: AccountReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.create_account(req.model_dump())
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/bulk")
async def rentsteam_bulk_accounts(req: BulkAccountsReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = p.bulk_import_accounts(
            group_id=req.group_id,
            lines_text=req.lines_text,
            mafiles=req.mafiles,
        )
        return {**res, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/accounts/{account_id}")
async def rentsteam_update_account(account_id: str, req: AccountReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.update_account(account_id, req.model_dump())
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/accounts/{account_id}")
async def rentsteam_delete_account(account_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.delete_account(account_id)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/code")
async def rentsteam_account_code(account_id: str, request: Request) -> dict[str, Any]:
    from plugins.steam_rental.plugin import generate_steam_guard_code  # noqa: PLC0415

    p = _get_plugin(request)
    acc = next((a for a in p.accounts if a.get("id") == account_id), None)
    if not acc:
        raise HTTPException(status_code=404, detail="Аккаунт не найден")
    try:
        code, ttl = generate_steam_guard_code(str(acc.get("shared_secret") or ""))
        return {"code": code, "ttl": ttl, "login": acc.get("login")}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/release")
async def rentsteam_release_account(
    account_id: str, req: ReleaseAccountReq, request: Request
) -> dict[str, Any]:
    from plugins.steam_rental.plugin import generate_random_password  # noqa: PLC0415

    p = _get_plugin(request)
    pwd = generate_random_password() if req.generate_password else req.new_password
    try:
        await p.release_account_to_sale(account_id, new_password=pwd)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/manual")
async def rentsteam_manual_rental(req: ManualRentalReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.issue_rental_manual(
            group_id=req.group_id,
            buyer=req.buyer,
            chat_id=req.chat_id,
            order_id=req.order_id,
            minutes=req.minutes,
            account_id=req.account_id,
            notify_chat=req.notify_chat,
        )
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/extend")
async def rentsteam_extend_rental(
    rental_id: str, req: ExtendRentalReq, request: Request
) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.extend_rental(rental_id, req.add_minutes, notify_chat=req.notify_chat)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/finish")
async def rentsteam_finish_rental(
    rental_id: str, req: FinishRentalReq, request: Request
) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.finish_rental(rental_id, notify_chat=req.notify_chat)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/send-code")
async def rentsteam_send_rental_code(rental_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = await p.send_guard_for_rental(rental_id)
        return {**res, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/grant-bonus")
async def rentsteam_grant_bonus(
    rental_id: str, req: GrantBonusReq, request: Request
) -> dict[str, Any]:
    p = _get_plugin(request)
    res = await p.grant_review_bonus(
        rental_id=rental_id,
        add_minutes=req.add_minutes,
        rating=req.rating,
        notify_chat=req.notify_chat,
    )
    if res is None:
        raise HTTPException(status_code=400, detail="Не удалось начислить бонус (проверьте минуты и статус аренды)")
    return p.get_state()


@router.post("/blacklist")
async def rentsteam_add_blacklist(req: BlacklistReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.add_blacklist_entry(buyer=req.buyer, chat_id=req.chat_id, reason=req.reason)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/blacklist/{entry_id}")
async def rentsteam_delete_blacklist(entry_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    p.remove_blacklist_entry(entry_id)
    return p.get_state()


@router.post("/simulate")
async def rentsteam_simulate(req: SimulateCmdReq, request: Request) -> dict[str, Any]:
    return _get_plugin(request).simulate_command(req.text, chat_id=req.chat_id, buyer=req.buyer)

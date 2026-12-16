"""FastAPI router for RentSteam plugin UI & controls."""

from __future__ import annotations

import asyncio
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
    account_ids: list[str] | None = None
    lot_keywords: str = ""
    auto_hide_empty: bool = True
    notes: str = ""


class BulkAccountsReq(BaseModel):
    group_id: str = ""
    lines_text: str = ""
    mafiles: list[dict[str, Any]] = []


class GrantBonusReq(BaseModel):
    add_minutes: int | None = None
    rating: int = 5
    notify_chat: bool = True


class ApplyPendingExtReq(BaseModel):
    selector: str
    notify_chat: bool = True


class EditRentalReq(BaseModel):
    remaining_minutes: int | None = None
    add_minutes: int | None = None
    max_codes: int | None = None
    buyer: str | None = None
    chat_id: str | None = None
    account_id: str | None = None
    notify_chat: bool = True


class PauseRentalReq(BaseModel):
    paused: bool | None = None


class ResetRentalReq(BaseModel):
    minutes: int | None = None
    notify_chat: bool = True
    new_account: bool = False
    account_id: str = ""


class FulfillWaitingReq(BaseModel):
    account_id: str = ""
    minutes: int | None = None
    notify_chat: bool = True


class CustomMsgReq(BaseModel):
    text: str


class ClearRentalsReq(BaseModel):
    mode: str = "finished"
    rental_ids: list[str] = []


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
    device_id: str = ""
    mafile_json: str = ""
    lot_ids: list[Any] = []
    auto_hide_empty: bool = True
    status: str = "free"


class ParseMaFileReq(BaseModel):
    raw: str


class ReleaseAccountReq(BaseModel):
    new_password: str = ""
    generate_password: bool = False
    change_on_steam: bool = False


class ChangeSteamPasswordReq(BaseModel):
    new_password: str = ""
    generate_password: bool = True
    return_to_sale: bool | None = None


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
        grp = p.create_group(req.model_dump())
        try:
            await p.inspect_group_lots_tags(grp["id"])
        except Exception:
            pass
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/groups/{group_id}")
async def rentsteam_update_group(group_id: str, req: GroupReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        p.update_group(group_id, req.model_dump(exclude_unset=True))
        try:
            await p.inspect_group_lots_tags(group_id)
        except Exception:
            pass
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/groups/{group_id}/inspect-lots")
async def rentsteam_inspect_group_lots(group_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.inspect_group_lots_tags(group_id)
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
        p.update_account(account_id, req.model_dump(exclude_unset=True))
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
        await p.release_account_to_sale(
            account_id,
            new_password=pwd,
            change_on_steam=bool(req.change_on_steam),
        )
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{account_id}/change-password")
async def rentsteam_change_steam_password(
    account_id: str, req: ChangeSteamPasswordReq, request: Request
) -> dict[str, Any]:
    p = _get_plugin(request)
    pwd = "" if req.generate_password else str(req.new_password or "").strip()
    target_status = "free" if req.return_to_sale else None
    try:
        await p.change_account_password_steam(
            account_id,
            new_password=pwd,
            target_status=target_status,
            reason="Ручная смена в интерфейсе",
            raise_on_error=True,
        )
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
        _, finish_res = await p.finish_rental_with_report(rental_id, notify_chat=req.notify_chat)
        return {**p.get_state(), "finish_result": finish_res}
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


@router.post("/rentals/{rental_id}/resend")
async def rentsteam_resend_credentials(rental_id: str, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = await p.resend_credentials(rental_id)
        return {**res, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/edit")
async def rentsteam_edit_rental(rental_id: str, req: EditRentalReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.edit_rental_manual(
            rental_id,
            remaining_minutes=req.remaining_minutes,
            add_minutes=req.add_minutes,
            max_codes=req.max_codes,
            buyer=req.buyer,
            chat_id=req.chat_id,
            account_id=req.account_id,
            notify_chat=req.notify_chat,
        )
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/pause")
async def rentsteam_pause_rental(rental_id: str, req: PauseRentalReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.toggle_pause_rental(rental_id, paused=req.paused)
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/reset")
async def rentsteam_reset_rental(rental_id: str, req: ResetRentalReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = await p.reset_rental(
            rental_id,
            minutes=req.minutes,
            notify_chat=req.notify_chat,
            new_account=req.new_account,
            account_id=req.account_id,
        )
        return {**p.get_state(), "reset_result": res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/fulfill")
async def rentsteam_fulfill_waiting(rental_id: str, req: FulfillWaitingReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        await p.fulfill_waiting_rental(
            rental_id, account_id=req.account_id, minutes=req.minutes, notify_chat=req.notify_chat
        )
        return p.get_state()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/{rental_id}/message")
async def rentsteam_send_custom_msg(rental_id: str, req: CustomMsgReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = await p.send_custom_chat_message(rental_id, req.text)
        return {**res, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rentals/clear")
async def rentsteam_clear_rentals(req: ClearRentalsReq, request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    res = p.clear_rentals(mode=req.mode, rental_ids=req.rental_ids)
    return {**res, "state": p.get_state()}


@router.post("/sync-orders")
async def rentsteam_sync_orders(request: Request) -> dict[str, Any]:
    from sqlalchemy import select  # noqa: PLC0415
    from app.database import async_session_factory  # noqa: PLC0415
    from app.models import FunPayAccount  # noqa: PLC0415
    from app.routers.orders import _fetch_orders_sync  # noqa: PLC0415

    p = _get_plugin(request)
    async with async_session_factory() as db:
        acc = (await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))).scalar_one_or_none()
    if not acc:
        raise HTTPException(status_code=404, detail="Активный аккаунт FunPay не подключён")
    orders = await asyncio.to_thread(_fetch_orders_sync, acc.golden_key, acc.user_agent)
    checked = 0
    for o in orders:
        if "PAID" in str(o.get("status") or "").upper():
            await p._handle_paid_order(o)
            checked += 1
    return {"checked": checked, "state": p.get_state()}


@router.post("/pending-extensions/{pending_id}/apply")
async def rentsteam_apply_pending_ext(
    pending_id: str, req: ApplyPendingExtReq, request: Request
) -> dict[str, Any]:
    p = _get_plugin(request)
    try:
        res = await p.apply_pending_extension(pending_id, req.selector, notify_chat=req.notify_chat)
        return {**res, "state": p.get_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@router.post("/sync-lots")
async def rentsteam_sync_lots(request: Request) -> dict[str, Any]:
    p = _get_plugin(request)
    res = await p.sync_lots_visibility(force=True)
    return {"ok": True, **res, "state": p.get_state()}

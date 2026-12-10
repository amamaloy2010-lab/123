import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import clear_cache, get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.funpay_session import get_fp_account, get_fp_http_session
from app.models import FunPayAccount
from app.routers.funpay import fetch_funpay_profile_sync
from app.security import require_worker_auth
from app.sockets import emit_log, sio

router = APIRouter(
    prefix="/api/lots",
    tags=["lots"],
    dependencies=[Depends(require_worker_auth)],
)


class LotToggleRequest(BaseModel):
    active: bool


class LotPriceRequest(BaseModel):
    price: float


class BulkLotsRequest(BaseModel):
    lot_ids: list[int]
    active: bool | None = None
    price: float | None = None


class RaiseLotsRequest(BaseModel):
    category_ids: list[int] | None = None
    category_names: list[str] | None = None


class GlobalHideRequest(BaseModel):
    hidden: bool


async def _get_active_fp_account(db: AsyncSession) -> FunPayAccount:
    res = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = res.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный аккаунт FunPay не подключён",
        )
    return acc


def _get_with_retry(sess, url: str, timeout: int = 20):
    import time  # noqa: PLC0415

    for attempt in range(4):
        resp = sess.get(url, timeout=timeout)
        if resp.status_code != 429:
            return resp
        time.sleep(2.0 * (attempt + 1))
    return resp


def _post_with_retry(sess, url: str, headers: dict, data: dict, timeout: int = 20):
    import time  # noqa: PLC0415

    for attempt in range(4):
        resp = sess.post(url, headers=headers, data=data, timeout=timeout)
        if resp.status_code != 429:
            return resp
        time.sleep(2.0 * (attempt + 1))
    return resp


def _update_lot_sync(
    golden_key: str,
    user_agent: str,
    lot_id: int,
    active: bool | None = None,
    price: float | None = None,
) -> dict:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    sess, csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent)
    edit_url = f"https://funpay.com/lots/offerEdit?offer={lot_id}"
    r = _get_with_retry(sess, edit_url, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    offer_inp = soup.find("input", {"name": "offer_id"})
    if not offer_inp:
        raise ValueError(f"Форма редактирования лота #{lot_id} не найдена")
    form = offer_inp.find_parent("form")
    if not form:
        raise ValueError(f"Форма лота #{lot_id} не найдена")

    fields: dict[str, str] = {"active": "", "deactivate_after_sale": ""}
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name or name in ("active", "deactivate_after_sale", "deleted"):
            continue
        itype = (inp.get("type") or "").lower()
        if itype == "checkbox":
            if inp.has_attr("checked"):
                fields[name] = inp.get("value") or "on"
        elif itype == "radio":
            if inp.has_attr("checked"):
                fields[name] = inp.get("value") or ""
        else:
            fields[name] = inp.get("value") or ""

    for inp in form.find_all("input", {"type": "checkbox"}):
        name = inp.get("name")
        if name in ("active", "deactivate_after_sale") and inp.has_attr("checked"):
            fields[name] = "on"

    for ta in form.find_all("textarea"):
        name = ta.get("name")
        if name:
            fields[name] = ta.get_text() or ""

    for sel in form.find_all("select"):
        name = sel.get("name")
        if not name:
            continue
        opt = sel.find("option", selected=True) or sel.find("option")
        if opt:
            fields[name] = opt.get("value") or ""

    if not fields.get("csrf_token") and csrf:
        fields["csrf_token"] = csrf
    fields["location"] = "trade"

    if active is not None:
        fields["active"] = "on" if active else ""
    if price is not None:
        fields["price"] = str(price)

    headers = {
        "accept": "*/*",
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
        "origin": "https://funpay.com",
        "referer": edit_url,
    }
    save_resp = _post_with_retry(sess, "https://funpay.com/lots/offerSave", headers=headers, data=fields, timeout=20)
    save_resp.raise_for_status()
    j = save_resp.json()
    if j.get("error") or not j.get("done"):
        errs = j.get("errors") or []
        raise ValueError(str(j.get("error") or errs or "Ошибка сохранения лота"))
    return {
        "lot_id": str(lot_id),
        "active": fields.get("active") == "on",
        "price": float(fields["price"]) if fields.get("price") else price,
    }


def _raise_lots_detailed_sync(
    golden_key: str,
    user_agent: str,
    category_ids: list[int] | None = None,
    category_names: list[str] | None = None,
) -> dict:
    account = get_fp_account(golden_key, user_agent)
    sess, _csrf, uid, _uname = get_fp_http_session(golden_key, user_agent)
    wanted_names = {str(n).strip().lower() for n in (category_names or []) if str(n).strip()}

    subcats_by_cat: dict[int, list[int]] = {}
    cat_labels: dict[int, list[str]] = {}
    if getattr(account, "id", None) or uid:
        user_profile = account.get_user(getattr(account, "id", None) or uid)
        for lot in user_profile.get_lots() or []:
            sub = getattr(lot, "subcategory", None)
            cat = getattr(sub, "category", None)
            cid = getattr(cat, "id", None)
            sid = getattr(sub, "id", None)
            sub_full = str(getattr(sub, "fullname", "") or getattr(sub, "name", "") or "")
            sub_name = str(getattr(sub, "name", "") or "")
            cat_name = str(getattr(cat, "name", "") or "")
            if not (cid and sid):
                continue
            if category_ids and cid not in category_ids:
                continue
            if wanted_names:
                candidates = {
                    sub_full.strip().lower(),
                    sub_name.strip().lower(),
                    cat_name.strip().lower(),
                    f"{cat_name} — {sub_name}".strip().lower(),
                }
                if not (candidates & wanted_names):
                    continue
            subcats_by_cat.setdefault(cid, [])
            if sid not in subcats_by_cat[cid]:
                subcats_by_cat[cid].append(sid)
            label = sub_full or (f"{cat_name} — {sub_name}" if cat_name and sub_name else sub_name or f"Категория #{cid}")
            cat_labels.setdefault(cid, [])
            if label and label not in cat_labels[cid]:
                cat_labels[cid].append(label)

    raised: list[dict] = []
    cooldown: list[dict] = []
    errors: list[dict] = []
    raised_categories: list[int] = []

    headers = {
        "accept": "*/*",
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
        "origin": "https://funpay.com",
        "referer": "https://funpay.com/",
    }
    for cid, sids in subcats_by_cat.items():
        if not sids:
            continue
        cname = ", ".join(cat_labels.get(cid) or [f"Категория #{cid}"])
        try:
            r = _post_with_retry(
                sess,
                "https://funpay.com/lots/raise",
                headers=headers,
                data={"game_id": cid, "node_id": sids[0], "node_ids[]": sids},
                timeout=15,
            )
            payload_j = {}
            try:
                payload_j = r.json()
            except Exception:
                payload_j = {}
            msg_txt = str(payload_j.get("msg") or "").strip()
            has_err = bool(payload_j.get("error")) or r.status_code >= 400
            if not has_err:
                raised_categories.append(cid)
                raised.append({"category_id": cid, "name": cname, "message": msg_txt or "Предложения подняты"})
            else:
                low_m = msg_txt.lower()
                if any(w in low_m for w in ("подожд", "через", "минут", "час", "сек", "wait")):
                    cooldown.append({"category_id": cid, "name": cname, "message": msg_txt or "На перезарядке"})
                else:
                    errors.append({"category_id": cid, "name": cname, "message": msg_txt or f"HTTP {r.status_code}"})
        except Exception as exc:
            errors.append({"category_id": cid, "name": cname, "message": str(exc)})
    return {
        "raised": raised,
        "cooldown": cooldown,
        "errors": errors,
        "raised_categories": raised_categories,
    }


def _raise_lots_sync(
    golden_key: str, user_agent: str, category_ids: list[int] | None
) -> list[int]:
    res = _raise_lots_detailed_sync(golden_key, user_agent, category_ids=category_ids)
    return res["raised_categories"]


def _set_global_hide_sync(golden_key: str, user_agent: str, hidden: bool) -> bool:
    sess, csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent)
    page_resp = sess.get("https://funpay.com/account/settings", timeout=20)
    csrf_match = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', page_resp.text)
    payload: dict[str, str] = {"csrf_token": csrf_match.group(1) if csrf_match else csrf}
    if hidden:
        payload["hide_lots"] = "on"
    sess.post("https://funpay.com/account/settings", data=payload, timeout=20)
    return hidden


@router.get("")
async def list_lots(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not refresh:
        cached = get_cache("lots", max_age_seconds=180.0)
        if cached is not None:
            return cached

    acc = await _get_active_fp_account(db)
    profile = await asyncio.to_thread(
        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
    )
    data = {
        "total_lots_count": profile["total_lots_count"],
        "active_lots_count": profile["active_lots_count"],
        "global_hidden": profile["global_hidden"],
        "lots": profile["lots"],
    }
    set_cache("lots", data)
    return data


def _patch_lots_cache(updates: list[dict], funpay_id: int | None = None) -> None:
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    by_id = {str(u["lot_id"]): u for u in updates if u and "lot_id" in u}
    if not by_id:
        return
    cached = get_cache("lots")
    if cached and isinstance(cached.get("lots"), list):
        for lot in cached["lots"]:
            u = by_id.get(str(lot.get("id")))
            if u is not None:
                if u.get("active") is not None:
                    lot["active"] = bool(u["active"])
                if u.get("price") is not None:
                    lot["price"] = u["price"]
        active_cnt = sum(1 for l in cached["lots"] if l.get("active"))
        cached["active_lots_count"] = active_cnt
        set_cache("lots", cached)
        prof = get_cache("profile")
        if isinstance(prof, dict):
            prof["active_lots_count"] = active_cnt
            set_cache("profile", prof)

    if funpay_id:
        store_file = Path(__file__).resolve().parent.parent.parent / "data" / f"lots_store_{funpay_id}.json"
        if store_file.exists():
            try:
                raw = json.loads(store_file.read_text(encoding="utf-8"))
                lbs = raw.get("lots_by_subcat") or {}
                changed = False
                for cat_lots in lbs.values():
                    for lot in cat_lots:
                        u = by_id.get(str(lot.get("id")))
                        if u is not None:
                            if u.get("active") is not None:
                                lot["active"] = bool(u["active"])
                            if u.get("price") is not None:
                                lot["price"] = u["price"]
                            changed = True
                if changed:
                    store_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass


@router.post("/{lot_id}/toggle")
async def toggle_lot(
    lot_id: int,
    body: LotToggleRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    try:
        res = await asyncio.to_thread(
            _update_lot_sync, acc.golden_key, acc.user_agent, lot_id, body.active, None
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Не удалось обновить лот #{lot_id}: {exc}",
        ) from exc
    _patch_lots_cache([res], funpay_id=acc.funpay_id)
    await sio.emit("lots_update", {"action": "toggle", **res})
    return res


@router.patch("/{lot_id}/price")
async def update_lot_price(
    lot_id: int,
    body: LotPriceRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    res = await asyncio.to_thread(
        _update_lot_sync, acc.golden_key, acc.user_agent, lot_id, None, body.price
    )
    await sio.emit("lots_update", {"action": "price", **res})
    return res


@router.post("/bulk")
async def bulk_edit_lots(
    body: BulkLotsRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    sem = asyncio.Semaphore(1)
    errors: list[str] = []

    async def _one(lid: int) -> dict | None:
        async with sem:
            try:
                res = await asyncio.to_thread(
                    _update_lot_sync,
                    acc.golden_key,
                    acc.user_agent,
                    lid,
                    body.active,
                    body.price,
                )
                await asyncio.sleep(0.45)
                return res
            except Exception as exc:
                errors.append(f"#{lid}: {exc}")
                return None

    results = await asyncio.gather(*(_one(lid) for lid in body.lot_ids))
    updated = [r for r in results if r is not None]
    if not updated and errors:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=errors[0],
        )
    _patch_lots_cache(updated, funpay_id=acc.funpay_id)
    await sio.emit("lots_update", {"action": "bulk", "updated": updated})
    return {"updated_count": len(updated), "updated": updated, "errors": errors[:5]}


@router.post("/raise")
async def raise_lots(
    body: RaiseLotsRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    cids = body.category_ids if body else None
    cnames = body.category_names if body else None
    res = await asyncio.to_thread(
        _raise_lots_detailed_sync, acc.golden_key, acc.user_agent, cids, cnames
    )
    raised_names = [x["name"] for x in res["raised"]]
    cd_names = [f"{x['name']} ({x['message']})" for x in res["cooldown"]]
    if raised_names:
        await emit_log("info", f"Подняты лоты: {', '.join(raised_names)}", plugin="AutoRaise")
    elif cd_names:
        await emit_log("info", f"Поднятие на перезарядке: {', '.join(cd_names)}", plugin="AutoRaise")
    await sio.emit("raise_log", res)
    return res


@router.post("/global-hide")
async def set_global_hide(
    body: GlobalHideRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    hidden = await asyncio.to_thread(
        _set_global_hide_sync, acc.golden_key, acc.user_agent, body.hidden
    )
    await sio.emit("lots_update", {"action": "global_hide", "global_hidden": hidden})
    return {"global_hidden": hidden}

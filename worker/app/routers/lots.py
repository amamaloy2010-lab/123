import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import clear_cache, get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.funpay_session import (
    format_fp_error_msg,
    get_cached_fp_account,
    get_fp_account,
    get_fp_direct_session,
    get_fp_http_session,
)
from app.models import FunPayAccount
from app.routers.funpay import (
    FunPayRateLimitedError,
    _collect_sell_subcat_names,
    _normalize_cat_text,
    build_account_subcat_index,
    fetch_funpay_profile_sync,
    fetch_subcat_lots_sync,
    parse_subcat_store_key,
    subcat_store_key,
)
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


class DiscoverLotsRequest(BaseModel):
    mode: str = "all"  # "all" | "services"
    only_unscanned: bool = False
    stop: bool = False


class ImportLotSourceRequest(BaseModel):
    source: str


_discover_task: asyncio.Task | None = None
_discover_state: dict = {
    "running": False,
    "started_at": 0.0,
    "finished_at": 0.0,
    "phase": "",
    "mode": "all",
    "total_subcats": 0,
    "checked_subcats": 0,
    "found_subcats": 0,
    "total_lots": 0,
    "message": "",
    "last_error": "",
    "stop_requested": False,
}


def _worker_data_dir():
    from pathlib import Path  # noqa: PLC0415

    return Path(__file__).resolve().parent.parent.parent / "data"


def _load_store_json(acct_key: str) -> tuple[dict, object]:
    import json  # noqa: PLC0415

    data_dir = _worker_data_dir()
    store_file = data_dir / f"lots_store_{acct_key}.json"
    data = {"subcats": {}, "lots_by_subcat": {}, "probed_empty": {}, "sells_history_done": False}
    if store_file.exists():
        try:
            raw = json.loads(store_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data["subcats"] = dict(raw.get("subcats") or {})
                data["lots_by_subcat"] = dict(raw.get("lots_by_subcat") or {})
                data["probed_empty"] = dict(raw.get("probed_empty") or {})
                data["sells_history_done"] = bool(raw.get("sells_history_done"))
        except Exception:
            pass
    return data, store_file


def _save_and_publish_store(store_file, store_data: dict, funpay_id: int | None = None) -> list[dict]:
    import json  # noqa: PLC0415

    data_dir = _worker_data_dir()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        store_file.write_text(json.dumps(store_data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    lots_by_id: dict[str, dict] = {}
    subcats_map = store_data.get("subcats") or {}
    cached_now = get_cache("lots") or {}
    for prev_item in cached_now.get("lots") or []:
        if isinstance(prev_item, dict) and prev_item.get("id"):
            lots_by_id[str(prev_item["id"])] = dict(prev_item)

    for sid_str, cat_lots in (store_data.get("lots_by_subcat") or {}).items():
        if not isinstance(cat_lots, list):
            continue
        sk_kind, _ = parse_subcat_store_key(str(sid_str))
        for entry in cat_lots:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            lid = str(entry["id"])
            prev = lots_by_id.get(lid, {})
            lots_by_id[lid] = {
                "id": lid,
                "description": entry.get("description") or entry.get("title") or prev.get("description") or f"Лот #{lid}",
                "price": entry.get("price") if (entry.get("price") or 0) > 0 else prev.get("price", 0.0),
                "active": bool(entry.get("active", False)),
                "auto_delivery": bool(entry.get("auto_delivery") or prev.get("auto_delivery", False)),
                "subcategory": entry.get("subcategory") or subcats_map.get(str(sid_str), "") or prev.get("subcategory", ""),
                "subcategory_id": str(sid_str),
                "subcategory_kind": entry.get("subcategory_kind") or prev.get("subcategory_kind") or sk_kind,
            }

    merged = sorted(
        lots_by_id.values(),
        key=lambda x: (
            str(x.get("subcategory") or ""),
            int(x["id"]) if str(x.get("id", "")).isdigit() else 0,
        ),
    )
    active_cnt = sum(1 for item in merged if item.get("active"))
    set_cache(
        "lots",
        {
            "total_lots_count": len(merged),
            "active_lots_count": active_cnt,
            "global_hidden": bool(cached_now.get("global_hidden", False)),
            "lots": merged,
        },
    )
    prof = get_cache("profile")
    if isinstance(prof, dict):
        prof["total_lots_count"] = len(merged)
        prof["active_lots_count"] = active_cnt
        set_cache("profile", prof)
    return merged


def load_cached_lots_snapshot(funpay_id: int | str | None = None) -> list[dict]:
    """Единый helper для всех плагинов и роутов: возвращает все лоты из кэша и worker/data/lots_store_*.json."""
    import json  # noqa: PLC0415

    lots_by_id: dict[str, dict] = {}
    cached = get_cache("lots") or {}
    if isinstance(cached.get("lots"), list) and cached["lots"]:
        for entry in cached["lots"]:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            lid = str(entry["id"])
            lots_by_id[lid] = {
                "id": lid,
                "title": str(entry.get("description") or entry.get("title") or f"Лот #{lid}"),
                "description": str(entry.get("description") or entry.get("title") or f"Лот #{lid}"),
                "subcategory": str(entry.get("subcategory") or ""),
                "subcategory_id": str(entry.get("subcategory_id") or ""),
                "price": float(entry.get("price") or 0.0),
                "active": bool(entry.get("active")),
                "auto_delivery": bool(entry.get("auto_delivery", False)),
            }
    else:
        data_dir = _worker_data_dir()
        target_files = []
        if funpay_id:
            exact = data_dir / f"lots_store_{funpay_id}.json"
            if exact.exists():
                target_files = [exact]
        if not target_files:
            target_files = sorted(
                data_dir.glob("lots_store_*.json"),
                key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                reverse=True,
            )[:1]
        for store_file in target_files:
            try:
                sd = json.loads(store_file.read_text(encoding="utf-8"))
                subcats_map = sd.get("subcats") or {}
                for sid_str, cat_lots in (sd.get("lots_by_subcat") or {}).items():
                    if not isinstance(cat_lots, list):
                        continue
                    for entry in cat_lots:
                        if not isinstance(entry, dict) or not entry.get("id"):
                            continue
                        lid = str(entry["id"])
                        lots_by_id[lid] = {
                            "id": lid,
                            "title": str(entry.get("title") or entry.get("description") or f"Лот #{lid}"),
                            "description": str(entry.get("description") or entry.get("title") or f"Лот #{lid}"),
                            "subcategory": str(entry.get("subcategory") or subcats_map.get(str(sid_str), "") or ""),
                            "subcategory_id": str(entry.get("subcategory_id") or sid_str),
                            "price": float(entry.get("price") or 0.0),
                            "active": bool(entry.get("active")),
                            "auto_delivery": bool(entry.get("auto_delivery", False)),
                        }
            except Exception:
                pass

    return sorted(
        lots_by_id.values(),
        key=lambda x: (
            str(x.get("subcategory") or ""),
            int(x["id"]) if str(x.get("id", "")).isdigit() else 0,
        ),
    )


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
    try:
        profile = await asyncio.to_thread(
            fetch_funpay_profile_sync,
            acc.golden_key,
            acc.user_agent,
            False,
            True,
            bool(refresh),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS if "429" in str(exc) else status.HTTP_502_BAD_GATEWAY,
            detail=format_fp_error_msg(exc),
        ) from exc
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
    _patch_lots_cache([res], funpay_id=acc.funpay_id)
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


def _import_source_sync(golden_key: str, user_agent: str, funpay_id: int | None, source: str) -> dict:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    raw = str(source or "").strip()
    if not raw:
        raise ValueError("Укажите ссылку FunPay, ID категории/лота или название (например: Telegram)")

    m_url_cat = re.search(r"/(lots|chips)/(\d+)(?:/trade)?", raw)
    m_url_offer = re.search(r"(?:[?&](?:offer|id)=|offerEdit\?.*?offer=|offer\?.*?id=)(\d+)", raw, re.IGNORECASE)
    m_url_node = re.search(r"[?&]node=(\d+)", raw, re.IGNORECASE)
    is_direct_target = bool(m_url_cat or m_url_offer or m_url_node or raw.lstrip("#").isdigit())

    if is_direct_target:
        sess, direct_uid = get_fp_direct_session(golden_key, user_agent)
        account = get_cached_fp_account(golden_key, user_agent)
        uid = direct_uid
    else:
        account = get_fp_account(golden_key, user_agent)
        sess, direct_uid = get_fp_direct_session(golden_key, user_agent)
        uid = direct_uid or getattr(account, "id", None)

    acct_key = str(uid or funpay_id or getattr(account, "id", None) or "default")
    store_data, store_file = _load_store_json(acct_key)
    all_subcats, full_map, short_map = build_account_subcat_index(account) if account else ([], {}, {})
    by_key_label = {subcat_store_key(sid, k): lbl for k, sid, lbl, _cn, _sn in all_subcats}

    targets: list[tuple[str, int, str]] = []
    direct_offers: list[dict] = []
    requested_offer_id: str | None = m_url_offer.group(1) if m_url_offer else None

    if m_url_node and requested_offer_id:
        # URL формата offerEdit?node=703&offer=56436116 сразу даёт ID категории
        nid = int(m_url_node.group(1))
        targets.append(("lots", nid, by_key_label.get(subcat_store_key(nid, "lots"), "FunPay")))

    def _probe_offer_page(oid: str) -> None:
        nonlocal requested_offer_id
        requested_offer_id = str(oid)
        found_sub = False
        # 1. Пробуем страницу редактирования (доступна и для выключенных лотов, без запроса к главной funpay.com/)
        resp = _get_with_retry(sess, f"https://funpay.com/lots/offerEdit?offer={oid}", timeout=15)
        if resp.status_code == 429:
            raise FunPayRateLimitedError(f"429 Too Many Requests (offerEdit {oid})")
        if resp.status_code == 200 and resp.text:
            soup = BeautifulSoup(resp.text, "html.parser")
            back = soup.find("a", {"class": "js-back-link"})
            if back and back.get("href"):
                mb = re.search(r"/(lots|chips)/(\d+)", str(back["href"]))
                if mb:
                    knd = "chips" if mb.group(1) == "chips" else "lots"
                    sid = int(mb.group(2))
                    targets.append((knd, sid, by_key_label.get(subcat_store_key(sid, knd), back.get_text(" ", strip=True) or "FunPay")))
                    found_sub = True
            node_inp = soup.find("input", {"name": "node_id"})
            if not found_sub and node_inp and str(node_inp.get("value") or "").isdigit():
                sid = int(node_inp["value"])
                targets.append(("lots", sid, by_key_label.get(subcat_store_key(sid, "lots"), "FunPay")))

            offer_inp = soup.find("input", {"name": "offer_id"})
            if offer_inp:
                summary_ru = soup.find("input", {"name": "fields[summary][ru]"}) or soup.find("input", {"name": "fields[summary]"})
                desc_ta = soup.find("textarea", {"name": re.compile(r"desc", re.I)}) or soup.find("textarea")
                title_txt = (
                    (summary_ru.get("value") if summary_ru else "")
                    or (desc_ta.get_text(" ", strip=True) if desc_ta else "")
                    or f"Лот #{oid}"
                )
                price_inp = soup.find("input", {"name": "price"})
                try:
                    pval = float(str(price_inp.get("value") or "0").replace(",", ".")) if price_inp else 0.0
                except ValueError:
                    pval = 0.0
                act_cb = soup.find("input", {"name": "active", "type": "checkbox"})
                sub_title = back.get_text(" ", strip=True) if back else (targets[0][2] if targets else "FunPay")
                sub_id_str = subcat_store_key(targets[0][1], targets[0][0]) if targets else "custom"
                direct_offers.append(
                    {
                        "id": str(oid),
                        "description": str(title_txt).strip(),
                        "title": str(title_txt).strip(),
                        "price": pval,
                        "active": bool(act_cb and act_cb.has_attr("checked")),
                        "auto_delivery": False,
                        "subcategory": sub_title,
                        "subcategory_id": sub_id_str,
                        "subcategory_kind": "lots",
                    }
                )
                return

        # 2. Фоллбэк: публичная страница лота funpay.com/lots/offer?id={oid}
        pub_resp = _get_with_retry(sess, f"https://funpay.com/lots/offer?id={oid}", timeout=15)
        if pub_resp.status_code == 429:
            raise FunPayRateLimitedError(f"429 Too Many Requests (offer {oid})")
        if pub_resp.status_code == 200 and pub_resp.text:
            psoup = BeautifulSoup(pub_resp.text, "html.parser")
            back = psoup.find("a", {"class": "js-back-link"}) or psoup.find("a", href=re.compile(r"/(lots|chips)/\d+"))
            if back and back.get("href"):
                mb = re.search(r"/(lots|chips)/(\d+)", str(back["href"]))
                if mb:
                    knd = "chips" if mb.group(1) == "chips" else "lots"
                    sid = int(mb.group(2))
                    targets.append((knd, sid, by_key_label.get(subcat_store_key(sid, knd), back.get_text(" ", strip=True) or "FunPay")))
            h1 = psoup.find("h1", {"class": re.compile(r"page-header")}) or psoup.find("h1")
            title_txt = h1.get_text(" ", strip=True) if h1 else ""
            if title_txt and "не найден" not in title_txt.lower():
                sub_title = back.get_text(" ", strip=True) if back else (targets[0][2] if targets else "FunPay")
                sub_id_str = subcat_store_key(targets[0][1], targets[0][0]) if targets else "custom"
                direct_offers.append(
                    {
                        "id": str(oid),
                        "description": title_txt,
                        "title": title_txt,
                        "price": 0.0,
                        "active": True,
                        "auto_delivery": False,
                        "subcategory": sub_title,
                        "subcategory_id": sub_id_str,
                        "subcategory_kind": "lots",
                    }
                )

    if m_url_cat:
        knd = "chips" if m_url_cat.group(1) == "chips" else "lots"
        sid = int(m_url_cat.group(2))
        targets.append((knd, sid, by_key_label.get(subcat_store_key(sid, knd), "FunPay")))
    elif m_url_offer:
        if not targets:
            _probe_offer_page(m_url_offer.group(1))
    elif m_url_node:
        nid = int(m_url_node.group(1))
        targets.append(("lots", nid, by_key_label.get(subcat_store_key(nid, "lots"), "FunPay")))
    elif raw.lstrip("#").isdigit():
        num_id = int(raw.lstrip("#"))
        matched_chips = subcat_store_key(num_id, "chips") in by_key_label
        matched_lots = subcat_store_key(num_id, "lots") in by_key_label
        if matched_lots:
            targets.append(("lots", num_id, by_key_label[subcat_store_key(num_id, "lots")]))
        if matched_chips:
            targets.append(("chips", num_id, by_key_label[subcat_store_key(num_id, "chips")]))
        if not targets:
            # Для длинных ID (offer ID >= 100000) сначала проверяем как конкретный лот
            if num_id >= 100000:
                _probe_offer_page(str(num_id))
            if not targets and not direct_offers:
                ok_l, _, _, _ = fetch_subcat_lots_sync(sess, num_id, "FunPay", kind="lots", delay_sec=0.05, raise_on_429=True)
                if ok_l:
                    targets.append(("lots", num_id, "FunPay"))
                else:
                    ok_c, _, _, _ = fetch_subcat_lots_sync(sess, num_id, "FunPay", kind="chips", delay_sec=0.05, raise_on_429=True)
                    if ok_c:
                        targets.append(("chips", num_id, "FunPay"))
                    elif num_id < 100000:
                        _probe_offer_page(str(num_id))
    else:
        norm = _normalize_cat_text(raw)
        exact = full_map.get(norm) or short_map.get(norm) or []
        for knd, sid, lbl in exact:
            targets.append((knd, sid, lbl))
        if not targets:
            for knd, sid, lbl, cname, sname in all_subcats:
                hay = _normalize_cat_text(f"{lbl} {cname} {sname}")
                if norm and norm in hay:
                    targets.append((knd, sid, lbl))
        targets = targets[:25]

    if not targets and not direct_offers:
        raise ValueError(f"Не удалось найти категорию или лот по «{raw}». Вставьте ссылку вида https://funpay.com/lots/offer?id=ID или /lots/ID/trade.")

    dedup_targets = list(dict.fromkeys(targets))
    imported_subcats: list[str] = []
    imported_lots_count = 0
    matched_lots: list[dict] = []

    for knd, sid, lbl in dedup_targets:
        skey = subcat_store_key(sid, knd)
        ok, resolved_kind, resolved_sub, chunk = fetch_subcat_lots_sync(sess, sid, lbl, kind=knd, delay_sec=0.1, raise_on_429=True)
        if not ok:
            continue
        final_sub = resolved_sub if resolved_sub not in ("FunPay", "Ваши предложения", "Мои предложения", "") else lbl
        store_data["subcats"][skey] = final_sub
        store_data["lots_by_subcat"][skey] = chunk
        store_data.get("probed_empty", {}).pop(skey, None)
        imported_subcats.append(final_sub)
        imported_lots_count += len(chunk)
        matched_lots.extend(chunk)

    if direct_offers:
        for item in direct_offers:
            skey = str(item.get("subcategory_id") or "custom")
            store_data["subcats"].setdefault(skey, item.get("subcategory") or "FunPay")
            existing = list(store_data["lots_by_subcat"].get(skey) or [])
            if not any(str(x.get("id")) == str(item["id"]) for x in existing):
                existing.append(item)
                store_data["lots_by_subcat"][skey] = existing
                imported_lots_count += 1
            imported_subcats.append(str(item.get("subcategory") or "FunPay"))

    if requested_offer_id:
        exact_hit = [
            x for x in (matched_lots + direct_offers) if str(x.get("id")) == str(requested_offer_id)
        ]
        if exact_hit:
            matched_lots = [{**exact_hit[0], "title": str(exact_hit[0].get("description") or exact_hit[0].get("title") or f"Лот #{requested_offer_id}")}]
    else:
        matched_lots = [
            {**x, "title": str(x.get("description") or x.get("title") or f"Лот #{x.get('id')}")}
            for x in matched_lots
        ]

    unique_subcats = list(dict.fromkeys(imported_subcats))
    merged = _save_and_publish_store(store_file, store_data, funpay_id=funpay_id)
    return {
        "ok": True,
        "imported_subcats": unique_subcats,
        "added_lots_count": imported_lots_count,
        "total_lots_count": len(merged),
        "is_single_offer": bool(requested_offer_id and len(matched_lots) == 1),
        "matched_lots": matched_lots,
        "lots": merged,
        "message": (
            f"Найдено лотов: {len(matched_lots) or imported_lots_count} ({', '.join(unique_subcats[:4])})"
            if (matched_lots or imported_lots_count)
            else f"Категории проверены ({', '.join(unique_subcats[:4]) or 'нет лотов'}), но на аккаунте там 0 лотов."
        ),
    }


@router.post("/import-source")
async def import_lot_source(
    body: ImportLotSourceRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    try:
        res = await asyncio.to_thread(
            _import_source_sync, acc.golden_key, acc.user_agent, acc.funpay_id, body.source
        )
    except FunPayRateLimitedError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=format_fp_error_msg(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=format_fp_error_msg(exc, "Ошибка импорта с FunPay")) from exc

    await sio.emit("lots_update", {"action": "import", "total_lots_count": res["total_lots_count"]})
    return res


@router.get("/discover-status")
async def get_lots_discover_status() -> dict:
    return dict(_discover_state)


async def _run_lots_discovery_job(
    golden_key: str,
    user_agent: str,
    funpay_id: int | None,
    mode: str,
    only_unscanned: bool,
) -> None:
    import time  # noqa: PLC0415

    global _discover_state
    try:
        account = await asyncio.to_thread(get_fp_account, golden_key, user_agent, True)
        sess, _csrf, uid, _uname = await asyncio.to_thread(get_fp_http_session, golden_key, user_agent)
        acct_key = str(uid or funpay_id or getattr(account, "id", None) or "default")
        store_data, store_file = _load_store_json(acct_key)

        _discover_state["phase"] = "Собираем категории из истории продаж FunPay..."
        sell_names, hist_done = await asyncio.to_thread(_collect_sell_subcat_names, account, None, 35)
        if hist_done:
            store_data["sells_history_done"] = True

        all_subcats, full_map, short_map = build_account_subcat_index(account)
        if sell_names and all_subcats:
            for raw_name in sell_names:
                norm = _normalize_cat_text(raw_name)
                matched = full_map.get(norm)
                if not matched:
                    sh = short_map.get(norm) or []
                    if len(sh) == 1:
                        matched = sh
                for mk, msid, mlbl in matched or []:
                    skey = subcat_store_key(msid, mk)
                    if skey not in store_data["subcats"]:
                        store_data["subcats"][skey] = mlbl

        priority_tokens = (
            "telegram", "телеграм", "tiktok", "youtube", "instagram", "twitch",
            "vk", "discord", "roblox", "роблокс", "steam", "стим", "услуг", "подпис",
            "аренд", "звёзд", "stars", "boost", "буст",
        )
        priority_queue: list[tuple[str, int, str]] = []
        rest_queue: list[tuple[str, int, str]] = []
        seen_keys: set[str] = set()
        now_ts = time.time()

        # 1. Сначала известные категории аккаунта + связанные категории
        for skey, sname in list(store_data["subcats"].items()):
            sk_kind, sk_id = parse_subcat_store_key(skey)
            if sk_id is not None and skey not in seen_keys:
                seen_keys.add(skey)
                priority_queue.append((sk_kind, sk_id, str(sname or "FunPay")))

        # 2. Все категории из каталога FunPay
        for knd, sid, lbl, cname, sname in all_subcats:
            skey = subcat_store_key(sid, knd)
            if skey in seen_keys:
                continue
            if only_unscanned and (now_ts - float(store_data.get("probed_empty", {}).get(skey) or 0)) < 86400:
                continue
            seen_keys.add(skey)
            low = f"{cname} {sname} {lbl}".lower()
            is_pri = any(tok in low for tok in priority_tokens)
            if mode == "services" and not is_pri:
                continue
            if is_pri:
                priority_queue.append((knd, sid, lbl))
            else:
                rest_queue.append((knd, sid, lbl))

        queue = priority_queue + rest_queue
        _discover_state["total_subcats"] = len(queue)
        _discover_state["checked_subcats"] = 0
        found_subcats_cnt = sum(1 for v in (store_data.get("lots_by_subcat") or {}).values() if v)
        _discover_state["found_subcats"] = found_subcats_cnt

        unsaved_steps = 0
        idx = 0
        while idx < len(queue):
            if _discover_state.get("stop_requested"):
                _discover_state["message"] = "Поиск остановлен пользователем."
                break
            knd, sid, lbl = queue[idx]
            skey = subcat_store_key(sid, knd)
            _discover_state["phase"] = f"Проверяем: {lbl}"

            try:
                ok, _rknd, resolved_sub, chunk = await asyncio.to_thread(
                    fetch_subcat_lots_sync, sess, sid, lbl, knd, 0.30, True
                )
            except FunPayRateLimitedError:
                for sec in range(30, 0, -1):
                    if _discover_state.get("stop_requested"):
                        break
                    _discover_state["phase"] = f"Лимит FunPay (429) — пауза {sec} сек..."
                    await asyncio.sleep(1.0)
                continue
            except Exception:
                ok, resolved_sub, chunk = False, lbl, []

            if ok:
                final_sub = resolved_sub if resolved_sub not in ("FunPay", "Ваши предложения", "Мои предложения", "") else lbl
                if chunk:
                    store_data["subcats"][skey] = final_sub
                    store_data["lots_by_subcat"][skey] = chunk
                    store_data.get("probed_empty", {}).pop(skey, None)
                    found_subcats_cnt = sum(1 for v in store_data["lots_by_subcat"].values() if v)
                    _discover_state["found_subcats"] = found_subcats_cnt
                    merged = _save_and_publish_store(store_file, store_data, funpay_id=funpay_id)
                    _discover_state["total_lots"] = len(merged)
                    await sio.emit("lots_update", {"action": "discover", "total_lots_count": len(merged)})
                else:
                    if skey not in store_data["subcats"]:
                        store_data["probed_empty"][skey] = time.time()
                    else:
                        store_data["lots_by_subcat"][skey] = []

            idx += 1
            unsaved_steps += 1
            _discover_state["checked_subcats"] = idx
            if unsaved_steps >= 25:
                merged = _save_and_publish_store(store_file, store_data, funpay_id=funpay_id)
                _discover_state["total_lots"] = len(merged)
                unsaved_steps = 0

        merged = _save_and_publish_store(store_file, store_data, funpay_id=funpay_id)
        _discover_state["total_lots"] = len(merged)
        if not _discover_state.get("stop_requested"):
            _discover_state["message"] = f"Готово! Проверено категорий: {_discover_state['checked_subcats']}, найдено лотов: {len(merged)}"
        await sio.emit("lots_update", {"action": "discover_done", "total_lots_count": len(merged)})
    except Exception as exc:
        _discover_state["last_error"] = str(exc)
        _discover_state["message"] = f"Ошибка глубокого поиска: {exc}"
    finally:
        _discover_state["running"] = False
        _discover_state["finished_at"] = time.time()
        _discover_state["stop_requested"] = False


@router.post("/discover")
async def discover_all_lots(
    body: DiscoverLotsRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    import time  # noqa: PLC0415

    global _discover_task, _discover_state
    req = body or DiscoverLotsRequest()
    if req.stop:
        if _discover_state.get("running"):
            _discover_state["stop_requested"] = True
            _discover_state["phase"] = "Останавливаем поиск..."
        return dict(_discover_state)

    if _discover_state.get("running") and _discover_task and not _discover_task.done():
        return dict(_discover_state)

    acc = await _get_active_fp_account(db)
    mode = req.mode if req.mode in ("all", "services") else "all"
    _discover_state.update(
        {
            "running": True,
            "started_at": time.time(),
            "finished_at": 0.0,
            "phase": "Запуск глубокого поиска категорий FunPay...",
            "mode": mode,
            "total_subcats": 0,
            "checked_subcats": 0,
            "found_subcats": 0,
            "total_lots": len(load_cached_lots_snapshot()),
            "message": "",
            "last_error": "",
            "stop_requested": False,
        }
    )
    _discover_task = asyncio.create_task(
        _run_lots_discovery_job(acc.golden_key, acc.user_agent, acc.funpay_id, mode, req.only_unscanned)
    )
    return dict(_discover_state)

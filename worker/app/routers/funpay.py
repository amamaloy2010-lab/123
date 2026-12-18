import asyncio
from datetime import datetime, timezone
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.funpay_session import FunPayUnavailable, get_fp_account, get_fp_http_session
from app.models import FunPayAccount
from app.security import require_worker_auth

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/funpay",
    tags=["funpay"],
    dependencies=[Depends(require_worker_auth)],
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)


class FunPayConnectRequest(BaseModel):
    golden_key: str
    user_agent: str = DEFAULT_USER_AGENT


class FunPayLotItem(BaseModel):
    id: str
    description: str
    price: float
    active: bool
    auto_delivery: bool
    subcategory: str = ""


class FunPayProfileResponse(BaseModel):
    funpay_username: str
    funpay_id: int | None = None
    balance: float
    total_lots_count: int = 0
    active_lots_count: int
    global_hidden: bool = False
    is_active: bool
    last_sync: str | None = None
    rating: str = ""
    reviews_count: int = 0
    avatar_url: str = ""
    today_revenue: float = 0.0
    today_orders: int = 0
    active_orders_count: int = 0
    available_balance: float | None = None
    frozen_balance: float | None = None
    withdraw_balance: dict | None = None


def _extract_withdraw_balance(
    account,
    b_html: str,
    lots: list[dict],
    total_rub_fallback: float,
) -> dict | None:
    """Extracts total/available/frozen balance in RUB/USD/EUR from FunPay."""
    from bs4 import BeautifulSoup  # noqa: PLC0415
    from app.core.hold_tracker import save_withdraw_balance  # noqa: PLC0415

    total_rub = float(total_rub_fallback or 0.0)
    available_rub: float | None = None
    total_usd = 0.0
    available_usd: float | None = None
    total_eur = 0.0
    available_eur: float | None = None

    def _f(val) -> float | None:
        if val is None or str(val).strip() == "":
            return None
        try:
            return float(str(val).replace(" ", "").replace("\xa0", "").replace(",", "."))
        except Exception:
            return None

    try:
        soup = BeautifulSoup(b_html or "", "html.parser")
        sel = soup.find("select", {"name": "method"})
        if sel and sel.get("data-balance-rub") is not None:
            tr = _f(sel.get("data-balance-total-rub"))
            ar = _f(sel.get("data-balance-rub"))
            if tr is not None:
                total_rub = tr
            if ar is not None:
                available_rub = ar
            tu = _f(sel.get("data-balance-total-usd"))
            au = _f(sel.get("data-balance-usd"))
            te = _f(sel.get("data-balance-total-eur"))
            ae = _f(sel.get("data-balance-eur"))
            if tu is not None:
                total_usd = tu
            if au is not None:
                available_usd = au
            if te is not None:
                total_eur = te
            if ae is not None:
                available_eur = ae
    except Exception:
        pass

    if available_rub is None:
        candidate_lot_ids: list[int] = []
        for item in lots or []:
            lid = str(item.get("id") or "").strip()
            if lid.isdigit():
                candidate_lot_ids.append(int(lid))
                break
        candidate_lot_ids.append(18853876)
        for lot_id in candidate_lot_ids:
            try:
                bal = account.get_balance(lot_id=lot_id)
                total_rub = float(getattr(bal, "total_rub", total_rub) or 0.0)
                available_rub = float(getattr(bal, "available_rub", 0.0) or 0.0)
                total_usd = float(getattr(bal, "total_usd", 0.0) or 0.0)
                available_usd = float(getattr(bal, "available_usd", 0.0) or 0.0)
                total_eur = float(getattr(bal, "total_eur", 0.0) or 0.0)
                available_eur = float(getattr(bal, "available_eur", 0.0) or 0.0)
                break
            except Exception:
                continue

    if available_rub is None and total_rub <= 0:
        return None

    frozen_rub = max(0.0, round(total_rub - available_rub, 2)) if available_rub is not None else None
    wb = save_withdraw_balance({
        "total_rub": total_rub,
        "available_rub": available_rub,
        "frozen_rub": frozen_rub,
        "total_usd": total_usd,
        "available_usd": available_usd,
        "total_eur": total_eur,
        "available_eur": available_eur,
    })
    set_cache("withdraw_balance", wb)
    return wb


def _parse_rating_and_reviews(html: str) -> tuple[str, int]:
    rating = ""
    reviews_count = 0
    m_rating = re.search(r'class="big"[^>]*>\s*([0-9]+(?:[.,][0-9]+)?)\s*<', html)
    if m_rating:
        rating = m_rating.group(1).replace(",", ".")
    m_rev = re.search(r'(\d+)\s+отзыв', html)
    if m_rev:
        reviews_count = int(m_rev.group(1))
    return rating, reviews_count


def _detect_global_hidden(account, profile_html: str) -> bool:
    """
    Определяет состояние глобального переключателя «Скрыть мои предложения».
    Источник:
      1) Страница настроек аккаунта FunPay (/account/settings): чекбокс `hide_lots` / `hidden`
         с атрибутом `checked` (FunPayAPI не имеет отдельного поля для этого переключателя,
         поэтому запрашиваем страницу настроек через авторизованную сессию account.method).
      2) Запасной маркер на странице профиля (/users/{id}/) — баннер скрытия предложений.
    """
    try:
        resp = account.method("get", "account/settings", {}, {})
        settings_html = resp.text if hasattr(resp, "text") else str(resp or "")
        # Ищем input с name="hide_lots" или рядом с текстом "Скрыть мои предложения"
        if re.search(
            r'<input[^>]*name=["\']hide_lots["\'][^>]*checked',
            settings_html,
            re.IGNORECASE,
        ) or re.search(
            r'checked[^>]*name=["\']hide_lots["\']',
            settings_html,
            re.IGNORECASE,
        ):
            return True
    except Exception:
        pass

    lower_profile = (profile_html or "").lower()
    if "скрыты" in lower_profile and "предложения" in lower_profile:
        return True
    return False


def _parse_lots_from_profile_and_trade(
    golden_key: str,
    user_agent: str,
    account,
    user_profile,
    profile_html: str = "",
    sells_list: list | None = None,
) -> list[dict]:
    """
    Собирает полный список лотов продавца (включая неактивные active=False и статус автовыдачи).
    Параллельно загружает /lots/{id}/trade через keep-alive Session (в ~10 раз быстрее).
    """
    import json  # noqa: PLC0415
    import time  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415
    from bs4 import BeautifulSoup  # noqa: PLC0415

    sess, _csrf, uid, _uname = get_fp_http_session(golden_key, user_agent)
    acct_key = str(uid or getattr(account, "id", None) or "default")
    data_dir = Path(__file__).resolve().parent.parent.parent / "data"
    store_file = data_dir / f"lots_store_{acct_key}.json"
    legacy_subcats_file = data_dir / "known_subcats.json"

    store_subcats: dict[int, str] = {}
    lots_by_subcat: dict[str, list[dict]] = {}

    if store_file.exists():
        try:
            raw_store = json.loads(store_file.read_text(encoding="utf-8"))
            if isinstance(raw_store, dict):
                for k, v in (raw_store.get("subcats") or {}).items():
                    if str(k).isdigit():
                        store_subcats[int(k)] = str(v or "FunPay")
                for k, lst in (raw_store.get("lots_by_subcat") or {}).items():
                    if isinstance(lst, list):
                        lots_by_subcat[str(k)] = lst
        except Exception:
            pass
    elif legacy_subcats_file.exists():
        try:
            saved_map = json.loads(legacy_subcats_file.read_text(encoding="utf-8"))
            if isinstance(saved_map, dict):
                for k, v in saved_map.items():
                    if str(k).isdigit():
                        store_subcats[int(k)] = str(v or "FunPay")
        except Exception:
            pass

    lots_by_id: dict[str, dict] = {}
    subcats: dict[int, str] = dict(store_subcats)

    if user_profile is not None:
        try:
            for lot in user_profile.get_lots() or []:
                lid = str(getattr(lot, "id", ""))
                if not lid:
                    continue
                sub_obj = getattr(lot, "subcategory", None)
                sub_id = getattr(sub_obj, "id", None)
                sub_name = str(getattr(sub_obj, "name", "") or "")
                if sub_id:
                    subcats.setdefault(int(sub_id), sub_name or "FunPay")
                lot_html = str(getattr(lot, "html", "") or "")
                is_active = "warning" not in lot_html.lower() and "disabled" not in lot_html.lower() and "inactive" not in lot_html.lower()
                has_auto = "auto-dlv" in lot_html.lower() or "автовыдача" in lot_html.lower()
                lots_by_id[lid] = {
                    "id": lid,
                    "description": str(getattr(lot, "description", None) or getattr(lot, "title", "") or f"Лот #{lid}"),
                    "price": float(getattr(lot, "price", 0.0) or 0.0),
                    "active": is_active,
                    "auto_delivery": has_auto,
                    "subcategory": sub_name,
                    "subcategory_id": str(sub_id) if sub_id else "",
                }
        except Exception:
            pass

    for m in re.finditer(r"/lots/(\d+)(?:/trade)?", profile_html or ""):
        subcats.setdefault(int(m.group(1)), "FunPay")

    # Добавляем категории из истории продаж (если все лоты в категории выключены и скрыты из профиля)
    if sells_list and hasattr(account, "categories"):
        sell_names = {str(getattr(s, "subcategory_name", "") or "") for s in sells_list if getattr(s, "subcategory_name", None)}
        if sell_names:
            for cat in getattr(account, "categories", []) or []:
                cname = getattr(cat, "name", "")
                for sc in cat.get_subcategories() or []:
                    full_name = f"{cname}, {getattr(sc, 'name', '')}"
                    if full_name in sell_names or getattr(sc, "name", "") in sell_names:
                        subcats.setdefault(int(sc.id), full_name)

    def _fetch_subcat(sub_id: int, sub_name: str) -> tuple[bool, str, list[dict]]:
        found: list[dict] = []
        try:
            time.sleep(0.35)
            resp = sess.get(f"https://funpay.com/lots/{sub_id}/trade", timeout=15)
            if resp.status_code == 429:
                time.sleep(1.8)
                resp = sess.get(f"https://funpay.com/lots/{sub_id}/trade", timeout=15)
            if resp.status_code != 200 or not resp.text:
                return False, sub_name, found
            soup = BeautifulSoup(resp.text, "html.parser")
            back_link = soup.find("a", {"class": "js-back-link"})
            cat_title = soup.find("h1")
            if back_link and back_link.get_text(" ", strip=True):
                resolved_sub = back_link.get_text(" ", strip=True)
            elif sub_name and sub_name not in ("FunPay", "Ваши предложения"):
                resolved_sub = sub_name
            elif cat_title:
                resolved_sub = cat_title.get_text(strip=True)
            else:
                resolved_sub = "FunPay"

            # Проверяем, что это реально страница trade продавца (а не заглушка/ошибка)
            if not back_link and not soup.find("div", {"class": "tc"}) and not soup.find("a", {"class": "tc-item"}):
                return False, resolved_sub, found

            for offer in soup.find_all("a", {"class": "tc-item"}):
                offer_id = offer.get("data-offer")
                if not offer_id:
                    href = str(offer.get("href") or "")
                    m_id = re.search(r"(?:offer|id)=(\d+)", href)
                    offer_id = m_id.group(1) if m_id else ""
                if not offer_id:
                    continue
                lid = str(offer_id)
                classes = [c.lower() for c in (offer.get("class") or [])]
                raw_html = str(offer)
                is_active = "warning" not in classes and "disabled" not in classes
                has_auto = "auto-dlv" in raw_html.lower() or "автовыдача" in raw_html.lower()
                desc_el = offer.find("div", {"class": "tc-desc-text"})
                desc_txt = desc_el.get_text(" ", strip=True) if desc_el else ""
                price_val = 0.0
                price_el = offer.find("div", {"class": "tc-price"})
                if price_el:
                    raw_s = price_el.get("data-s")
                    if raw_s is not None:
                        try:
                            price_val = float(raw_s)
                        except ValueError:
                            price_val = 0.0
                    else:
                        m_p = re.search(r"([0-9]+(?:[.,][0-9]+)?)", price_el.get_text(" ", strip=True).replace(" ", ""))
                        if m_p:
                            price_val = float(m_p.group(1).replace(",", "."))
                found.append(
                    {
                        "id": lid,
                        "description": desc_txt or f"Лот #{lid}",
                        "price": price_val,
                        "active": is_active,
                        "auto_delivery": has_auto,
                        "subcategory": resolved_sub,
                        "subcategory_id": str(sub_id),
                    }
                )
            return True, resolved_sub, found
        except Exception:
            return False, sub_name, found

    for sub_id in sorted(subcats.keys()):
        sub_name = subcats[sub_id]
        ok, resolved_sub, chunk = _fetch_subcat(sub_id, sub_name)
        if resolved_sub and resolved_sub != "Ваши предложения":
            subcats[sub_id] = resolved_sub
        if ok:
            lots_by_subcat[str(sub_id)] = chunk

    # Собираем итоговую карту лотов из сохранённых по категориям (гарантия что ничего не пропадёт при 429)
    for sid_str, cat_lots in lots_by_subcat.items():
        for entry in cat_lots:
            lid = str(entry["id"])
            prev = lots_by_id.get(lid, {})
            lots_by_id[lid] = {
                "id": lid,
                "description": entry.get("description") or prev.get("description") or f"Лот #{lid}",
                "price": entry.get("price") if (entry.get("price") or 0) > 0 else prev.get("price", 0.0),
                "active": bool(entry.get("active", False)),
                "auto_delivery": bool(entry.get("auto_delivery") or prev.get("auto_delivery", False)),
                "subcategory": entry.get("subcategory") or subcats.get(int(sid_str), "") or prev.get("subcategory", ""),
                "subcategory_id": sid_str,
            }

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        store_file.write_text(
            json.dumps(
                {
                    "subcats": {str(k): v for k, v in subcats.items()},
                    "lots_by_subcat": lots_by_subcat,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass

    return sorted(
        lots_by_id.values(),
        key=lambda x: (
            str(x.get("subcategory") or ""),
            int(x["id"]) if str(x.get("id", "")).isdigit() else 0,
        ),
    )


def fetch_funpay_profile_sync(
    golden_key: str,
    user_agent: str,
    force_refresh: bool = False,
    include_lots: bool = True,
) -> dict:
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    from app.funpay_session import FunPayUnavailable  # noqa: PLC0415

    try:
        account = get_fp_account(golden_key, user_agent, force_refresh=force_refresh)
        sess, _csrf, uid, _uname = get_fp_http_session(
            golden_key, user_agent, force_refresh=force_refresh
        )
    except FunPayUnavailable as exc:
        # FunPay недоступен (breaker открыт) — отдаём кэш, не блокируем UI
        raise FunPayUnavailable(str(exc)) from exc

    balance_rub = float(getattr(account, "total_balance", 0.0) or 0.0)
    rating = ""
    reviews_count = 0
    avatar_url = ""
    profile_html = ""
    user_profile = None
    sells_list = []

    def _get_user():
        if getattr(account, "id", None):
            return account.get_user(account.id)
        return None

    def _get_balance_html():
        return sess.get("https://funpay.com/account/balance", timeout=15).text

    def _get_sells():
        _, sells = account.get_sells()
        return sells or []

    b_html = ""
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_user = pool.submit(_get_user)
        f_bal = pool.submit(_get_balance_html)
        f_sells = pool.submit(_get_sells)
        try:
            user_profile = f_user.result()
            if user_profile is not None:
                avatar_url = str(getattr(user_profile, "profile_photo", "") or "")
                profile_html = str(getattr(user_profile, "html", "") or "")
                rating, reviews_count = _parse_rating_and_reviews(profile_html)
        except Exception:
            pass
        try:
            b_html = f_bal.result()
            m_val = re.search(r'class=["\'][^"\']*balances-value[^"\']*["\'][^>]*>\s*([0-9\s.,]+)', b_html)
            if m_val:
                balance_rub = float(m_val.group(1).replace(" ", "").replace("\xa0", "").replace(",", "."))
            else:
                m_bal = re.search(r'class=["\'][^"\']*badge-balance[^"\']*["\'][^>]*>\s*([0-9\s.,]+)', b_html)
                if m_bal:
                    balance_rub = float(m_bal.group(1).replace(" ", "").replace("\xa0", "").replace(",", "."))
        except Exception:
            pass
        try:
            sells_list = f_sells.result()
        except Exception:
            pass

    global_hidden = "скрыты" in (profile_html or "").lower() and "предложения" in (profile_html or "").lower()
    if not global_hidden:
        global_hidden = _detect_global_hidden(account, profile_html)
    lots: list[dict] = []
    if include_lots:
        lots = _parse_lots_from_profile_and_trade(
            golden_key, user_agent, account, user_profile, profile_html, sells_list
        )
    else:
        cached_lots = get_cache("lots")
        if isinstance(cached_lots, dict) and isinstance(cached_lots.get("lots"), list):
            lots = cached_lots["lots"]
    total_lots_count = len(lots)
    active_lots_count = sum(1 for item in lots if item.get("active"))

    # Выручка сегодня и заказы в работе
    today_revenue = 0.0
    today_orders = 0
    active_orders_count = 0
    today_date = datetime.now(timezone.utc).astimezone().date()
    for s in sells_list[:100]:
        st_name = str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))).upper()
        if "PAID" in st_name:
            active_orders_count += 1
        dt = getattr(s, "date", None)
        is_today = hasattr(dt, "date") and dt.date() == today_date
        if is_today and "REFUND" not in st_name:
            today_orders += 1
            today_revenue += float(getattr(s, "price", 0.0) or 0.0)

    withdraw_balance = _extract_withdraw_balance(account, b_html, lots, balance_rub)
    if withdraw_balance and float(withdraw_balance.get("total_rub") or 0.0) > 0 and balance_rub <= 0:
        balance_rub = float(withdraw_balance["total_rub"])

    return {
        "username": str(getattr(account, "username", "") or ""),
        "id": getattr(account, "id", None),
        "balance": round(balance_rub, 2),
        "available_balance": withdraw_balance.get("available_rub") if withdraw_balance else None,
        "frozen_balance": withdraw_balance.get("frozen_rub") if withdraw_balance else None,
        "withdraw_balance": withdraw_balance,
        "total_lots_count": total_lots_count,
        "active_lots_count": active_lots_count,
        "global_hidden": global_hidden,
        "rating": rating,
        "reviews_count": reviews_count,
        "avatar_url": avatar_url,
        "today_revenue": round(today_revenue, 2),
        "today_orders": today_orders,
        "active_orders_count": active_orders_count,
        "lots": lots,
    }


@router.post("/connect", response_model=FunPayProfileResponse)
async def connect_funpay_account(
    body: FunPayConnectRequest,
    db: AsyncSession = Depends(get_db),
) -> FunPayProfileResponse:
    golden_key = body.golden_key.strip()
    user_agent = body.user_agent.strip() or DEFAULT_USER_AGENT

    try:
        profile = await asyncio.to_thread(
            fetch_funpay_profile_sync, golden_key, user_agent
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Не удалось авторизоваться в FunPay: {exc}",
        ) from exc

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()

    if acc is None:
        acc = FunPayAccount(
            worker_key=settings.worker_key,
            golden_key=golden_key,
            user_agent=user_agent,
            funpay_username=profile["username"],
            funpay_id=profile["id"],
            balance=profile["balance"],
            active_lots_count=profile["active_lots_count"],
            last_sync=now,
            is_active=True,
        )
        db.add(acc)
    else:
        acc.golden_key = golden_key
        acc.user_agent = user_agent
        acc.funpay_username = profile["username"]
        acc.funpay_id = profile["id"]
        acc.balance = profile["balance"]
        acc.active_lots_count = profile["active_lots_count"]
        acc.last_sync = now
        acc.is_active = True

    await db.commit()
    await db.refresh(acc)

    resp = FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        total_lots_count=profile["total_lots_count"],
        active_lots_count=acc.active_lots_count,
        global_hidden=profile["global_hidden"],
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
        rating=profile["rating"],
        reviews_count=profile["reviews_count"],
        avatar_url=profile["avatar_url"],
        today_revenue=profile["today_revenue"],
        today_orders=profile["today_orders"],
        active_orders_count=profile["active_orders_count"],
        available_balance=profile.get("available_balance"),
        frozen_balance=profile.get("frozen_balance"),
        withdraw_balance=profile.get("withdraw_balance"),
    )
    set_cache("profile", resp.model_dump())
    set_cache(
        "lots",
        {
            "total_lots_count": profile["total_lots_count"],
            "active_lots_count": acc.active_lots_count,
            "global_hidden": profile["global_hidden"],
            "lots": profile["lots"],
        },
    )

    try:
        from app.routers.chats import _sync_chats_from_funpay  # noqa: PLC0415
        from app.routers.orders import _fetch_orders_sync  # noqa: PLC0415
        from app.sockets import sio  # noqa: PLC0415

        chats_res, orders_res = await asyncio.wait_for(
            asyncio.gather(
                asyncio.to_thread(_sync_chats_from_funpay, golden_key, user_agent),
                asyncio.to_thread(_fetch_orders_sync, golden_key, user_agent),
                return_exceptions=True,
            ),
            timeout=10.0,
        )
        if isinstance(chats_res, list):
            set_cache("chats", chats_res)
            await sio.emit("chats_update", {"chats": chats_res})
        if isinstance(orders_res, list):
            set_cache("orders", orders_res)
            await sio.emit("orders_update", {"orders": orders_res})
    except Exception:
        pass

    return resp


@router.get("/profile", response_model=FunPayProfileResponse)
async def get_funpay_profile(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> FunPayProfileResponse:
    if not refresh:
        cached = get_cache("profile", max_age_seconds=60.0)
        if cached is not None:
            return FunPayProfileResponse(**cached)

    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="FunPay аккаунт ещё не подключён",
        )

    cached_prof = get_cache("funpay_profile") or {}
    total_lots_count = cached_prof.get("total_lots_count", acc.active_lots_count)
    global_hidden = cached_prof.get("global_hidden", False)
    rating = cached_prof.get("rating", "")
    reviews_count = cached_prof.get("reviews_count", 0)
    avatar_url = cached_prof.get("avatar_url", "")
    today_revenue = cached_prof.get("today_revenue", 0.0)
    today_orders = cached_prof.get("today_orders", 0)
    active_orders_count = cached_prof.get("active_orders_count", 0)
    from app.core.hold_tracker import get_withdraw_balance  # noqa: PLC0415

    withdraw_balance = cached_prof.get("withdraw_balance") or get_cache("withdraw_balance") or get_withdraw_balance()
    if acc.is_active:
        try:
            profile = await asyncio.to_thread(
                fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
            )
            acc.funpay_username = profile["username"]
            acc.funpay_id = profile["id"]
            if profile["balance"] > 0 or not acc.balance:
                acc.balance = profile["balance"]
            acc.active_lots_count = profile["active_lots_count"]
            acc.last_sync = datetime.now(timezone.utc)
            total_lots_count = profile["total_lots_count"] or total_lots_count
            global_hidden = profile["global_hidden"]
            rating = profile["rating"] or rating
            reviews_count = profile["reviews_count"] or reviews_count
            avatar_url = profile["avatar_url"] or avatar_url
            today_revenue = profile["today_revenue"]
            today_orders = profile["today_orders"]
            active_orders_count = profile["active_orders_count"]
            withdraw_balance = profile.get("withdraw_balance") or withdraw_balance
            set_cache("funpay_profile", {
                "total_lots_count": total_lots_count,
                "global_hidden": global_hidden,
                "rating": rating,
                "reviews_count": reviews_count,
                "avatar_url": avatar_url,
                "today_revenue": today_revenue,
                "today_orders": today_orders,
                "active_orders_count": active_orders_count,
                "withdraw_balance": withdraw_balance,
            })
            await db.commit()
        except FunPayUnavailable as exc:
            # FunPay недоступен — отдаём то, что есть в БД/кэше.
            # UI не должен «висеть» на бесконечном обновлении.
            logger.warning("Профиль FunPay из кэша (сервис недоступен): %s", exc)
        except Exception as exc:
            logger.debug("Профиль FunPay: ошибка обновления (%s)", exc)

    resp = FunPayProfileResponse(
        funpay_username=acc.funpay_username,
        funpay_id=acc.funpay_id,
        balance=acc.balance,
        total_lots_count=total_lots_count,
        active_lots_count=acc.active_lots_count,
        global_hidden=global_hidden,
        is_active=acc.is_active,
        last_sync=acc.last_sync.isoformat() if acc.last_sync else None,
        rating=rating,
        reviews_count=reviews_count,
        avatar_url=avatar_url,
        today_revenue=today_revenue,
        today_orders=today_orders,
        active_orders_count=active_orders_count,
        available_balance=withdraw_balance.get("available_rub") if withdraw_balance else None,
        frozen_balance=withdraw_balance.get("frozen_rub") if withdraw_balance else None,
        withdraw_balance=withdraw_balance,
    )
    set_cache("profile", resp.model_dump())
    return resp


async def _get_active_account(db: AsyncSession) -> FunPayAccount:
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный FunPay аккаунт не найден",
        )
    return acc


def _fetch_sells_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    _, sells = account.get_sells()
    return [
        {
            "id": str(getattr(s, "id", "")),
            "description": str(getattr(s, "description", "")),
            "price": float(getattr(s, "price", 0.0) or 0.0),
            "buyer": str(getattr(s, "buyer_username", "")),
            "status": str(
                getattr(getattr(s, "status", ""), "name", getattr(s, "status", ""))
            ),
            "date": str(getattr(s, "date_text", "")),
        }
        for s in (sells or [])[:30]
    ]


def _fetch_chats_sync(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    chats = account.request_chats()
    return [
        {
            "id": str(getattr(c, "id", "")),
            "name": str(getattr(c, "name", "")),
            "last_message": str(getattr(c, "last_message_text", "")),
            "unread": bool(getattr(c, "unread", False)),
        }
        for c in (chats or [])[:30]
    ]


@router.get("/orders")
async def get_funpay_orders(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_sells_sync, acc.golden_key, acc.user_agent)


@router.get("/chats")
async def get_funpay_chats(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(_fetch_chats_sync, acc.golden_key, acc.user_agent)


@router.get("/lots", response_model=list[FunPayLotItem])
async def get_funpay_lots(db: AsyncSession = Depends(get_db)) -> list[FunPayLotItem]:
    acc = await _get_active_account(db)
    profile = await asyncio.to_thread(
        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
    )
    return [FunPayLotItem(**item) for item in profile["lots"]]


@router.delete("/disconnect")
@router.post("/disconnect")
async def disconnect_funpay_account(
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await db.execute(
        delete(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    await db.commit()
    set_cache("profile", None)
    set_cache("funpay_profile", None)
    return {"status": "disconnected"}


def _fetch_unreplied_reviews_sync(golden_key: str, user_agent: str, funpay_id: int) -> list[dict]:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    sess, _csrf, uid, _uname = get_fp_http_session(golden_key, user_agent)
    target_uid = funpay_id or uid
    if not target_uid:
        return []
    resp = sess.get(f"https://funpay.com/users/{target_uid}/", timeout=15)
    if resp.status_code in (401, 403):
        sess, _csrf, uid, _uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
        resp = sess.get(f"https://funpay.com/users/{target_uid}/", timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    items: list[dict] = []
    for box in soup.find_all("div", class_="review-item"):
        ans_el = box.find(class_="review-item-answer")
        if ans_el and ans_el.get_text(strip=True):
            continue
        order_link = box.find("a", href=re.compile(r"/orders/([A-Z0-9]+)/", re.I))
        order_el = box.find(class_="review-item-order")
        order_raw = order_el.get_text(" ", strip=True) if order_el else ""
        oid = ""
        if order_link:
            m_id = re.search(r"/orders/([A-Z0-9]+)/", str(order_link.get("href") or ""), re.I)
            if m_id:
                oid = m_id.group(1)
        if not oid:
            m_hash = re.search(r"#([A-Z0-9]{5,12})", order_raw)
            if m_hash:
                oid = m_hash.group(1)
        if not oid:
            continue
        stars = 5
        rating_el = box.find(class_=re.compile(r"\brating-?[1-5]\b"))
        if rating_el:
            for cls in rating_el.get("class") or []:
                m_s = re.fullmatch(r"rating-?([1-5])", str(cls))
                if m_s:
                    stars = int(m_s.group(1))
                    break
        user_el = box.find(class_="review-item-user") or box.find(class_="media-user-name")
        author = user_el.get_text(" ", strip=True) if user_el else "Покупатель"
        txt_el = box.find(class_="review-item-text") or box.find(class_="review-item-detail")
        review_text = txt_el.get_text(" ", strip=True) if txt_el else ""
        date_el = box.find(class_="review-item-date")
        date_label = date_el.get_text(" ", strip=True) if date_el else ""
        order_title = re.sub(r"#?" + re.escape(oid), "", order_raw).strip(" ,.-")
        items.append(
            {
                "order_id": oid,
                "author": author,
                "stars": stars,
                "text": review_text,
                "order_title": order_title,
                "date": date_label,
            }
        )
    return items


def _send_review_reply_sync(
    golden_key: str, user_agent: str, order_id: str, text: str, rating: int = 5
) -> None:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent).get()
    account.send_review(order_id=order_id, text=text, rating=int(rating or 5))


class BatchReviewItem(BaseModel):
    order_id: str
    stars: int = 5
    author: str = "Покупатель"
    order_title: str = ""
    game: str = ""


class BatchReviewReplyRequest(BaseModel):
    items: list[BatchReviewItem]


@router.get("/reviews/unreplied")
async def get_unreplied_reviews(db: AsyncSession = Depends(get_db)) -> list[dict]:
    acc = await _get_active_account(db)
    return await asyncio.to_thread(
        _fetch_unreplied_reviews_sync, acc.golden_key, acc.user_agent, acc.funpay_id
    )


@router.post("/reviews/reply")
async def reply_to_reviews_batch(
    body: BatchReviewReplyRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    import json as _json  # noqa: PLC0415
    from app.models import Setting  # noqa: PLC0415

    acc = await _get_active_account(db)
    row = await db.get(Setting, "cardinal_features")
    try:
        cfg = _json.loads(row.value) if row and row.value else {}
    except Exception:
        cfg = {}
    reviews_cfg = cfg.get("reviews") or {}

    sent_ids: list[str] = []
    errors: list[str] = []
    for idx, item in enumerate(body.items):
        rcfg = reviews_cfg.get(str(item.stars)) or reviews_cfg.get(item.stars) or {}
        tpl = str(rcfg.get("text") or "").strip()
        if not tpl:
            errors.append(f"#{item.order_id}: нет текста шаблона для {item.stars}★")
            continue
        from app.core.template_vars import (  # noqa: PLC0415
            build_template_context,
            fetch_order_template_info_sync,
            render_template,
            template_needs_order_info,
        )

        order_info: dict = {}
        if item.order_id and template_needs_order_info(tpl):
            try:
                order_info = await asyncio.to_thread(
                    fetch_order_template_info_sync, acc.golden_key, acc.user_agent, item.order_id
                )
            except Exception:
                order_info = {}
        if item.order_title and not order_info.get("order_title"):
            order_info["order_title"] = item.order_title
        if item.game and not order_info.get("game"):
            order_info["game"] = item.game
        ctx = build_template_context(
            username=item.author or "Покупатель",
            order_id=item.order_id,
            order_info=order_info,
            rating=item.stars,
        )
        reply = render_template(tpl, ctx)
        try:
            await asyncio.to_thread(
                _send_review_reply_sync, acc.golden_key, acc.user_agent, item.order_id, reply, item.stars
            )
            sent_ids.append(item.order_id)
        except Exception as exc:
            errors.append(f"#{item.order_id}: {exc}")
        if idx < len(body.items) - 1:
            await asyncio.sleep(1.2)
    return {"ok": True, "sent": len(sent_ids), "sent_ids": sent_ids, "errors": errors}

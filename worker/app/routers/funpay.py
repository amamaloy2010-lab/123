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


class FunPayRateLimitedError(Exception):
    """FunPay временно вернул 429 Too Many Requests."""


def subcat_store_key(sub_id: int, kind: str = "lots") -> str:
    return f"chips:{int(sub_id)}" if str(kind).lower() == "chips" else str(int(sub_id))


def parse_subcat_store_key(raw_key: str) -> tuple[str, int | None]:
    txt = str(raw_key or "").strip()
    if txt.startswith("chips:"):
        tail = txt.split(":", 1)[1].strip()
        return ("chips", int(tail)) if tail.isdigit() else ("chips", None)
    if txt.startswith("lots:"):
        tail = txt.split(":", 1)[1].strip()
        return ("lots", int(tail)) if tail.isdigit() else ("lots", None)
    return ("lots", int(txt)) if txt.isdigit() else ("lots", None)


def _normalize_cat_text(value: str) -> str:
    cleaned = str(value or "").replace("\xa0", " ").replace("’", "'").replace("`", "'")
    return re.sub(r"[\s,;:|/—–-]+", " ", cleaned).strip().lower()


def _detect_subcat_kind(sub_obj) -> str:
    t = getattr(sub_obj, "type", None)
    t_name = str(getattr(t, "name", t) or "").upper()
    pub_link = str(getattr(sub_obj, "public_link", "") or "").lower()
    if "CURRENCY" in t_name or "/chips/" in pub_link:
        return "chips"
    return "lots"


def _format_subcat_label(cat_name: str, sub_name: str) -> str:
    c = str(cat_name or "").replace("\xa0", " ").strip()
    s = str(sub_name or "").replace("\xa0", " ").strip()
    if c and s:
        if c.lower() in s.lower():
            return s
        return f"{c}, {s}"
    return s or c or "FunPay"


def build_account_subcat_index(
    account,
) -> tuple[list[tuple[str, int, str, str, str]], dict[str, list[tuple[str, int, str]]], dict[str, list[tuple[str, int, str]]]]:
    """Индексирует все категории и подкатегории FunPay (lots + chips) с нормализованными именами."""
    all_items: list[tuple[str, int, str, str, str]] = []
    full_map: dict[str, list[tuple[str, int, str]]] = {}
    short_map: dict[str, list[tuple[str, int, str]]] = {}

    for cat in getattr(account, "categories", []) or []:
        cname = str(getattr(cat, "name", "") or "").replace("\xa0", " ").strip()
        try:
            subcats_iter = cat.get_subcategories() or []
        except Exception:
            subcats_iter = []
        for sc in subcats_iter:
            sid = getattr(sc, "id", None)
            if not sid:
                continue
            kind = _detect_subcat_kind(sc)
            sname = str(getattr(sc, "name", "") or "").replace("\xa0", " ").strip()
            label = _format_subcat_label(cname, sname)
            entry = (kind, int(sid), label)
            all_items.append((kind, int(sid), label, cname, sname))

            candidates = {
                f"{cname}, {sname}",
                f"{sname}, {cname}",
                f"{sname} {cname}",
                f"{cname} {sname}",
                str(getattr(sc, "fullname", "") or ""),
            }
            for cand in candidates:
                norm = _normalize_cat_text(cand)
                if norm and entry not in full_map.get(norm, []):
                    full_map.setdefault(norm, []).append(entry)

            norm_short = _normalize_cat_text(sname)
            if norm_short and entry not in short_map.get(norm_short, []):
                short_map.setdefault(norm_short, []).append(entry)

    return all_items, full_map, short_map


def fetch_subcat_lots_sync(
    sess,
    sub_id: int,
    sub_name: str = "FunPay",
    kind: str = "lots",
    delay_sec: float = 0.25,
    raise_on_429: bool = False,
) -> tuple[bool, str, str, list[dict]]:
    """Загружает страницу /lots/{id}/trade или /chips/{id}/trade и извлекает активные и выключенные лоты."""
    import time  # noqa: PLC0415
    from bs4 import BeautifulSoup  # noqa: PLC0415

    found: list[dict] = []
    norm_kind = "chips" if str(kind).lower() == "chips" else "lots"
    url = f"https://funpay.com/{norm_kind}/{int(sub_id)}/trade"
    key_str = subcat_store_key(int(sub_id), norm_kind)
    placeholders = {"", "funpay", "ваши предложения", "мои предложения", "предложения"}

    if delay_sec > 0:
        time.sleep(delay_sec)

    resp = sess.get(url, timeout=15)
    if resp.status_code == 429:
        if raise_on_429:
            raise FunPayRateLimitedError(f"429 Too Many Requests ({norm_kind}/{sub_id})")
        time.sleep(1.8)
        resp = sess.get(url, timeout=15)
        if resp.status_code == 429 and raise_on_429:
            raise FunPayRateLimitedError(f"429 Too Many Requests ({norm_kind}/{sub_id})")

    if resp.status_code != 200 or not resp.text:
        return False, norm_kind, sub_name, found

    soup = BeautifulSoup(resp.text, "html.parser")
    back_link = soup.find("a", {"class": "js-back-link"})
    cat_title = soup.find("h1")
    clean_hint = str(sub_name or "").strip()

    if clean_hint.lower() not in placeholders:
        resolved_sub = clean_hint
    elif back_link and back_link.get_text(" ", strip=True):
        resolved_sub = back_link.get_text(" ", strip=True)
    elif cat_title and cat_title.get_text(strip=True).lower() not in placeholders:
        resolved_sub = cat_title.get_text(strip=True)
    else:
        resolved_sub = (back_link.get_text(" ", strip=True) if back_link else "") or clean_hint or "FunPay"

    has_trade_markers = bool(
        back_link
        or soup.find("div", {"class": "tc"})
        or soup.find(["a", "div", "tr"], {"class": "tc-item"})
        or soup.find("form", action=re.compile(r"save|offer", re.IGNORECASE))
    )
    if not has_trade_markers:
        return False, norm_kind, resolved_sub, found

    seen_ids: set[str] = set()
    for offer in soup.find_all(["a", "div", "tr"], {"class": "tc-item"}):
        offer_id = offer.get("data-offer") or offer.get("data-id")
        if not offer_id:
            href = str(offer.get("href") or "")
            if not href:
                inner_a = offer.find("a", href=re.compile(r"(?:offer|id)=\d+"))
                href = str(inner_a.get("href") or "") if inner_a else ""
            m_id = re.search(r"(?:offer|id)=(\d+)", href)
            offer_id = m_id.group(1) if m_id else ""
        if not offer_id:
            continue
        lid = str(offer_id).strip()
        if not lid or lid in seen_ids:
            continue
        seen_ids.add(lid)

        classes = [str(c).lower() for c in (offer.get("class") or [])]
        raw_html = str(offer)
        is_active = (
            "warning" not in classes
            and "disabled" not in classes
            and "inactive" not in classes
            and "tc-item-inactive" not in classes
        )
        has_auto = "auto-dlv" in raw_html.lower() or "автовыдача" in raw_html.lower()

        desc_el = offer.find("div", {"class": "tc-desc-text"})
        desc_txt = desc_el.get_text(" ", strip=True) if desc_el else ""
        if not desc_txt:
            tc_desc = offer.find("div", {"class": "tc-desc"})
            if tc_desc:
                desc_txt = tc_desc.get_text(" ", strip=True)
        if not desc_txt:
            extra_parts = [
                el.get_text(" ", strip=True)
                for el in offer.find_all(["div", "span"], class_=re.compile(r"tc-(?:server|side|game|name)"))
                if el.get_text(" ", strip=True)
            ]
            desc_txt = " • ".join(dict.fromkeys(extra_parts))

        price_val = 0.0
        price_el = offer.find("div", {"class": "tc-price"})
        if price_el:
            raw_s = price_el.get("data-s")
            if raw_s is not None:
                try:
                    price_val = float(str(raw_s).replace(",", ".").strip())
                except ValueError:
                    price_val = 0.0
            else:
                p_txt = price_el.get_text(" ", strip=True).replace(" ", "").replace("\xa0", "")
                m_p = re.search(r"([0-9]+(?:[.,][0-9]+)?)", p_txt)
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
                "subcategory_id": key_str,
                "subcategory_kind": norm_kind,
            }
        )
    return True, norm_kind, resolved_sub, found


def _collect_sell_subcat_names(
    account,
    initial_sells: list | None = None,
    max_pages: int = 12,
) -> tuple[set[str], bool]:
    """Собирает названия категорий из истории продаж (многостранично, с защитой от 429)."""
    import time  # noqa: PLC0415

    names: set[str] = set()
    for s in initial_sells or []:
        n = str(getattr(s, "subcategory_name", "") or "").strip()
        if n:
            names.add(n)

    if max_pages <= 1 or not hasattr(account, "get_sells"):
        return names, max_pages <= 1

    completed = False
    next_id: str | None = None
    seen_cursors: set[str] = set()
    try:
        for page_idx in range(max_pages):
            if page_idx == 0 and initial_sells:
                # Дозапрашиваем стартовую страницу только чтобы взять cursor continue
                next_id, first_batch = account.get_sells()
            else:
                if not next_id or next_id in seen_cursors:
                    completed = True
                    break
                seen_cursors.add(next_id)
                time.sleep(0.25)
                next_id, first_batch = account.get_sells(start_from=next_id)

            for s in first_batch or []:
                n = str(getattr(s, "subcategory_name", "") or "").strip()
                if n:
                    names.add(n)

            if not next_id or not first_batch:
                completed = True
                break
    except Exception:
        pass
    return names, completed


def _parse_lots_from_profile_and_trade(
    golden_key: str,
    user_agent: str,
    account,
    user_profile,
    profile_html: str = "",
    sells_list: list | None = None,
    deep_sells: bool = False,
) -> list[dict]:
    """
    Собирает максимально полный список лотов продавца (активные + выключенные, lots + chips).
    Загружает /lots/{id}/trade и /chips/{id}/trade через keep-alive Session.
    """
    import json  # noqa: PLC0415
    import time  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    sess, _csrf, uid, _uname = get_fp_http_session(golden_key, user_agent)
    acct_key = str(uid or getattr(account, "id", None) or "default")
    data_dir = Path(__file__).resolve().parent.parent.parent / "data"
    store_file = data_dir / f"lots_store_{acct_key}.json"
    legacy_subcats_file = data_dir / "known_subcats.json"

    store_subcats: dict[str, str] = {}
    lots_by_subcat: dict[str, list[dict]] = {}
    probed_empty: dict[str, float] = {}
    sells_history_done = False

    if store_file.exists():
        try:
            raw_store = json.loads(store_file.read_text(encoding="utf-8"))
            if isinstance(raw_store, dict):
                for k, v in (raw_store.get("subcats") or {}).items():
                    sk_kind, sk_id = parse_subcat_store_key(str(k))
                    if sk_id is not None:
                        store_subcats[subcat_store_key(sk_id, sk_kind)] = str(v or "FunPay")
                for k, lst in (raw_store.get("lots_by_subcat") or {}).items():
                    if isinstance(lst, list):
                        sk_kind, sk_id = parse_subcat_store_key(str(k))
                        norm_k = subcat_store_key(sk_id, sk_kind) if sk_id is not None else str(k)
                        lots_by_subcat[norm_k] = lst
                for k, ts_val in (raw_store.get("probed_empty") or {}).items():
                    try:
                        probed_empty[str(k)] = float(ts_val)
                    except Exception:
                        pass
                sells_history_done = bool(raw_store.get("sells_history_done"))
        except Exception:
            pass
    elif legacy_subcats_file.exists():
        try:
            saved_map = json.loads(legacy_subcats_file.read_text(encoding="utf-8"))
            if isinstance(saved_map, dict):
                for k, v in saved_map.items():
                    sk_kind, sk_id = parse_subcat_store_key(str(k))
                    if sk_id is not None:
                        store_subcats[subcat_store_key(sk_id, sk_kind)] = str(v or "FunPay")
        except Exception:
            pass

    all_account_subcats, full_name_map, short_name_map = build_account_subcat_index(account)

    # Исправляем устаревшее название "99: Предметы Bless Unleashed" если в store попало от старого бага с Робуксами
    if all_account_subcats:
        exact_label_by_key = {
            subcat_store_key(sid, kind): label for kind, sid, label, _cname, _sname in all_account_subcats
        }
        for k, label in exact_label_by_key.items():
            if k in store_subcats and store_subcats[k] in ("FunPay", "Ваши предложения", "Мои предложения", "Предложения"):
                store_subcats[k] = label

    lots_by_id: dict[str, dict] = {}
    profile_lots_by_key: dict[str, list[dict]] = {}
    subcats: dict[str, str] = dict(store_subcats)

    if user_profile is not None:
        try:
            for lot in user_profile.get_lots() or []:
                lid = str(getattr(lot, "id", ""))
                if not lid:
                    continue
                sub_obj = getattr(lot, "subcategory", None)
                sub_id = getattr(sub_obj, "id", None)
                sub_kind = _detect_subcat_kind(sub_obj) if sub_obj is not None else "lots"
                cat_obj = getattr(sub_obj, "category", None)
                sub_label = (
                    _format_subcat_label(getattr(cat_obj, "name", ""), getattr(sub_obj, "name", ""))
                    if sub_obj is not None
                    else ""
                )
                sub_key = subcat_store_key(int(sub_id), sub_kind) if sub_id else ""
                if sub_id:
                    if sub_key not in subcats or subcats[sub_key] in ("FunPay", "Ваши предложения"):
                        subcats[sub_key] = sub_label or "FunPay"
                lot_html = str(getattr(lot, "html", "") or "")
                is_active = (
                    "warning" not in lot_html.lower()
                    and "disabled" not in lot_html.lower()
                    and "inactive" not in lot_html.lower()
                )
                has_auto = "auto-dlv" in lot_html.lower() or "автовыдача" in lot_html.lower()
                entry = {
                    "id": lid,
                    "description": str(getattr(lot, "description", None) or getattr(lot, "title", "") or f"Лот #{lid}"),
                    "price": float(getattr(lot, "price", 0.0) or 0.0),
                    "active": is_active,
                    "auto_delivery": has_auto,
                    "subcategory": sub_label,
                    "subcategory_id": sub_key,
                    "subcategory_kind": sub_kind,
                }
                lots_by_id[lid] = entry
                if sub_key:
                    profile_lots_by_key.setdefault(sub_key, []).append(entry)
        except Exception:
            pass

    for m in re.finditer(r"/(lots|chips)/(\d+)(?:/trade)?", profile_html or ""):
        k_kind = "chips" if m.group(1) == "chips" else "lots"
        k_id = int(m.group(2))
        skey = subcat_store_key(k_id, k_kind)
        subcats.setdefault(skey, "FunPay")

    # Категории из истории продаж (если ещё не делали глубокий проход или запрошен deep_sells)
    run_pages = 18 if deep_sells else (12 if not sells_history_done else 1)
    sell_names, hist_done = _collect_sell_subcat_names(account, sells_list, max_pages=run_pages)
    if hist_done:
        sells_history_done = True

    if sell_names and all_account_subcats:
        for raw_name in sell_names:
            norm = _normalize_cat_text(raw_name)
            matched = full_name_map.get(norm)
            if not matched:
                short_hits = short_name_map.get(norm) or []
                if len(short_hits) == 1:
                    matched = short_hits
            for m_kind, m_sid, m_label in matched or []:
                skey = subcat_store_key(m_sid, m_kind)
                if skey not in subcats or subcats[skey] == "FunPay":
                    subcats[skey] = m_label

    # Авто-проверка популярных категорий соцсетей/SMM/аренды (1 раз в 12 ч для пустых, без 429 спама)
    extra_probe_keys: list[tuple[str, int, str]] = []
    priority_cat_tokens = (
        "telegram", "телеграм", "tiktok", "youtube", "instagram",
        "twitch", "vk", "discord", "roblox", "роблокс", "steam", "стим",
    )
    existing_cat_names = {
        cname.lower()
        for kind, sid, _lbl, cname, _sname in all_account_subcats
        if subcat_store_key(sid, kind) in subcats and cname
    }
    now_ts = time.time()
    for p_kind, p_sid, p_label, p_cname, _p_sname in all_account_subcats:
        skey = subcat_store_key(p_sid, p_kind)
        if skey in subcats:
            continue
        last_empty = probed_empty.get(skey, 0.0)
        if not deep_sells and last_empty > 0 and (now_ts - last_empty) < 43200:
            continue
        c_low = p_cname.lower()
        is_priority = (c_low in existing_cat_names) or any(tok == c_low or tok in c_low for tok in priority_cat_tokens)
        if is_priority:
            extra_probe_keys.append((p_kind, p_sid, p_label))

    probe_budget = 40 if deep_sells else 20
    for k_kind, k_sid, k_label in extra_probe_keys[:probe_budget]:
        skey = subcat_store_key(k_sid, k_kind)
        ok, resolved_kind, resolved_sub, chunk = fetch_subcat_lots_sync(sess, k_sid, k_label, kind=k_kind, delay_sec=0.22)
        if ok:
            if chunk:
                subcats[skey] = resolved_sub if resolved_sub not in ("FunPay", "") else k_label
                lots_by_subcat[skey] = chunk
                probed_empty.pop(skey, None)
            else:
                probed_empty[skey] = now_ts

    # Обновляем все известные подкатегории аккаунта
    for skey in sorted(subcats.keys()):
        sk_kind, sk_id = parse_subcat_store_key(skey)
        if sk_id is None:
            continue
        sub_name = subcats[skey]
        ok, resolved_kind, resolved_sub, chunk = fetch_subcat_lots_sync(sess, sk_id, sub_name, kind=sk_kind, delay_sec=0.22)
        if resolved_sub and resolved_sub not in ("Ваши предложения", "Мои предложения", "FunPay"):
            subcats[skey] = resolved_sub
        if ok:
            if chunk:
                lots_by_subcat[skey] = chunk
                probed_empty.pop(skey, None)
            elif sk_kind == "chips" and profile_lots_by_key.get(skey):
                # Не затираем активные валютные лоты (/chips/), если /chips/{id}/trade не использует tc-item
                lots_by_subcat[skey] = profile_lots_by_key[skey]
            else:
                lots_by_subcat[skey] = chunk

    # Собираем итоговую карту лотов из сохранённых по категориям (сохраняем и профиль, и trade)
    for sid_str, cat_lots in lots_by_subcat.items():
        sk_kind, _ = parse_subcat_store_key(sid_str)
        for entry in cat_lots:
            lid = str(entry["id"])
            prev = lots_by_id.get(lid, {})
            lots_by_id[lid] = {
                "id": lid,
                "description": entry.get("description") or prev.get("description") or f"Лот #{lid}",
                "price": entry.get("price") if (entry.get("price") or 0) > 0 else prev.get("price", 0.0),
                "active": bool(entry.get("active", False)),
                "auto_delivery": bool(entry.get("auto_delivery") or prev.get("auto_delivery", False)),
                "subcategory": entry.get("subcategory") or subcats.get(sid_str, "") or prev.get("subcategory", ""),
                "subcategory_id": sid_str,
                "subcategory_kind": entry.get("subcategory_kind") or sk_kind,
            }

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        store_file.write_text(
            json.dumps(
                {
                    "subcats": {str(k): v for k, v in subcats.items()},
                    "lots_by_subcat": lots_by_subcat,
                    "probed_empty": probed_empty,
                    "sells_history_done": sells_history_done,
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
    deep_sells: bool = False,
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
            golden_key,
            user_agent,
            account,
            user_profile,
            profile_html,
            sells_list,
            deep_sells=deep_sells,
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

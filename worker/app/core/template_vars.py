"""Unified template variable builder, renderer, and chat sequence sender.

Supports both FunPay Cardinal ($var) and AutoResponder ({var}) placeholders,
including $photo=[ID] and $sleep=[SECONDS] chat sequence directives.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import re
from typing import Any

RUSSIAN_MONTHS_GENITIVE: dict[int, str] = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}

ORDER_TEMPLATE_VARS: tuple[str, ...] = (
    "$order_title",
    "$order_params",
    "$order_desc_and_params",
    "$order_desc_or_params",
    "$game",
    "$category",
    "$category_fullname",
    "{order_title}",
    "{order_params}",
    "{order_desc_and_params}",
    "{order_desc_or_params}",
    "{game}",
    "{category}",
    "{category_fullname}",
)

_DOLLAR_VAR_RE = re.compile(r"\$([a-zA-Z_][a-zA-Z0-9_]*)")
_BRACE_VAR_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_DIRECTIVE_RE = re.compile(
    r"(\$photo\s*=\s*\[?\d+\]?|\$sleep\s*=\s*\[?\d+(?:[.,]\d+)?\]?)",
    re.IGNORECASE,
)

_META_ORDER_HEADERS = {
    "краткое описание",
    "категория",
    "игра",
    "сумма",
    "открыт",
    "закрыт",
    "оплачен",
    "возврат",
    "статус",
    "покупатель",
    "продавец",
    "номер заказа",
}


def template_needs_order_info(template: str) -> bool:
    """Returns True if template references any order-page variable besides $order_id/$order_link."""
    txt = str(template or "")
    return any(tok in txt for tok in ORDER_TEMPLATE_VARS)


def parse_order_html_details(
    html: str,
    account_obj: Any = None,
) -> dict[str, Any]:
    """Extracts review rating and all FunPay order fields from order page HTML."""
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(html or "", "html.parser")
    stars = 5
    rating_el = soup.find(class_=re.compile(r"\brating-?[1-5]\b"))
    if rating_el:
        for cls in rating_el.get("class") or []:
            m = re.fullmatch(r"rating-?([1-5])", str(cls))
            if m:
                stars = int(m.group(1))
                break

    order_title = ""
    full_desc = ""
    extra_params: list[str] = []
    game = ""
    category = ""
    category_fullname = ""
    buyer_name = ""
    seller_name = ""
    has_buyer_field = False
    has_seller_field = False

    for p in soup.find_all("div", class_="param-item"):
        h = p.find("h5")
        v = p.find("div")
        if not h or not v:
            continue
        ht_orig = h.get_text(" ", strip=True)
        ht = ht_orig.lower()
        vt = v.get_text(" ", strip=True)
        if ht == "покупатель":
            has_buyer_field = True
            buyer_name = vt
        elif ht == "продавец":
            has_seller_field = True
            seller_name = vt
        elif "краткое описание" in ht:
            order_title = vt
        elif "подробное описание" in ht:
            full_desc = vt
        elif ht == "игра":
            game = vt
        elif "категория" in ht:
            link = v.find("a")
            href = str(link.get("href") or "") if link else ""
            raw_cat_text = link.get_text(" ", strip=True) if link else vt
            m_sub = re.search(r"/(lots|chips)/(\d+)/?", href)
            resolved = False
            if m_sub and account_obj is not None:
                try:
                    from FunPayAPI.common.enums import SubCategoryTypes  # noqa: PLC0415

                    stype = (
                        SubCategoryTypes.CURRENCY
                        if m_sub.group(1) == "chips"
                        else SubCategoryTypes.COMMON
                    )
                    subcat = account_obj.get_subcategory(stype, int(m_sub.group(2)))
                    if subcat is not None:
                        category = str(getattr(subcat, "name", "") or "")
                        cat_parent = getattr(subcat, "category", None)
                        game = str(getattr(cat_parent, "name", "") or "") or game
                        category_fullname = str(getattr(subcat, "fullname", "") or "")
                        resolved = True
                except Exception:
                    resolved = False
            if not resolved:
                category = raw_cat_text
                category_fullname = raw_cat_text
        elif ht not in _META_ORDER_HEADERS and vt:
            extra_params.append(f"{ht_orig}: {vt}")

    if not category_fullname:
        if category and game and game.lower() not in category.lower():
            category_fullname = f"{category} {game}".strip()
        else:
            category_fullname = category or game

    if extra_params and full_desc:
        order_params = ", ".join(extra_params) + f"; {full_desc}"
    elif extra_params:
        order_params = ", ".join(extra_params)
    else:
        order_params = full_desc

    if order_title and order_params and order_params != order_title:
        order_desc_and_params = f"{order_title}, {order_params}"
    else:
        order_desc_and_params = order_title or order_params

    order_desc_or_params = order_title or order_params

    my_uname = str(getattr(account_obj, "username", "") or "").strip().lower() if account_obj is not None else ""
    is_buyer_order = bool(
        (has_seller_field and not has_buyer_field)
        or (my_uname and buyer_name and buyer_name.strip().lower() == my_uname)
        or (my_uname and seller_name and seller_name.strip().lower() != my_uname)
    )

    return {
        "stars": stars,
        "order_title": order_title,
        "order_full_desc": full_desc,
        "order_params": order_params,
        "order_desc_and_params": order_desc_and_params,
        "order_desc_or_params": order_desc_or_params,
        "game": game,
        "category": category,
        "category_fullname": category_fullname,
        "buyer_name": buyer_name,
        "seller_name": seller_name,
        "is_buyer_order": is_buyer_order,
    }


def fetch_order_template_info_sync(
    golden_key: str,
    user_agent: str,
    order_id: str,
) -> dict[str, Any]:
    """Fetches a FunPay order page and parses rating and template variables."""
    from app.funpay_session import get_fp_account, get_fp_http_session  # noqa: PLC0415

    clean_oid = str(order_id or "").lstrip("#").strip()
    if not clean_oid:
        return {}
    sess, *_ = get_fp_http_session(golden_key, user_agent)
    resp = sess.get(f"https://funpay.com/orders/{clean_oid}/", timeout=12)
    resp.raise_for_status()
    fp_acc = None
    try:
        fp_acc = get_fp_account(golden_key, user_agent)
    except Exception:
        fp_acc = None
    return parse_order_html_details(resp.text, account_obj=fp_acc)


def build_template_context(
    *,
    username: str = "",
    message_text: str = "",
    chat_id: int | str = "",
    chat_name: str = "",
    order_id: str = "",
    order_info: dict[str, Any] | None = None,
    now: datetime | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Builds the complete template variable mapping compatible with Cardinal & AutoResponder."""
    dt = now or datetime.now()
    month_ru = RUSSIAN_MONTHS_GENITIVE.get(dt.month, "")
    clean_oid = str(order_id or "").lstrip("#").strip()
    info = order_info or {}

    uname = str(username or "").strip() or "покупатель"
    cname = str(chat_name or "").strip() or uname

    title = str(info.get("order_title") or extra.get("order_title") or "")
    params = str(info.get("order_params") or extra.get("order_params") or "")
    desc_and = str(info.get("order_desc_and_params") or extra.get("order_desc_and_params") or "")
    desc_or = str(info.get("order_desc_or_params") or extra.get("order_desc_or_params") or "")
    if not desc_and:
        if title and params and params != title:
            desc_and = f"{title}, {params}"
        else:
            desc_and = title or params
    if not desc_or:
        desc_or = title or params

    game = str(info.get("game") or extra.get("game") or "")
    category = str(info.get("category") or extra.get("category") or "")
    cat_full = str(info.get("category_fullname") or extra.get("category_fullname") or "")
    if not cat_full:
        if category and game and game.lower() not in category.lower():
            cat_full = f"{category} {game}".strip()
        else:
            cat_full = category or game

    ctx: dict[str, Any] = {
        "date": dt.strftime("%d.%m.%Y"),
        "date_text": f"{dt.day} {month_ru}".strip(),
        "full_date_text": f"{dt.day} {month_ru} {dt.year} года".strip(),
        "time": dt.strftime("%H:%M"),
        "full_time": dt.strftime("%H:%M:%S"),
        "username": uname,
        "buyer_name": uname,
        "message_text": str(message_text or ""),
        "chat_id": str(chat_id or ""),
        "chat_name": cname,
        "order_id": clean_oid,
        "order_link": f"https://funpay.com/orders/{clean_oid}/" if clean_oid else "",
        "order_title": title,
        "order_params": params,
        "order_desc_and_params": desc_and,
        "order_desc_or_params": desc_or,
        "game": game,
        "category": category,
        "category_fullname": cat_full,
        "order_price": "",
        "rating": "",
        "review_text": "",
        "args": "",
        "commands": "",
    }
    for k, v in extra.items():
        if v is not None and k not in (
            "order_title",
            "order_params",
            "order_desc_and_params",
            "order_desc_or_params",
            "game",
            "category",
            "category_fullname",
        ):
            ctx[k] = v
    return ctx


def render_template(template: str, ctx: dict[str, Any]) -> str:
    """Replaces both $var and {var} placeholders in one pass per syntax without prefix collisions."""
    raw = str(template or "")
    if not raw:
        return ""
    step1 = _DOLLAR_VAR_RE.sub(
        lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0),
        raw,
    )
    return _BRACE_VAR_RE.sub(
        lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0),
        step1,
    )


def parse_chat_steps(rendered_text: str) -> list[dict[str, Any]]:
    """Splits rendered message text into sequential text, $photo=[ID], and $sleep=[SEC] steps."""
    parts = _DIRECTIVE_RE.split(rendered_text or "")
    steps: list[dict[str, Any]] = []
    for part in parts:
        if not part:
            continue
        low = part.strip().lower()
        if low.startswith("$photo"):
            m_id = re.search(r"\d+", part)
            if m_id:
                steps.append({"type": "photo", "image_id": int(m_id.group(0))})
        elif low.startswith("$sleep"):
            m_sec = re.search(r"\d+(?:[.,]\d+)?", part)
            if m_sec:
                sec = min(30.0, max(0.0, float(m_sec.group(0).replace(",", "."))))
                if sec > 0:
                    steps.append({"type": "sleep", "seconds": sec})
        else:
            cleaned = part.strip()
            if cleaned:
                steps.append({"type": "text", "text": cleaned})
    return steps


async def send_chat_sequence(
    golden_key: str,
    user_agent: str,
    chat_id: int,
    rendered_text: str,
) -> bool:
    """Sends a rendered template to a FunPay chat, honoring $photo=[ID] and $sleep=[TIME]."""
    from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

    steps = parse_chat_steps(rendered_text)
    if not steps:
        return False
    sent_any = False
    for step in steps:
        stype = step["type"]
        if stype == "sleep":
            await asyncio.sleep(step["seconds"])
        elif stype == "photo":
            await asyncio.to_thread(
                _send_chat_message_sync,
                golden_key,
                user_agent,
                int(chat_id),
                "",
                step["image_id"],
            )
            sent_any = True
        else:
            await asyncio.to_thread(
                _send_chat_message_sync,
                golden_key,
                user_agent,
                int(chat_id),
                step["text"],
            )
            sent_any = True
    return sent_any

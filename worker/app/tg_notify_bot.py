"""Interactive Telegram notification, management & Forum-Topics chat sync bot."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
from sqlalchemy import select

from app.cache import clear_cache, get_cache, set_cache
from app.config import settings
from app.database import async_session_factory
from app.models import AutoReplyRule, FunPayAccount, Setting

logger = logging.getLogger(__name__)

_BOT_STATE = {
    "running": False,
    "last_token": "",
    "authed_chats": set(),
    "awaiting_template": set(),
}
_TG_CONFIG_KEY = "tg_notify_config"
_SYNC_CONFIG_KEY = "tg_sync_config"
LOTS_PER_PAGE = 5

DEFAULT_SYNC_CFG = {
    "enabled": False,
    "group_id": None,
    "group_title": "",
    "replies_to_funpay": True,
    "my_messages": True,
    "plugin_messages": True,
    "system_messages": True,
    "orders": True,
    "tags": "",
    "topics": {},  # str(funpay_chat_id) -> int(message_thread_id)
}


async def _load_json_setting(key: str, default: dict) -> dict:
    async with async_session_factory() as db:
        row = await db.get(Setting, key)
        if row and row.value:
            try:
                return {**default, **json.loads(row.value)}
            except Exception:
                pass
    return dict(default)


async def _save_json_setting(key: str, value: dict) -> None:
    raw = json.dumps(value, ensure_ascii=False)
    async with async_session_factory() as db:
        row = await db.get(Setting, key)
        if row:
            row.value = raw
        else:
            db.add(Setting(key=key, value=raw))
        await db.commit()


async def _load_cfg() -> dict:
    return await _load_json_setting(_TG_CONFIG_KEY, {})


async def _get_active_acc():
    async with async_session_factory() as db:
        return (
            await db.execute(select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key))
        ).scalar_one_or_none()


async def _build_stats_payload() -> tuple[str, dict]:
    from app.core.hold_tracker import get_withdraw_balance  # noqa: PLC0415
    from app.main import plugin_manager  # noqa: PLC0415

    prof = get_cache("profile", 600.0) or {}
    orders = get_cache("orders", 600.0) or []
    acc = await _get_active_acc()
    uname = prof.get("funpay_username") or (acc.funpay_username if acc else "Не привязан")
    bal = float(prof.get("balance", acc.balance if acc else 0.0) or 0.0)
    wb = prof.get("withdraw_balance") or get_cache("withdraw_balance") or get_withdraw_balance() or {}
    avail_rub = wb.get("available_rub") if isinstance(wb, dict) else None
    frozen_rub = wb.get("frozen_rub") if isinstance(wb, dict) else None
    if frozen_rub is None and avail_rub is not None:
        frozen_rub = max(0.0, round(bal - float(avail_rub), 2))
    rev = float(prof.get("today_revenue", 0.0) or 0.0)
    ord_today = int(prof.get("today_orders", 0) or 0)
    active_orders = int(prof.get("active_orders_count", 0) or 0)
    rating = prof.get("rating") or "—"
    reviews = int(prof.get("reviews_count", 0) or 0)

    plist = plugin_manager.list_plugins()
    running_plugins = [p for p in plist if p.get("running") or p.get("enabled")]
    plugin_lines = "\n".join(f"• {p.get('name')}" for p in running_plugins[:10]) or "• Нет активных плагинов"

    if avail_rub is not None:
        withdraw_line = f"💸 Можно вывести: {float(avail_rub):.2f} RUB"
        if frozen_rub and float(frozen_rub) > 0:
            withdraw_line += f" (🔒 в холде: {float(frozen_rub):.2f} RUB)"
    else:
        withdraw_line = f"💸 Баланс: {bal:.2f} RUB"

    text = (
        f"📊 Сводка по магазину\n"
        f"────────────────────\n\n"
        f"🔌 Плагины (включено: {len(running_plugins)}/{len(plist)})\n"
        f"{plugin_lines}\n\n"
        f"{withdraw_line}\n\n"
        f"👤 Аккаунты ({'1 из 1 активны' if acc and acc.is_active else '0 активных'})\n"
        f"{'🟢' if acc and acc.is_active else '🔴'} {uname} — {bal:.2f} RUB · сегодня {ord_today} прод. · ⭐ {rating}\n\n"
        f"📈 Общая статистика\n"
        f"Сегодня: {ord_today} прод. · {rev:.2f} ₽\n"
        f"Загружено заказов: {len(orders)}\n"
        f"Незавершённых заказов: {active_orders}\n"
        f"Средний рейтинг: {rating} ({reviews} отзывов)"
    )
    kb = {
        "inline_keyboard": [
            [{"text": "👤 Подробный профиль (/profile)", "callback_data": "profile:refresh"}],
            [{"text": f"📦 Лоты {uname}", "callback_data": "lots:0"}],
            [{"text": "🔄 Обновить", "callback_data": "stats:refresh"}],
        ]
    }
    return text, kb


def _fmt_bucket_cur(bucket: dict | None) -> str:
    if not isinstance(bucket, dict):
        return "0 ₽"
    parts = []
    for cur, sign in (("RUB", "₽"), ("USD", "$"), ("EUR", "€")):
        val = float(bucket.get(cur) or 0.0)
        if val > 0:
            parts.append(f"{val:,.2f}".replace(",", " ").rstrip("0").rstrip(".") + f" {sign}")
    return ", ".join(parts) if parts else "0 ₽"


async def _build_profile_payload(refresh_funpay: bool = False) -> tuple[str, dict]:
    from datetime import datetime, timezone  # noqa: PLC0415
    from app.core.hold_tracker import get_hold_schedule, get_withdraw_balance  # noqa: PLC0415
    from app.models import OrderRecord  # noqa: PLC0415
    from app.routers.stats import build_periods_summary  # noqa: PLC0415

    acc = await _get_active_acc()
    if refresh_funpay and acc and acc.is_active:
        try:
            from app.routers.funpay import fetch_funpay_profile_sync  # noqa: PLC0415

            fresh = await asyncio.to_thread(fetch_funpay_profile_sync, acc.golden_key, acc.user_agent)
            async with async_session_factory() as db:
                db_acc = await db.get(FunPayAccount, acc.id)
                if db_acc:
                    db_acc.balance = fresh["balance"]
                    db_acc.active_lots_count = fresh["active_lots_count"]
                    db_acc.last_sync = datetime.now(timezone.utc)
                    await db.commit()
                    acc = db_acc
            set_cache("funpay_profile", {
                "total_lots_count": fresh["total_lots_count"],
                "global_hidden": fresh["global_hidden"],
                "rating": fresh["rating"],
                "reviews_count": fresh["reviews_count"],
                "avatar_url": fresh["avatar_url"],
                "today_revenue": fresh["today_revenue"],
                "today_orders": fresh["today_orders"],
                "active_orders_count": fresh["active_orders_count"],
                "withdraw_balance": fresh.get("withdraw_balance"),
            })
        except Exception:
            pass

    prof = get_cache("profile", 600.0) or {}
    fprof = get_cache("funpay_profile", 600.0) or {}
    wb = (
        fprof.get("withdraw_balance")
        or prof.get("withdraw_balance")
        or get_cache("withdraw_balance")
        or get_withdraw_balance()
        or {}
    )
    hold = get_hold_schedule()

    async with async_session_factory() as db:
        all_rows = (await db.execute(select(OrderRecord))).scalars().all()
        done_keys = {
            s.key
            for s in (
                await db.execute(select(Setting).where(Setting.key.like("finance_full_sync_done_%")))
            ).scalars().all()
        }

    now = datetime.now(timezone.utc)
    full_done = bool(done_keys)
    periods_ready = {"day": True, "week": True, "month": full_done, "all": full_done}
    if all_rows:
        oldest = min(r.updated_at if r.updated_at.tzinfo else r.updated_at.replace(tzinfo=timezone.utc) for r in all_rows)
        from datetime import timedelta  # noqa: PLC0415

        periods_ready["week"] = full_done or oldest <= (now - timedelta(days=7))
        periods_ready["month"] = full_done or oldest <= (now - timedelta(days=30))
    ps = build_periods_summary(all_rows, now, periods_ready)

    uname = prof.get("funpay_username") or (acc.funpay_username if acc else "Не привязан")
    uid = prof.get("funpay_id") or (acc.funpay_id if acc else "—")
    tot_rub = float(wb.get("total_rub") if wb.get("total_rub") is not None else (acc.balance if acc else 0.0))
    tot_usd = float(wb.get("total_usd") or 0.0)
    tot_eur = float(wb.get("total_eur") or 0.0)
    avail_rub = wb.get("available_rub")
    avail_usd = float(wb.get("available_usd") or 0.0)
    avail_eur = float(wb.get("available_eur") or 0.0)
    frozen_rub = wb.get("frozen_rub")
    if frozen_rub is None and avail_rub is not None:
        frozen_rub = max(0.0, round(tot_rub - float(avail_rub), 2))
    active_sales = int(prof.get("active_orders_count") or fprof.get("active_orders_count") or ps["all"]["processing_count"] or 0)

    bal_parts = [f"{tot_rub:,.2f} ₽".replace(",", " ")]
    if tot_usd > 0:
        bal_parts.append(f"{tot_usd:,.2f} $".replace(",", " "))
    if tot_eur > 0:
        bal_parts.append(f"{tot_eur:,.2f} €".replace(",", " "))

    if avail_rub is not None:
        avail_parts = [f"{float(avail_rub):,.2f} ₽".replace(",", " ")]
        if avail_usd > 0:
            avail_parts.append(f"{avail_usd:,.2f} $".replace(",", " "))
        if avail_eur > 0:
            avail_parts.append(f"{avail_eur:,.2f} €".replace(",", " "))
        avail_str = ", ".join(avail_parts)
    else:
        avail_str = "обновите профиль (🔄)"

    frozen_str = f"{float(frozen_rub):,.2f} ₽".replace(",", " ") if frozen_rub is not None else "—"

    def _p_line(pkey: str, label: str, kind: str) -> str:
        item = ps[pkey]
        suffix = "" if item.get("ready", True) else " ⏳"
        if kind == "sales":
            cnt, amt = item["sales_count"], item["sales_amount"]
        else:
            cnt, amt = item["refunds_count"], item["refunds_amount"]
        amt_s = f"{amt:,.2f}".replace(",", " ")
        return f"• {label}: {cnt} шт. ({amt_s} ₽){suffix}"

    text = (
        f"🖊 Статистика аккаунта {uname}\n"
        f"────────────────────\n"
        f"ID: {uid}\n"
        f"Баланс: {', '.join(bal_parts)}\n"
        f"Незавершённых заказов: {active_sales}\n\n"
        f"💸 Доступно для вывода\n"
        f"• Сейчас: {avail_str}\n"
        f"• В холде (48ч): {frozen_str}\n"
        f"• Через час: +{_fmt_bucket_cur(hold.get('in_1h'))}\n"
        f"• Через день: +{_fmt_bucket_cur(hold.get('in_1d'))}\n"
        f"• Через 2 дня: +{_fmt_bucket_cur(hold.get('in_2d'))}\n\n"
        f"🛒 Товаров продано\n"
        f"{_p_line('day', 'За день', 'sales')}\n"
        f"{_p_line('week', 'За неделю', 'sales')}\n"
        f"{_p_line('month', 'За месяц', 'sales')}\n"
        f"{_p_line('all', 'За всё время', 'sales')}\n\n"
        f"↩️ Товаров возвращено\n"
        f"{_p_line('day', 'За день', 'refunds')}\n"
        f"{_p_line('week', 'За неделю', 'refunds')}\n"
        f"{_p_line('month', 'За месяц', 'refunds')}\n"
        f"{_p_line('all', 'За всё время', 'refunds')}"
    )
    kb = {
        "inline_keyboard": [
            [{"text": "🔄 Обновить профиль", "callback_data": "profile:refresh"}],
            [{"text": "📊 К общей сводке", "callback_data": "stats:refresh"}],
        ]
    }
    return text, kb


async def _build_digest_payload() -> tuple[str, dict]:
    from app.main import plugin_manager  # noqa: PLC0415

    prof = get_cache("profile", 600.0) or {}
    acc = await _get_active_acc()
    uname = prof.get("funpay_username") or (acc.funpay_username if acc else "Не привязан")
    bal = float(prof.get("balance", acc.balance if acc else 0.0) or 0.0)
    rev = float(prof.get("today_revenue", 0.0) or 0.0)
    ord_today = int(prof.get("today_orders", 0) or 0)
    plist = plugin_manager.list_plugins()
    act_p = sum(1 for p in plist if p.get("running") or p.get("enabled"))

    text = (
        f"📋 Дайджест дня\n"
        f"────────────────────\n"
        f"💰 Общий баланс: {bal:.2f} RUB\n"
        f"📈 Продажи сегодня: {ord_today} шт. · {rev:.2f} ₽\n"
        f"🔌 Плагины: {act_p}/{len(plist)} активных\n\n"
        f"👤 {uname}: {bal:.2f} RUB, {ord_today} продаж"
    )
    kb = {"inline_keyboard": [[{"text": "🔄 Обновить", "callback_data": "digest:refresh"}]]}
    return text, kb


async def _build_lots_payload(page: int = 0) -> tuple[str, dict]:
    lots_data = get_cache("lots", 600.0)
    acc = await _get_active_acc()
    if lots_data is None and acc and acc.is_active:
        from app.routers.funpay import fetch_funpay_profile_sync  # noqa: PLC0415

        prof = await asyncio.to_thread(fetch_funpay_profile_sync, acc.golden_key, acc.user_agent)
        lots_data = {
            "total_lots_count": prof["total_lots_count"],
            "active_lots_count": prof["active_lots_count"],
            "global_hidden": prof["global_hidden"],
            "lots": prof["lots"],
        }
        set_cache("lots", lots_data)

    lots = sorted(
        (lots_data or {}).get("lots", []),
        key=lambda x: (bool(x.get("active")), str(x.get("description") or "")),
    )
    uname = acc.funpay_username if acc else "FunPay"
    if not lots:
        return f"📦 Лоты {uname}\n\nЛоты пока не загружены.", {"inline_keyboard": []}

    total_pages = max(1, (len(lots) + LOTS_PER_PAGE - 1) // LOTS_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    chunk = lots[page * LOTS_PER_PAGE : (page + 1) * LOTS_PER_PAGE]

    rows = []
    for l in chunk:
        lid = str(l.get("id", ""))
        icon = "🟢" if l.get("active") else "🔴"
        title = (l.get("description") or l.get("title") or f"Лот #{lid}")[:30]
        price = l.get("price", 0)
        rows.append([{"text": f"{icon} {title} — {price}", "callback_data": f"lot_toggle:{lid}:{page}"}])

    nav_row = []
    if page > 0:
        nav_row.append({"text": "⬅️", "callback_data": f"lots:{page - 1}"})
    nav_row.append({"text": f"{page + 1}/{total_pages}", "callback_data": "noop"})
    if page < total_pages - 1:
        nav_row.append({"text": "➡️", "callback_data": f"lots:{page + 1}"})
    rows.append(nav_row)

    return f"📦 Лоты {uname}\n\nНажмите на лот для переключения:", {"inline_keyboard": rows}


def _build_plugins_payload() -> tuple[str, dict]:
    from app.main import plugin_manager  # noqa: PLC0415

    plist = plugin_manager.list_plugins()
    if not plist:
        return "🧩 Плагины\n\nПлагины не установлены.", {"inline_keyboard": []}
    rows = [
        [
            {
                "text": f"{'🟢' if p.get('running') else '🔴'} {p.get('name')} v{p.get('version', '1.0')}",
                "callback_data": f"plug_toggle:{p.get('name')}",
            }
        ]
        for p in plist
    ]
    return "🧩 Плагины\n\nНажмите на плагин для включения/выключения:", {"inline_keyboard": rows}


async def _build_templates_payload() -> tuple[str, dict]:
    async with async_session_factory() as db:
        rules = (await db.execute(select(AutoReplyRule))).scalars().all()
    if not rules:
        text = "📋 Шаблоны сообщений\n\nУ вас пока нет шаблонов. Нажмите «➕ Создать», чтобы добавить первый шаблон."
        rows = [[{"text": "➕ Создать", "callback_data": "tpl:new"}]]
    else:
        lines = [f"• «{r.keyword}» → {r.response_text[:45]}" for r in rules[:15]]
        text = "📋 Шаблоны сообщений\n\n" + "\n".join(lines)
        rows = [
            [{"text": f"🗑 Удалить «{r.keyword[:18]}»", "callback_data": f"tpl:del:{r.id}"}]
            for r in rules[:8]
        ]
        rows.append([{"text": "➕ Создать", "callback_data": "tpl:new"}])
    return text, {"inline_keyboard": rows}


async def _build_sync_payload() -> tuple[str, dict]:
    scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
    grp_label = (
        f"{scfg.get('group_title') or 'Супергруппа'} ({scfg['group_id']})"
        if scfg.get("group_id")
        else "не привязана"
    )
    tags_label = scfg.get("tags") or "нет"
    text = (
        "💬 Синхронизация чатов\n"
        "Один FunPay-чат — одна тема Telegram. Обычный текст в теме отправляется покупателю.\n\n"
        f"Группа: {grp_label}\n"
        f"Теги: {tags_label}\n"
        "/sync_existing_chats — создать темы для ранее замеченных чатов (до 30)\n"
        "/sync_tags @username — упоминания при входящем сообщении; без имени — очистить.\n"
        "Тихие часы отключают звук в темах; переписка сохраняется."
    )
    chk = lambda b: "✅" if b else "◻️"
    kb = {
        "inline_keyboard": [
            [{"text": f"{chk(scfg.get('enabled'))} Синхронизация", "callback_data": "sync:enabled"}],
            [{"text": f"{chk(scfg.get('replies_to_funpay', True))} Ответы в FunPay", "callback_data": "sync:replies_to_funpay"}],
            [{"text": f"{chk(scfg.get('my_messages', True))} Мои сообщения", "callback_data": "sync:my_messages"}],
            [{"text": f"{chk(scfg.get('plugin_messages', True))} Сообщения плагинов", "callback_data": "sync:plugin_messages"}],
            [{"text": f"{chk(scfg.get('system_messages', True))} Системные сообщения", "callback_data": "sync:system_messages"}],
            [{"text": f"{chk(scfg.get('orders', True))} Заказы", "callback_data": "sync:orders"}],
            [{"text": "Привязать группу", "callback_data": "sync:bind"}],
            [{"text": "Отвязать группу", "callback_data": "sync:unbind"}],
        ]
    }
    return text, kb


async def forward_chat_to_sync_topic(funpay_chat_id: int, buyer_name: str, msg_text: str) -> None:
    """Создаёт тему в привязанной Telegram-супергруппе при необходимости и пересылает туда сообщение."""
    try:
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        if not scfg.get("enabled") or not scfg.get("group_id"):
            return
        cfg = await _load_cfg()
        tok = (cfg.get("bot_token") or "").strip()
        if not cfg.get("enabled") or not tok:
            return
        group_id = int(scfg["group_id"])
        topics: dict = scfg.get("topics") or {}
        tid = topics.get(str(funpay_chat_id))
        proxy = (cfg.get("proxy_url") or "").strip() or None
        async with httpx.AsyncClient(proxy=proxy, timeout=10.0) as client:
            if not tid:
                r = await client.post(
                    f"https://api.telegram.org/bot{tok}/createForumTopic",
                    json={"chat_id": group_id, "name": f"{buyer_name} (#{funpay_chat_id})"[:120]},
                )
                j = r.json()
                if j.get("ok"):
                    tid = j["result"]["message_thread_id"]
                    topics[str(funpay_chat_id)] = tid
                    scfg["topics"] = topics
                    await _save_json_setting(_SYNC_CONFIG_KEY, scfg)
            tags = f"{scfg.get('tags')} " if scfg.get("tags") else ""
            if tid:
                await client.post(
                    f"https://api.telegram.org/bot{tok}/sendMessage",
                    json={"chat_id": group_id, "message_thread_id": int(tid), "text": f"{tags}👤 {buyer_name}:\n{msg_text}"},
                )
    except Exception:
        pass


async def _send_or_edit(
    client: httpx.AsyncClient,
    tok: str,
    chat_id: int,
    text: str,
    kb: dict | None = None,
    message_id: int | None = None,
) -> None:
    payload: dict = {"chat_id": chat_id, "text": text}
    if kb is not None:
        payload["reply_markup"] = kb
    if message_id is not None:
        payload["message_id"] = message_id
        await client.post(f"https://api.telegram.org/bot{tok}/editMessageText", json=payload)
    else:
        await client.post(f"https://api.telegram.org/bot{tok}/sendMessage", json=payload)


async def _handle_callback(client: httpx.AsyncClient, tok: str, cb: dict, cfg: dict) -> None:
    cb_id = cb.get("id")
    data = str(cb.get("data") or "")
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    message_id = msg.get("message_id")
    user_id = (cb.get("from") or {}).get("id")

    if cfg.get("protect_mode") == "whitelist":
        allowed = {str(x).strip() for x in (cfg.get("whitelist_ids") or [])}
        if str(user_id) not in allowed and str(chat_id) not in allowed:
            await client.post(
                f"https://api.telegram.org/bot{tok}/answerCallbackQuery",
                json={"callback_query_id": cb_id, "text": "Нет доступа"},
            )
            return

    async def ack(note: str = "") -> None:
        await client.post(
            f"https://api.telegram.org/bot{tok}/answerCallbackQuery",
            json={"callback_query_id": cb_id, "text": note},
        )

    if data == "noop":
        await ack()
        return

    if data == "stats:refresh":
        txt, kb = await _build_stats_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        await ack("Обновлено")
        return

    if data == "profile:refresh":
        await ack("Обновляю профиль...")
        txt, kb = await _build_profile_payload(refresh_funpay=True)
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        return

    if data == "digest:refresh":
        txt, kb = await _build_digest_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        await ack("Обновлено")
        return

    if data.startswith("lots:"):
        page = int(data.split(":", 1)[1])
        txt, kb = await _build_lots_payload(page)
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        await ack()
        return

    if data.startswith("lot_toggle:"):
        _, lid_str, page_str = data.split(":", 2)
        page = int(page_str)
        lots_data = get_cache("lots", 600.0) or {"lots": []}
        lots = lots_data.get("lots", [])
        target = next((l for l in lots if str(l.get("id")) == lid_str), None)
        acc = await _get_active_acc()
        if not target or not acc:
            await ack("Лот или аккаунт не найден")
            return
        new_active = not bool(target.get("active"))
        await ack("Переключаем на FunPay...")
        try:
            from app.routers.lots import _update_lot_sync  # noqa: PLC0415

            await asyncio.to_thread(_update_lot_sync, acc.golden_key, acc.user_agent, int(lid_str), new_active, None)
            target["active"] = new_active
            lots_data["active_lots_count"] = sum(1 for l in lots if l.get("active"))
            set_cache("lots", lots_data)
            clear_cache("profile")
            txt, kb = await _build_lots_payload(page)
            await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        except Exception as exc:
            await client.post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                json={"chat_id": chat_id, "text": f"❌ Ошибка переключения лота #{lid_str}: {exc}"},
            )
        return

    if data.startswith("plug_toggle:"):
        pname = data.split(":", 1)[1]
        from app.main import plugin_manager  # noqa: PLC0415

        plist = plugin_manager.list_plugins()
        cur = next((p for p in plist if p.get("name") == pname), None)
        if cur:
            if cur.get("running"):
                await plugin_manager.stop_plugin(pname)
            else:
                await plugin_manager.start_plugin(pname)
        txt, kb = _build_plugins_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        await ack("Переключено")
        return

    if data == "tpl:new":
        _BOT_STATE["awaiting_template"].add(chat_id)
        await ack()
        await _send_or_edit(
            client,
            tok,
            chat_id,
            "Отправьте шаблон в формате:\nключевое слово = текст ответа\n\nНапример: гарантия = Гарантия на аккаунт 24 часа!",
        )
        return

    if data.startswith("tpl:del:"):
        rid = int(data.split(":", 2)[2])
        async with async_session_factory() as db:
            row = await db.get(AutoReplyRule, rid)
            if row:
                await db.delete(row)
                await db.commit()
        txt, kb = await _build_templates_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
        await ack("Удалено")
        return

    if data == "quiet:toggle":
        cur = await _load_json_setting(_TG_CONFIG_KEY, {})
        cur["quiet_enabled"] = not bool(cur.get("quiet_enabled", False))
        await _save_json_setting(_TG_CONFIG_KEY, cur)
        qon = cur["quiet_enabled"]
        await _send_or_edit(
            client,
            tok,
            chat_id,
            f"🔕 Тихие часы: {'включены 🌙' if qon else 'выключены 🔔'}",
            {"inline_keyboard": [[{"text": "Выключить" if qon else "Включить", "callback_data": "quiet:toggle"}]]},
            message_id,
        )
        await ack()
        return

    if data.startswith("sync:"):
        key = data.split(":", 1)[1]
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        if key == "bind":
            await ack()
            await _send_or_edit(
                client,
                tok,
                chat_id,
                "Чтобы привязать группу:\n"
                "1. Создайте супергруппу в Telegram и включите в ней «Темы» (Topics).\n"
                "2. Добавьте этого бота администратором с правом управления темами.\n"
                "3. Отправьте команду /bind_sync прямо в эту группу.",
            )
            return
        if key == "unbind":
            scfg["group_id"] = None
            scfg["group_title"] = ""
            scfg["enabled"] = False
            await _save_json_setting(_SYNC_CONFIG_KEY, scfg)
            txt, kb = await _build_sync_payload()
            await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
            await ack("Группа отвязана")
            return
        if key in ("enabled", "replies_to_funpay", "my_messages", "plugin_messages", "system_messages", "orders"):
            scfg[key] = not bool(scfg.get(key, True))
            await _save_json_setting(_SYNC_CONFIG_KEY, scfg)
            txt, kb = await _build_sync_payload()
            await _send_or_edit(client, tok, chat_id, txt, kb, message_id)
            await ack("Сохранено")
        return


async def _handle_command(
    client: httpx.AsyncClient,
    tok: str,
    chat_id: int,
    user_id: int,
    text: str,
    cfg: dict,
    msg_obj: dict,
) -> None:
    # Reply from Telegram Topic -> forward straight to FunPay chat!
    thread_id = msg_obj.get("message_thread_id")
    if thread_id and not text.strip().startswith("/"):
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        if scfg.get("enabled") and scfg.get("group_id") == chat_id and scfg.get("replies_to_funpay", True):
            topics = scfg.get("topics") or {}
            fp_chat_id = next((int(k) for k, v in topics.items() if int(v) == int(thread_id)), None)
            if fp_chat_id:
                acc = await _get_active_acc()
                if acc and acc.is_active:
                    from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

                    await asyncio.to_thread(_send_chat_message_sync, acc.golden_key, acc.user_agent, fp_chat_id, text.strip())
                    await client.post(
                        f"https://api.telegram.org/bot{tok}/sendMessage",
                        json={"chat_id": chat_id, "message_thread_id": thread_id, "text": "✅ Отправлено на FunPay"},
                    )
        return

    pmode = cfg.get("protect_mode", "none")
    if pmode == "whitelist":
        allowed = {str(x).strip() for x in (cfg.get("whitelist_ids") or [])}
        if str(user_id) not in allowed and str(chat_id) not in allowed:
            await _send_or_edit(client, tok, chat_id, "⛔ Доступ запрещён (нет в белом списке).")
            return
    elif pmode == "password" and chat_id not in _BOT_STATE["authed_chats"]:
        pwd = str(cfg.get("protect_password") or "")
        if text.strip() == pwd and pwd:
            _BOT_STATE["authed_chats"].add(chat_id)
            await _send_or_edit(client, tok, chat_id, "✅ Пароль принят! Введите /start или /help для списка команд.")
            return
        if not text.strip().startswith("/start"):
            await _send_or_edit(client, tok, chat_id, "🔒 Бот защищён паролем. Отправьте пароль для доступа:")
            return

    if chat_id in _BOT_STATE["awaiting_template"] and not text.strip().startswith("/"):
        _BOT_STATE["awaiting_template"].discard(chat_id)
        if "=" in text:
            kw, resp_txt = [s.strip() for s in text.split("=", 1)]
            if kw and resp_txt:
                async with async_session_factory() as db:
                    db.add(AutoReplyRule(keyword=kw, response_text=resp_txt, is_active=True))
                    await db.commit()
                txt, kb = await _build_templates_payload()
                await _send_or_edit(client, tok, chat_id, txt, kb)
                return
        await _send_or_edit(client, tok, chat_id, "❌ Неверный формат. Используйте: ключ = текст ответа")
        return

    parts = (text or "").strip().split()
    cmd = parts[0].split("@")[0].lower() if parts else ""

    if cmd == "/start":
        mini_url = str(cfg.get("miniapp_url") or os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL") or "").strip().rstrip("/")
        kb_start = None
        if mini_url.startswith("https://"):
            target_mini = mini_url if mini_url.endswith("/miniapp") or mini_url.endswith("/miniapp/") else f"{mini_url}/miniapp/"
            kb_start = {
                "inline_keyboard": [
                    [{"text": "📱 Открыть панель (Mini App)", "web_app": {"url": target_mini}}],
                ]
            }
        await _send_or_edit(
            client,
            tok,
            chat_id,
            "🎮 Target Manager Bot\n\n"
            "Доступные команды:\n"
            "• /profile — Подробный профиль: вывод (+1ч/+1д/+2д), продажи и возвраты\n"
            "• /stats — Сводка: плагины и доход, вывод, балансы\n"
            "• /lots — Управление лотами\n"
            "• /digest — Дайджест дня\n"
            "• /raise — Поднять лоты\n"
            "• /plugins — Плагины\n"
            "• /templates — Шаблоны сообщений\n"
            "• /quiet — Тихие часы\n"
            "• /sync — Синхронизация чатов с темами Telegram\n"
            "• /help — Справка по командам",
            kb_start,
        )
    elif cmd == "/help":
        await _send_or_edit(
            client,
            tok,
            chat_id,
            "📖 Команды бота\n"
            "────────────────────\n\n"
            "Аналитика\n"
            "🖊 /profile — Подробный профиль: доступно к выводу (+1ч/1д/2д), продажи и возвраты\n"
            "📊 /stats — Сводка по всем аккаунтам: включённые плагины и доход, сколько можно вывести, баланс аккаунта\n"
            "📅 /digest — Дайджест дня\n\n"
            "Управление\n"
            "📦 /lots — Управление лотами\n"
            "⬆️ /raise — Поднять лоты вручную\n"
            "🔌 /plugins — Плагины (вкл/выкл)\n\n"
            "Общение\n"
            "📋 /templates — Шаблоны сообщений\n\n"
            "Настройки\n"
            "🔕 /quiet — Тихие часы\n"
            "💬 /sync — Синхронизация чатов с темами Telegram\n"
            "📖 /help — Эта справка",
        )
    elif cmd == "/stats":
        txt, kb = await _build_stats_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/profile":
        txt, kb = await _build_profile_payload(refresh_funpay=False)
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/digest":
        txt, kb = await _build_digest_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/lots":
        txt, kb = await _build_lots_payload(0)
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/plugins":
        txt, kb = _build_plugins_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/templates":
        txt, kb = await _build_templates_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/sync":
        txt, kb = await _build_sync_payload()
        await _send_or_edit(client, tok, chat_id, txt, kb)
    elif cmd == "/bind_sync":
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        scfg["group_id"] = chat_id
        scfg["group_title"] = (msg_obj.get("chat") or {}).get("title") or "Группа"
        scfg["enabled"] = True
        await _save_json_setting(_SYNC_CONFIG_KEY, scfg)
        await _send_or_edit(client, tok, chat_id, f"✅ Группа «{scfg['group_title']}» привязана для синхронизации чатов!")
    elif cmd == "/sync_tags":
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        scfg["tags"] = " ".join(parts[1:]).strip()
        await _save_json_setting(_SYNC_CONFIG_KEY, scfg)
        await _send_or_edit(client, tok, chat_id, f"✅ Теги упоминаний обновлены: {scfg['tags'] or 'очищено'}")
    elif cmd == "/sync_existing_chats":
        scfg = await _load_json_setting(_SYNC_CONFIG_KEY, DEFAULT_SYNC_CFG)
        if not scfg.get("group_id"):
            await _send_or_edit(client, tok, chat_id, "❌ Сначала привяжите супергруппу командой /bind_sync внутри группы.")
            return
        chats = get_cache("chats", 600.0) or []
        created = 0
        for c in chats[:30]:
            cid_fp = c.get("chat_id")
            if cid_fp and str(cid_fp) not in (scfg.get("topics") or {}):
                await forward_chat_to_sync_topic(cid_fp, c.get("name") or f"Чат #{cid_fp}", "💬 Чат синхронизирован.")
                created += 1
        await _send_or_edit(client, tok, chat_id, f"✅ Создано тем для чатов: {created}")
    elif cmd == "/raise":
        acc = await _get_active_acc()
        if not acc or not acc.is_active:
            await _send_or_edit(client, tok, chat_id, "❌ Активный аккаунт FunPay не подключён.")
            return
        from app.routers.lots import _raise_lots_sync  # noqa: PLC0415

        raised = await asyncio.to_thread(_raise_lots_sync, acc.golden_key, acc.user_agent, None)
        if raised:
            await _send_or_edit(client, tok, chat_id, f"✅ {acc.funpay_username}: поднято категорий — {len(raised)}.")
        else:
            await _send_or_edit(
                client,
                tok,
                chat_id,
                f"⏳ Лоты аккаунта {acc.funpay_username} пока на ожидании. Поднятие не выполнялось.",
            )
    elif cmd == "/quiet":
        qon = bool(cfg.get("quiet_enabled", False))
        await _send_or_edit(
            client,
            tok,
            chat_id,
            f"🔕 Тихие часы: {'включены 🌙' if qon else 'выключены 🔔'}",
            {"inline_keyboard": [[{"text": "Выключить" if qon else "Включить", "callback_data": "quiet:toggle"}]]},
        )


async def tg_notify_bot_loop() -> None:
    offset = 0
    while True:
        try:
            cfg = await _load_cfg()
            tok = (cfg.get("bot_token") or "").strip()
            enabled = bool(cfg.get("enabled"))
            if not enabled or not tok:
                _BOT_STATE["running"] = False
                await asyncio.sleep(3)
                continue

            if _BOT_STATE["last_token"] != tok:
                _BOT_STATE["last_token"] = tok
                _BOT_STATE["authed_chats"].clear()
                _BOT_STATE["awaiting_template"].clear()
                offset = 0

            _BOT_STATE["running"] = True
            proxy = (cfg.get("proxy_url") or "").strip() or None
            async with httpx.AsyncClient(proxy=proxy, timeout=20.0) as client:
                r = await client.get(
                    f"https://api.telegram.org/bot{tok}/getUpdates",
                    params={"offset": offset, "timeout": 12},
                )
                data = r.json()
                if data.get("ok"):
                    for upd in data.get("result", []):
                        offset = max(offset, upd["update_id"] + 1)
                        if "callback_query" in upd:
                            await _handle_callback(client, tok, upd["callback_query"], cfg)
                            continue
                        msg = upd.get("message") or {}
                        txt = msg.get("text")
                        cid = (msg.get("chat") or {}).get("id")
                        uid = (msg.get("from") or {}).get("id")
                        if txt and cid and uid:
                            await _handle_command(client, tok, cid, uid, txt, cfg, msg)
                else:
                    await asyncio.sleep(5)
        except asyncio.CancelledError:
            _BOT_STATE["running"] = False
            break
        except Exception as exc:
            _BOT_STATE["running"] = False
            logger.debug("tg_notify_bot_loop error: %s", exc)
            await asyncio.sleep(4)

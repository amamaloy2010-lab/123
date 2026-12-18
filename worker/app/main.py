import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import io
import json
import logging
from pathlib import Path
import re
import tarfile
import time
from typing import Any

import httpx
import socketio
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select

from app.cache import get_cache, set_cache
from app.config import settings
from app.core.plugin_manager import PluginManager
from app.core.template_vars import (
    build_template_context,
    fetch_order_template_info_sync,
    render_template,
    send_chat_sequence,
    template_needs_order_info,
)
from app.database import async_session_factory, engine, init_db
from app.models import AutoDeliveryRule, AutoReplyRule, FunPayAccount, OrderRecord, Setting
from app.routers.accounts import router as accounts_router
from app.routers.auth import router as auth_router
from app.routers.chats import (
    _fetch_chat_history_sync,
    _send_chat_message_sync,
    _sync_chats_from_funpay,
    router as chats_router,
)
from app.routers.extras import router as extras_router, send_tg_event
from app.routers.autorobux import router as autorobux_router
from app.routers.autorefund import router as autorefund_router
from app.routers.autoresponder import router as autoresponder_router
from app.routers.autosmm import router as autosmm_router
from app.routers.autostars import router as autostars_router
from app.routers.autoticket import router as autoticket_router
from app.routers.rentsteam import router as rentsteam_router
from app.routers.funpay import fetch_funpay_profile_sync, router as funpay_router
from app.routers.license import router as license_router
from app.routers.lots import _raise_lots_detailed_sync, _raise_lots_sync, router as lots_router
from app.routers.orders import (
    _deliver_order_sync,
    _fetch_orders_sync,
    router as orders_router,
)
from app.routers.stats import compute_stats_summary, router as stats_router
from app.routers.plugins import router as plugins_router
from app.routers.settings import router as settings_router
from app.routers.vps import router as vps_router
from app.sockets import emit_log, sio
from app.tg_notify_bot import forward_chat_to_sync_topic, tg_notify_bot_loop

logger = logging.getLogger(__name__)
WORKER_VERSION = "1.1.26"
plugin_manager = PluginManager(plugins_dir=settings.plugins_dir)
LICENSE_CHECK_INTERVAL_SECONDS = 600
FUNPAY_SYNC_INTERVAL_SECONDS = 45

_FUNPAY_RUNNER_CHAT_WAKE = asyncio.Event()
_FUNPAY_RUNNER_ORDER_WAKE = asyncio.Event()
_RUNNER_LAST_OK_AT: float = 0.0
_BG_TASKS: set[asyncio.Task[Any]] = set()


def _spawn_bg(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


def _runner_idle_sec(fast_runner_sec: float = 30.0, fallback_sec: float = 8.0) -> float:
    """Если быстрый поллер /runner/ активен, реже делаем тяжёлые HTML-сверки; иначе 8с."""
    if _RUNNER_LAST_OK_AT > 0 and (time.monotonic() - _RUNNER_LAST_OK_AT) < 35.0:
        return float(fast_runner_sec)
    return float(fallback_sec)


async def _wait_funpay_wake(event: asyncio.Event, base_sec: float) -> None:
    """Спит до следующего события /runner/ или истечения base_sec (учитывая 429-бэкофф)."""
    if _should_skip_funpay_cycle():
        await _sleep_funpay_loop(base_sec)
        event.clear()
        return
    if event.is_set():
        event.clear()
        await asyncio.sleep(0.05)
        return
    try:
        await asyncio.wait_for(event.wait(), timeout=float(base_sec))
    except asyncio.TimeoutError:
        pass
    finally:
        event.clear()


async def _emit_stats_update_bg() -> None:
    try:
        async with async_session_factory() as sdb:
            await sio.emit("stats_update", await compute_stats_summary(sdb, "week"))
    except Exception:
        pass

_FUNPAY_BACKOFF_UNTIL = 0.0
_FUNPAY_BACKOFF_STREAK = 0
_FUNPAY_LAST_BACKOFF_AT = 0.0
_SEEN_PROXY_EPOCH = 0


def _is_funpay_throttle_or_conn_error(exc: Exception) -> tuple[bool, bool]:
    """Возвращает (is_rate_limit_429, is_conn_or_retry_error)."""
    from app.funpay_session import is_network_error, is_rate_limit_error  # noqa: PLC0415

    msg = f"{type(exc).__name__}: {exc}".lower()
    is_429 = is_rate_limit_error(exc)
    is_conn = (
        is_network_error(exc)
        or "funpayunavailable" in msg
        or "max retries exceeded" in msg
        or "connectionpool" in msg
        or "connectionerror" in msg
        or "timed out" in msg
        or "timeout" in msg
        or "remotedisconnected" in msg
        or "connection reset" in msg
    )
    return is_429, is_conn


def _register_funpay_backoff(exc: Exception) -> tuple[bool, float]:
    """Ставит общую защитную паузу для всех циклов синхронизации FunPay без каскадного умножения от параллельных потоков."""
    global _FUNPAY_BACKOFF_UNTIL, _FUNPAY_BACKOFF_STREAK, _FUNPAY_LAST_BACKOFF_AT
    from app.funpay_session import funpay_cooldown_left, report_funpay_error  # noqa: PLC0415

    is_429, is_conn = _is_funpay_throttle_or_conn_error(exc)
    if not (is_429 or is_conn):
        return False, 0.0
    now_mono = time.monotonic()
    # Если пауза уже активна или недавно выставлена другой корутиной (в ту же волну <= 12с),
    # не увеличиваем _FUNPAY_BACKOFF_STREAK повторно.
    if now_mono < _FUNPAY_BACKOFF_UNTIL or (now_mono - _FUNPAY_LAST_BACKOFF_AT) < 12.0:
        return is_429, max(0.0, _FUNPAY_BACKOFF_UNTIL - now_mono)
    rep_429, rep_cd = report_funpay_error(exc)
    is_429 = is_429 or rep_429
    _FUNPAY_LAST_BACKOFF_AT = now_mono
    _FUNPAY_BACKOFF_STREAK = min(_FUNPAY_BACKOFF_STREAK + 1, 5)
    if is_429:
        steps = (15.0, 30.0, 60.0, 90.0, 120.0)
    else:
        steps = (10.0, 20.0, 30.0, 60.0, 90.0)
    delay = max(steps[min(_FUNPAY_BACKOFF_STREAK - 1, len(steps) - 1)], float(rep_cd or funpay_cooldown_left()))
    _FUNPAY_BACKOFF_UNTIL = max(_FUNPAY_BACKOFF_UNTIL, now_mono + delay)
    return is_429, max(0.0, _FUNPAY_BACKOFF_UNTIL - now_mono)


def _clear_funpay_backoff() -> None:
    global _FUNPAY_BACKOFF_STREAK, _FUNPAY_LAST_BACKOFF_AT
    from app.funpay_session import reset_funpay_breaker  # noqa: PLC0415

    _FUNPAY_BACKOFF_STREAK = 0
    _FUNPAY_LAST_BACKOFF_AT = 0.0
    reset_funpay_breaker()


def _sync_backoff_with_proxy_epoch() -> None:
    global _FUNPAY_BACKOFF_UNTIL, _FUNPAY_BACKOFF_STREAK, _FUNPAY_LAST_BACKOFF_AT, _SEEN_PROXY_EPOCH
    from app.funpay_session import get_proxy_epoch  # noqa: PLC0415

    ep = get_proxy_epoch()
    if ep != _SEEN_PROXY_EPOCH:
        _SEEN_PROXY_EPOCH = ep
        _FUNPAY_BACKOFF_UNTIL = 0.0
        _FUNPAY_BACKOFF_STREAK = 0
        _FUNPAY_LAST_BACKOFF_AT = 0.0


def _should_skip_funpay_cycle() -> bool:
    from app.funpay_session import funpay_available  # noqa: PLC0415

    _sync_backoff_with_proxy_epoch()
    return (not funpay_available()) or (time.monotonic() < _FUNPAY_BACKOFF_UNTIL)


async def _sleep_funpay_loop(base_sec: float) -> None:
    from app.funpay_session import funpay_cooldown_left  # noqa: PLC0415

    _sync_backoff_with_proxy_epoch()
    now_mono = time.monotonic()
    rem = max(float(funpay_cooldown_left()), max(0.0, _FUNPAY_BACKOFF_UNTIL - now_mono))
    await asyncio.sleep(max(float(base_sec), rem))


async def license_check_loop(fastapi_app: FastAPI) -> None:
    control_base = (
        settings.control_url.rstrip("/")
        if settings.control_url
        else f"http://127.0.0.1:{settings.port}"
    )
    while True:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{control_base}/api/license/check",
                    params={"worker_key": settings.worker_key},
                )
                if resp.status_code == 200:
                    data = resp.json() if resp.content else {}
                    # Блокируем плагины ТОЛЬКО когда сервер явно сказал active=false.
                    # Если поля нет/ошибка формата — не отключаем (fail-open),
                    # иначе оплаченные заказы игнорируются при сбое проверки.
                    if isinstance(data, dict) and "active" in data:
                        active = bool(data.get("active"))
                        if plugin_manager.is_licensed != active:
                            logger.warning(
                                "Лицензия: %s", "активна" if active else "истекла"
                            )
                        plugin_manager.is_licensed = active
                        fastapi_app.state.is_licensed = active
        except asyncio.CancelledError:
            break
        except Exception as exc:
            # Недоступность сервера лицензий не должна выключать плагины
            logger.debug("License check skipped: %s", exc)

        await asyncio.sleep(LICENSE_CHECK_INTERVAL_SECONDS)


async def funpay_sync_loop() -> None:
    from app.funpay_session import invalidate_fp_account  # noqa: PLC0415

    unauth_strikes: dict[int, int] = {}
    await asyncio.sleep(2)
    while True:
        try:
            if _should_skip_funpay_cycle():
                await _sleep_funpay_loop(FUNPAY_SYNC_INTERVAL_SECONDS)
                continue
            async with async_session_factory() as db:
                # Автовосстановление аккаунтов с сохранённым golden_key, если старый воркер отключил их при разовом сбое
                disabled_res = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(False))
                )
                for stale_acc in disabled_res.scalars().all():
                    if stale_acc.golden_key:
                        stale_acc.is_active = True
                        await db.commit()
                        await emit_log(
                            "info",
                            "Автовосстановление активной сессии FunPay после сбоя",
                            plugin="FunPay",
                            category="services",
                            account=stale_acc.funpay_username,
                            dedupe_sec=300.0,
                        )

                result = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                )
                accounts = result.scalars().all()

                for acc in accounts:
                    try:
                        try:
                            profile = await asyncio.to_thread(
                                fetch_funpay_profile_sync, acc.golden_key, acc.user_agent, False, False
                            )
                        except Exception as first_exc:
                            if "Unauthorized" in type(first_exc).__name__:
                                await asyncio.to_thread(invalidate_fp_account, acc.golden_key, acc.user_agent)
                                profile = await asyncio.to_thread(
                                    fetch_funpay_profile_sync, acc.golden_key, acc.user_agent, False, False
                                )
                            else:
                                raise
                        unauth_strikes[acc.id] = 0
                        prev_prof = get_cache("profile") or {}
                        acc.funpay_username = profile["username"] or acc.funpay_username
                        acc.funpay_id = profile["id"] or acc.funpay_id
                        if profile["balance"] > 0 or prev_prof.get("balance") in (None, 0):
                            acc.balance = profile["balance"]
                        if profile.get("lots") or not prev_prof.get("total_lots_count"):
                            acc.active_lots_count = profile["active_lots_count"]
                        acc.last_sync = datetime.now(timezone.utc)
                        await db.commit()

                        payload = {
                            "funpay_username": acc.funpay_username,
                            "funpay_id": acc.funpay_id,
                            "balance": acc.balance,
                            "total_lots_count": profile.get("total_lots_count") or prev_prof.get("total_lots_count") or acc.active_lots_count,
                            "active_lots_count": acc.active_lots_count,
                            "global_hidden": profile.get("global_hidden", False),
                            "is_active": True,
                            "last_sync": acc.last_sync.isoformat(),
                            "rating": profile.get("rating") or prev_prof.get("rating") or "",
                            "reviews_count": profile.get("reviews_count") or prev_prof.get("reviews_count") or 0,
                            "avatar_url": profile.get("avatar_url") or prev_prof.get("avatar_url") or "",
                            "today_revenue": profile.get("today_revenue", 0.0),
                            "today_orders": profile.get("today_orders", 0),
                            "active_orders_count": profile.get("active_orders_count", 0),
                        }
                        set_cache("profile", payload)
                        if profile.get("lots"):
                            lots_payload = {
                                "total_lots_count": len(profile["lots"]),
                                "active_lots_count": sum(1 for l in profile["lots"] if l.get("active")),
                                "global_hidden": profile.get("global_hidden", False),
                                "lots": profile["lots"],
                            }
                            set_cache("lots", lots_payload)
                            await sio.emit("lots_update", lots_payload)
                        await sio.emit("funpay_update", payload)
                        await sio.emit("funpay_profile_update", payload)
                        _clear_funpay_backoff()
                    except Exception as exc:
                        err_name = type(exc).__name__
                        if "Unauthorized" in err_name:
                            strikes = unauth_strikes.get(acc.id, 0) + 1
                            unauth_strikes[acc.id] = strikes
                            # Не отключаем аккаунт навсегда при временном 403/прокси-сбое: пробуем дальше
                            if strikes >= 3:
                                await emit_log(
                                    "error",
                                    "Ошибка авторизации FunPay (проверьте Golden Key / прокси)",
                                    plugin="FunPay",
                                    category="services",
                                    account=acc.funpay_username,
                                    dedupe_sec=300.0,
                                )
                                await send_tg_event("key_error", "🔑 Ошибка Golden Key: FunPay не принимает куки или сбой прокси.")
                            else:
                                await emit_log(
                                    "warn",
                                    f"Временная ошибка сессии FunPay ({strikes}/3), повторяем...",
                                    plugin="FunPay",
                                    category="services",
                                    account=acc.funpay_username,
                                    dedupe_sec=60.0,
                                )
                        else:
                            is_429, pause_sec = _register_funpay_backoff(exc)
                            logger.warning("Transient FunPay sync error (%s): %s", err_name, exc)
                            msg = (
                                f"Лимит запросов FunPay (429) — пауза синхронизации на {int(round(pause_sec))} сек."
                                if is_429
                                else f"Сбой синхронизации FunPay ({err_name}): {exc}"
                            )
                            await emit_log(
                                "warn",
                                msg,
                                plugin="FunPay",
                                category="services",
                                account=acc.funpay_username,
                                dedupe_sec=180.0,
                            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("FunPay sync loop error: %s", exc)
            await emit_log("error", f"Ошибка цикла синхронизации FunPay: {exc}", plugin="FunPay", category="services", dedupe_sec=120.0)
        await _sleep_funpay_loop(FUNPAY_SYNC_INTERVAL_SECONDS)


def _fetch_order_review_info_sync(golden_key: str, user_agent: str, order_id: str) -> dict:
    return fetch_order_template_info_sync(golden_key, user_agent, order_id)


def _normalize_bang_commands(text: str) -> str:
    """Убирает пробелы после '!' и '/' (например, '! выдать' -> '!выдать', '! робуксы' -> '!робуксы')."""
    return re.sub(r"(^|[\s,.;:(\[])([!/]+)\s+", r"\1\2", (text or "").lower()).strip()


def _extract_sys_buyer(msg_text: str) -> str:
    m = re.search(r"покупатель\s+([^\s.,!?;:\"'()<>#]+)", msg_text or "", re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _is_self_buyer(buyer_name: str, acc: FunPayAccount) -> bool:
    b = (buyer_name or "").strip().lower()
    me = (getattr(acc, "funpay_username", "") or "").strip().lower()
    return bool(b and me and b == me)


def _update_purchase_chat_from_msgs(
    msgs: list[dict], acc: FunPayAccount, state_map: dict, cid: int
) -> bool:
    """Определяет по системным сообщениям чата, является ли текущий аккаунт покупателем в этом чате."""
    import time as _time  # noqa: PLC0415

    purchase_chats = state_map.setdefault("purchase_chats", {})
    now = _time.time()
    # Чистим старые записи старше 7 дней
    stale = [k for k, ts in purchase_chats.items() if now - float(ts or 0) > 7 * 86400]
    for k in stale:
        purchase_chats.pop(k, None)

    latest_role: bool | None = None
    for m in msgs or []:
        t = str(m.get("text") or "").lower()
        if any(
            kw in t
            for kw in (
                "оплатил заказ",
                "подтвердил успешное выполнение",
                "написал отзыв к заказу",
                "изменил отзыв к заказу",
                "вернул деньги",
            )
        ):
            buyer = _extract_sys_buyer(str(m.get("text") or ""))
            if buyer:
                latest_role = _is_self_buyer(buyer, acc)

    key = str(cid)
    if latest_role is True:
        purchase_chats[key] = now
    elif latest_role is False:
        purchase_chats.pop(key, None)
    return key in purchase_chats


async def _process_cardinal_features(
    cfg: dict,
    acc: FunPayAccount,
    cid: int,
    sender_name: str,
    msg_text: str,
    state_map: dict,
    state_path: Path,
    chat_name: str = "",
    is_purchase_chat: bool = False,
) -> None:
    import json as _json  # noqa: PLC0415
    import re as _re  # noqa: PLC0415
    import time as _time  # noqa: PLC0415

    if cfg is None:
        cfg = {}
    greeted_map = state_map.setdefault("greeted", {})
    confirmed_set = set(state_map.setdefault("confirmed_orders", []))
    reviewed_set = set(state_map.setdefault("reviewed_orders", []))

    def _save_state() -> None:
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(_json.dumps(state_map), encoding="utf-8")
        except Exception:
            pass

    low = msg_text.lower()
    is_sys = (
        "funpay" in sender_name.lower()
        or sender_name.lower() == "система"
        or "оплатил заказ" in low
        or "подтвердил успешное выполнение" in low
        or "написал отзыв к заказу" in low
        or "изменил отзыв к заказу" in low
        or "возвращён" in low
    )

    # 1. Ответ на подтверждение заказа (строго 1 раз на заказ) + событие в Desktop
    if "подтвердил успешное выполнение заказа" in low:
        m_ord = _re.search(r"#([A-Z0-9]{5,12})", msg_text)
        oid = m_ord.group(1) if m_ord else ""
        uname = _extract_sys_buyer(msg_text) or sender_name
        # Если покупателем является наш собственный аккаунт — это наша покупка у другого продавца, не отвечаем!
        if _is_self_buyer(uname, acc):
            state_map.setdefault("purchase_chats", {})[str(cid)] = _time.time()
            _save_state()
            return
        if oid and oid in confirmed_set:
            return
        await sio.emit("order_confirmed", {"order_id": oid, "buyer": uname, "chat_id": cid})
        if oid:
            try:
                from app.core.hold_tracker import record_order_confirmed  # noqa: PLC0415

                ord_price = 0.0
                async with async_session_factory() as _hdb:
                    _rec = (
                        await _hdb.execute(select(OrderRecord).where(OrderRecord.order_id == oid))
                    ).scalar_one_or_none()
                    if _rec is not None:
                        ord_price = float(_rec.price or 0.0)
                record_order_confirmed(oid, ord_price, "RUB")
            except Exception:
                pass
        try:
            await plugin_manager.dispatch_event({
                "type": "order_confirmed",
                "order_id": oid,
                "buyer": uname,
                "chat_id": cid,
                "account": {
                    "id": acc.id,
                    "username": acc.funpay_username,
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent,
                },
            })
        except Exception:
            pass
        if not cfg.get("confirm_enabled"):
            if oid:
                state_map["confirmed_orders"] = list(confirmed_set | {oid})[-500:]
                _save_state()
            return
        tpl = str(cfg.get("confirm_text") or "").strip()
        if tpl:
            order_info: dict = {}
            if oid and template_needs_order_info(tpl):
                try:
                    order_info = await asyncio.to_thread(
                        fetch_order_template_info_sync, acc.golden_key, acc.user_agent, oid
                    )
                except Exception:
                    order_info = {}
            ctx = build_template_context(
                username=uname,
                message_text=msg_text,
                chat_id=cid,
                chat_name=chat_name or uname,
                order_id=oid,
                order_info=order_info,
            )
            reply = render_template(tpl, ctx)
            if cfg.get("confirm_watermark") and reply.strip() and not reply.lstrip().startswith(("🤖", "🦜")):
                reply = f"🤖 {reply}"
            await send_chat_sequence(acc.golden_key, acc.user_agent, cid, reply)
            if oid:
                state_map["confirmed_orders"] = list(confirmed_set | {oid})[-500:]
                _save_state()
            await emit_log("info", f"Cardinal: ответ на подтверждение заказа #{oid}", plugin="Cardinal")
        return

    # 2. Ответ на отзывы 1★–5★ (строго 1 раз на заказ) + событие в Desktop
    reviews_cfg = cfg.get("reviews") or {}
    if "написал отзыв к заказу" in low or "изменил отзыв к заказу" in low:
        m_ord = _re.search(r"#([A-Z0-9]{5,12})", msg_text)
        oid = m_ord.group(1) if m_ord else ""
        uname = _extract_sys_buyer(msg_text) or sender_name
        # Если отзыв оставил наш же аккаунт (покупка у другого продавца) — никогда не отвечаем и не перезаписываем свой отзыв!
        if _is_self_buyer(uname, acc):
            state_map.setdefault("purchase_chats", {})[str(cid)] = _time.time()
            _save_state()
            return
        if oid and oid in reviewed_set and "изменил отзыв" not in low:
            return
        order_info: dict = {}
        if oid:
            try:
                order_info = await asyncio.to_thread(
                    _fetch_order_review_info_sync, acc.golden_key, acc.user_agent, oid
                )
            except Exception:
                order_info = {}
        # Дополнительная проверка роли прямо по HTML страницы заказа FunPay
        if order_info.get("is_buyer_order") or _is_self_buyer(str(order_info.get("buyer_name") or ""), acc):
            state_map.setdefault("purchase_chats", {})[str(cid)] = _time.time()
            _save_state()
            return
        stars = int(order_info.get("stars") or 5)
        order_title = str(order_info.get("order_title") or "")
        await sio.emit("new_review", {
            "order_id": oid,
            "rating": int(stars),
            "buyer": uname,
            "text": msg_text,
            "order_title": order_title,
            "edited": "изменил отзыв" in low,
        })
        rcfg = (reviews_cfg.get(str(stars)) or reviews_cfg.get(stars) or {}) if isinstance(reviews_cfg, dict) else {}
        cardinal_will_reply = bool(rcfg.get("enabled") and str(rcfg.get("text") or "").strip())

        # Событие отправляем всегда, но с флагом cardinal_replied — чтобы AutoResponder
        # не дублировал ответ Cardinal, а RentSteam и другие плагины могли начислить бонус за отзыв.
        try:
            await plugin_manager.dispatch_event({
                "type": "new_review",
                "edited": "изменил отзыв" in low,
                "cardinal_replied": cardinal_will_reply,
                "review": {
                    "chat_id": cid,
                    "chat_name": chat_name or uname,
                    "rating": int(stars),
                    "text": str(msg_text or ""),
                    "buyer_name": uname,
                    "order_id": oid,
                    "order_title": order_title,
                    "order_params": str(order_info.get("order_params") or ""),
                    "order_desc_and_params": str(order_info.get("order_desc_and_params") or ""),
                    "order_desc_or_params": str(order_info.get("order_desc_or_params") or ""),
                    "game": str(order_info.get("game") or ""),
                    "category": str(order_info.get("category") or ""),
                    "category_fullname": str(order_info.get("category_fullname") or ""),
                },
                "account": {
                    "id": acc.id,
                    "username": acc.funpay_username,
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent,
                },
            })
        except Exception as _pg_exc:
            logger.debug("Review dispatch skipped: %s", _pg_exc)

        if cardinal_will_reply:
            ctx = build_template_context(
                username=uname,
                message_text=msg_text,
                chat_id=cid,
                chat_name=chat_name or uname,
                order_id=oid,
                order_info=order_info,
                rating=stars,
                review_text=msg_text,
            )
            reply = render_template(str(rcfg["text"]), ctx)
            try:
                from app.routers.funpay import _send_review_reply_sync  # noqa: PLC0415

                await asyncio.to_thread(
                    _send_review_reply_sync, acc.golden_key, acc.user_agent, oid, reply, stars
                )
            except Exception:
                await asyncio.to_thread(_send_chat_message_sync, acc.golden_key, acc.user_agent, cid, reply)
            if oid:
                state_map["reviewed_orders"] = list(reviewed_set | {oid})[-500:]
                _save_state()
            await emit_log("info", f"Cardinal: автоответ на отзыв {stars}★ по заказу #{oid}", plugin="Cardinal")
        return

    # 3. Пользовательские команды и триггеры (!робуксы и др.)
    # Legacy-команды Cardinal отключены: блок убран из настроек аккаунта,
    # их заменяет плагин AutoResponder (раздел «Команды»). Иначе бот отвечал бы
    # «невидимо» на правила, которых пользователь уже не видит в интерфейсе.
    low_norm = _normalize_bang_commands(msg_text)

    # 4. Приветственное сообщение (никогда не приветствуем самого бота FunPay или продавца нашей покупки)
    if cfg.get("greeting_enabled"):
        if is_purchase_chat:
            return
        if "funpay" in sender_name.lower() or sender_name.lower() == "система":
            return
        if cfg.get("greeting_ignore_system", True) and is_sys:
            return
        triggers_raw = str(cfg.get("greeting_triggers") or "").strip().lower()
        if triggers_raw:
            trigs = [_normalize_bang_commands(t) for t in triggers_raw.split(",") if t.strip()]
            if trigs and not any((t in low or t in low_norm) for t in trigs):
                return
        now = _time.time()
        key = str(cid)
        prev_ts = float(greeted_map.get(key) or 0.0)
        if cfg.get("greeting_only_new", True) and prev_ts > 0:
            return
        cd_days = max(0.0, float(cfg.get("greeting_cooldown_days") or 0))
        if prev_ts > 0 and cd_days > 0 and (now - prev_ts) < cd_days * 86400:
            return
        tpl = str(cfg.get("greeting_text") or "").strip()
        if tpl:
            ctx = build_template_context(
                username=sender_name,
                message_text=msg_text,
                chat_id=cid,
                chat_name=chat_name or sender_name,
            )
            reply = render_template(tpl, ctx)
            await send_chat_sequence(acc.golden_key, acc.user_agent, cid, reply)
            greeted_map[key] = now
            _save_state()
            await emit_log("info", f"Cardinal: приветствие отправлено в чат #{cid}", plugin="Cardinal")


async def chats_sync_loop() -> None:
    import json as _json  # noqa: PLC0415

    last_seen: dict[int, str] = {}
    last_mid: dict[int, int] = {}
    seeded_accounts: set[int] = set()
    preloaded_chats: set[int] = set()
    state_path = Path(__file__).resolve().parent.parent / "data" / "cardinal_state.json"
    legacy_greeted_path = Path(__file__).resolve().parent.parent / "data" / "cardinal_greeted.json"
    try:
        if state_path.exists():
            state_map: dict = _json.loads(state_path.read_text(encoding="utf-8"))
        elif legacy_greeted_path.exists():
            state_map = {"greeted": _json.loads(legacy_greeted_path.read_text(encoding="utf-8"))}
        else:
            state_map = {}
    except Exception:
        state_map = {}

    def _to_int_id(val: object) -> int:
        s = str(val or "").strip()
        return int(s) if s.isdigit() else 0

    await asyncio.sleep(3)
    while True:
        try:
            if _should_skip_funpay_cycle():
                await _sleep_funpay_loop(2)
                continue
            async with async_session_factory() as db:
                acc_res = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                )
                accounts = acc_res.scalars().all()
                rules_res = await db.execute(
                    select(AutoReplyRule).where(AutoReplyRule.is_active.is_(True))
                )
                rules = rules_res.scalars().all()
                cardinal_row = await db.get(Setting, "cardinal_features")
                try:
                    cardinal_cfg = _json.loads(cardinal_row.value) if cardinal_row and cardinal_row.value else {}
                except Exception:
                    cardinal_cfg = {}

                for acc in accounts:
                    chats = await asyncio.to_thread(
                        _sync_chats_from_funpay, acc.golden_key, acc.user_agent
                    )
                    set_cache("chats", chats)
                    await sio.emit("chats_update", {"chats": chats})

                    is_initial_seed = acc.id not in seeded_accounts
                    if is_initial_seed:
                        from app.funpay_session import funpay_available  # noqa: PLC0415

                        flag_key = f"finance_full_sync_done_{acc.id}"
                        has_full = (await db.execute(select(Setting).where(Setting.key == flag_key))).scalar_one_or_none()
                        if not has_full and funpay_available():
                            from app.routers.stats import sync_all_funpay_history_bg  # noqa: PLC0415

                            asyncio.create_task(sync_all_funpay_history_bg(acc.id))
                    if is_initial_seed:
                        for ch in chats:
                            cid_i = ch["chat_id"]
                            if not ch.get("unread"):
                                last_seen[cid_i] = f"{ch.get('last_msg_id', '')}|{ch['last_message']}"
                                mid_i = _to_int_id(ch.get("last_msg_id"))
                                if mid_i:
                                    last_mid[cid_i] = mid_i
                        seeded_accounts.add(acc.id)
                        continue

                    for ch in chats:
                        cid = ch["chat_id"]
                        msg_text = ch["last_message"]
                        sig = f"{ch.get('last_msg_id', '')}|{msg_text}"
                        if ch["unread"] or last_seen.get(cid) != sig:
                            last_seen[cid] = sig
                            preloaded_chats.discard(cid)
                            try:
                                msgs = await asyncio.to_thread(
                                    _fetch_chat_history_sync, acc.golden_key, acc.user_agent, cid
                                )
                                if isinstance(msgs, list) and msgs:
                                    set_cache(f"chat_msgs_{cid}", msgs)
                            except Exception:
                                msgs = []

                            prev_mid = last_mid.get(cid, 0)
                            if msgs:
                                max_mid = max((_to_int_id(m.get("id")) for m in msgs), default=0)
                                if max_mid:
                                    last_mid[cid] = max(prev_mid, max_mid)
                                if prev_mid > 0:
                                    new_msgs = [m for m in msgs if _to_int_id(m.get("id")) > prev_mid]
                                else:
                                    # Берём хвостовые сообщения после последнего нашего ответа (или последнее)
                                    tail: list[dict] = []
                                    for m in reversed(msgs):
                                        if m.get("by_bot"):
                                            break
                                        tail.append(m)
                                    new_msgs = list(reversed(tail)) if tail else [msgs[-1]]
                            else:
                                new_msgs = [
                                    {
                                        "id": ch.get("last_msg_id") or "",
                                        "author": ch.get("name", "Покупатель"),
                                        "text": msg_text,
                                        "by_bot": False,
                                    }
                                ]

                            is_purchase_chat = _update_purchase_chat_from_msgs(msgs, acc, state_map, cid)

                            for m in new_msgs:
                                m_text = str(m.get("text") or "").strip()
                                m_author = str(m.get("author") or ch.get("name") or "Покупатель")
                                if not m_text:
                                    continue
                                if m.get("by_bot"):
                                    continue

                                m_text_low = m_text.lower()
                                if any(
                                    kw in m_text_low
                                    for kw in (
                                        "оплатил заказ",
                                        "подтвердил успешное выполнение",
                                        "написал отзыв к заказу",
                                        "изменил отзыв к заказу",
                                        "вернул деньги",
                                    )
                                ):
                                    sys_buyer = _extract_sys_buyer(m_text)
                                    if sys_buyer:
                                        if _is_self_buyer(sys_buyer, acc):
                                            is_purchase_chat = True
                                            state_map.setdefault("purchase_chats", {})[str(cid)] = time.time()
                                        else:
                                            is_purchase_chat = False
                                            state_map.get("purchase_chats", {}).pop(str(cid), None)

                                m_author_low = m_author.lower()
                                is_sys_msg = (
                                    "funpay" in m_author_low
                                    or m_author_low == "система"
                                )

                                try:
                                    await _process_cardinal_features(
                                        cardinal_cfg,
                                        acc,
                                        cid,
                                        m_author,
                                        m_text,
                                        state_map,
                                        state_path,
                                        chat_name=str(ch.get("name") or m_author),
                                        is_purchase_chat=is_purchase_chat,
                                    )
                                except Exception as c_exc:
                                    logger.debug("Cardinal feature error: %s", c_exc)
                                    await emit_log(
                                        "error",
                                        f"Cardinal: ошибка обработки ({c_exc})",
                                        plugin="Cardinal",
                                        category="plugins",
                                        account=acc.funpay_username,
                                        dedupe_sec=60.0,
                                    )

                                if is_sys_msg:
                                    low_sys = (m_text or "").lower()
                                    if any(
                                        kw in low_sys
                                        for kw in ("оплатил заказ", "подтвердил", "вернул деньги", "отзыв")
                                    ):
                                        _FUNPAY_RUNNER_ORDER_WAKE.set()
                                    continue

                                await plugin_manager.dispatch_event({
                                    "type": "new_message",
                                    "chat": {
                                        **ch,
                                        "last_message": m_text,
                                        "msg_id": str(m.get("id") or ""),
                                        "author": m_author,
                                    },
                                    "is_my_purchase_chat": is_purchase_chat,
                                    # Если Cardinal уже приветствует в этом аккаунте — плагин
                                    # не должен приветствовать повторно (иначе два сообщения).
                                    "cardinal_greeting": bool(cardinal_cfg.get("greeting_enabled")),
                                    "account": {
                                        "id": acc.id,
                                        "username": acc.funpay_username,
                                        "golden_key": acc.golden_key,
                                        "user_agent": acc.user_agent,
                                    },
                                })
                                ch_evt = {
                                    **ch,
                                    "last_message": m_text,
                                    "msg_id": str(m.get("id") or ""),
                                    "author": m_author,
                                }
                                await sio.emit("chat_message", ch_evt)
                                _spawn_bg(forward_chat_to_sync_topic(cid, m_author, m_text))
                                acc_name = getattr(acc, "funpay_username", None) or f"#{acc.id}"
                                msg_kb = {
                                    "inline_keyboard": [
                                        [
                                            {"text": "💬 Ответить", "callback_data": f"fp_reply:{acc.id}:{cid}"},
                                            {"text": "📋 Шаблоны", "callback_data": f"fp_tpl:{acc.id}:{cid}"},
                                        ],
                                        [{"text": "📜 История", "callback_data": f"fp_hist:{acc.id}:{cid}"}],
                                    ]
                                }
                                norm_msg = _normalize_bang_commands(m_text)
                                if "!позвать" in norm_msg or "!зов" in norm_msg:
                                    _spawn_bg(
                                        send_tg_event(
                                            "call_seller",
                                            f"📣 Вызов продавца\n"
                                            f"────────────────────\n"
                                            f"✉️ От: {m_author}\n"
                                            f"👤 Аккаунт: {acc_name}\n"
                                            f"💬 Чат: #{cid}\n\n"
                                            f"💬 Текст: {m_text}",
                                            reply_markup=msg_kb,
                                        )
                                    )
                                else:
                                    _spawn_bg(
                                        send_tg_event(
                                            "message",
                                            f"📥 Новое сообщение\n"
                                            f"────────────────────\n"
                                            f"✉️ От: {m_author}\n"
                                            f"👤 Аккаунт: {acc_name}\n"
                                            f"💬 Чат: #{cid}\n\n"
                                            f"💬 Текст: {m_text}",
                                            reply_markup=msg_kb,
                                        )
                                    )
                                # Legacy-автоответы по ключевым словам отключены:
                                # их заменяет плагин AutoResponder (гибче: режимы, кулдауны, команды).
                                # Правила в БД остаются, но больше не дублируют ответы.
                    # Фоновая предзагрузка топ-15 чатов в кэш, чтобы в приложении всё открывалось мгновенно
                    from app.funpay_session import funpay_available  # noqa: PLC0415

                    to_preload = (
                        [ch["chat_id"] for ch in chats[:15] if ch["chat_id"] not in preloaded_chats][:1]
                        if funpay_available()
                        else []
                    )
                    for pcid in to_preload:
                        try:
                            msgs = await asyncio.to_thread(
                                _fetch_chat_history_sync, acc.golden_key, acc.user_agent, pcid
                            )
                            set_cache(f"chat_msgs_{pcid}", msgs)
                            preloaded_chats.add(pcid)
                        except Exception:
                            pass
        except asyncio.CancelledError:
            break
        except Exception as exc:
            is_429, pause_sec = _register_funpay_backoff(exc)
            logger.debug("Chats sync skipped: %s", exc)
            if is_429 or pause_sec > 0:
                await emit_log(
                    "warn",
                    f"Чаты FunPay: {'лимит 429' if is_429 else 'сбой сети'} — защитная пауза на {int(round(pause_sec))} сек.",
                    plugin="FunPay",
                    category="services",
                    dedupe_sec=180.0,
                )
            else:
                await emit_log("error", f"Ошибка синхронизации чатов FunPay: {exc}", plugin="FunPay", category="services", dedupe_sec=120.0)
        await _wait_funpay_wake(_FUNPAY_RUNNER_CHAT_WAKE, _runner_idle_sec(30.0, 8.0))


async def lots_sync_loop() -> None:
    await asyncio.sleep(4)
    while True:
        try:
            if _should_skip_funpay_cycle():
                await _sleep_funpay_loop(60)
                continue
            async with async_session_factory() as db:
                accounts = (
                    await db.execute(
                        select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                    )
                ).scalars().all()
                auto_bump_row = await db.get(Setting, "auto_bump")
                auto_bump_on = auto_bump_row is not None and auto_bump_row.value == "true"
                bump_cats_row = await db.get(Setting, "auto_bump_categories")
                try:
                    import json as _json  # noqa: PLC0415

                    bump_cats = _json.loads(bump_cats_row.value) if bump_cats_row and bump_cats_row.value else []
                    if not isinstance(bump_cats, list):
                        bump_cats = []
                except Exception:
                    bump_cats = []

                for acc in accounts:
                    profile = await asyncio.to_thread(
                        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
                    )
                    acc.active_lots_count = profile["active_lots_count"]
                    acc.last_sync = datetime.now(timezone.utc)
                    await db.commit()

                    lots_payload = {
                        "total_lots_count": profile["total_lots_count"],
                        "active_lots_count": profile["active_lots_count"],
                        "global_hidden": profile["global_hidden"],
                        "lots": profile["lots"],
                    }
                    set_cache("lots", lots_payload)
                    await sio.emit("lots_update", lots_payload)

                    if auto_bump_on:
                        raise_res = await asyncio.to_thread(
                            _raise_lots_detailed_sync,
                            acc.golden_key,
                            acc.user_agent,
                            None,
                            bump_cats or None,
                        )
                        if raise_res.get("raised"):
                            names_str = ", ".join(x["name"] for x in raise_res["raised"])
                            await sio.emit("lots_raised", {
                                "raised": [x["name"] for x in raise_res["raised"]],
                                "account": acc.funpay_username,
                            })
                            await emit_log(
                                "info",
                                f"Автоподнятие лотов: {names_str}",
                                plugin="AutoRaise",
                            )
                            await send_tg_event(
                                "raise",
                                f"📈 Автоподнятие лотов\n"
                                f"────────────────────\n"
                                f"👤 Аккаунт: {acc.funpay_username}\n"
                                f"✅ Подняты: {names_str}",
                            )
                        if raise_res.get("errors"):
                            err_str = "; ".join(f"{x.get('name', '?')}: {x.get('error', '')}" for x in raise_res["errors"][:3])
                            await emit_log("error", f"AutoRaise: ошибки поднятия — {err_str}", plugin="AutoRaise", category="plugins", dedupe_sec=120.0)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            is_429, pause_sec = _register_funpay_backoff(exc)
            logger.debug("Lots sync skipped: %s", exc)
            if is_429 or pause_sec > 0:
                await emit_log(
                    "warn",
                    f"Лоты FunPay: {'лимит 429' if is_429 else 'сбой сети'} — защитная пауза на {int(round(pause_sec))} сек.",
                    plugin="FunPay",
                    category="services",
                    dedupe_sec=180.0,
                )
            else:
                await emit_log("error", f"Ошибка синхронизации лотов FunPay: {exc}", plugin="FunPay", category="services", dedupe_sec=120.0)
        await _sleep_funpay_loop(60)


async def orders_sync_loop() -> None:
    seeded_accounts: set[int] = set()
    await asyncio.sleep(5)
    while True:
        try:
            if _should_skip_funpay_cycle():
                await _sleep_funpay_loop(2)
                continue
            async with async_session_factory() as db:
                accounts = (
                    await db.execute(
                        select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                    )
                ).scalars().all()
                rules = (
                    await db.execute(
                        select(AutoDeliveryRule).where(AutoDeliveryRule.is_active.is_(True))
                    )
                ).scalars().all()

                for acc in accounts:
                    orders = await asyncio.to_thread(
                        _fetch_orders_sync, acc.golden_key, acc.user_agent
                    )
                    set_cache("orders", orders)
                    await sio.emit("orders_update", {"orders": orders})

                    is_initial_seed = acc.id not in seeded_accounts
                    if is_initial_seed:
                        from app.funpay_session import funpay_available  # noqa: PLC0415

                        flag_key = f"finance_full_sync_done_{acc.id}"
                        has_full = (await db.execute(select(Setting).where(Setting.key == flag_key))).scalar_one_or_none()
                        if not has_full and funpay_available():
                            from app.routers.stats import sync_all_funpay_history_bg  # noqa: PLC0415

                            asyncio.create_task(sync_all_funpay_history_bg(acc.id))
                    for o in orders:
                        oid = o["order_id"]
                        order_dt = datetime.now(timezone.utc)
                        if o.get("date_iso"):
                            try:
                                parsed_dt = datetime.fromisoformat(o["date_iso"])
                                order_dt = parsed_dt if parsed_dt.tzinfo else parsed_dt.replace(tzinfo=timezone.utc)
                            except Exception:
                                pass
                        res = await db.execute(
                            select(OrderRecord).where(OrderRecord.order_id == oid)
                        )
                        rec = res.scalar_one_or_none()
                        if rec is None:
                            rec = OrderRecord(
                                order_id=oid,
                                description=o["description"],
                                price=o["price"],
                                buyer=o["buyer"],
                                buyer_chat_id=o["buyer_chat_id"],
                                status=o["status"],
                                delivered=is_initial_seed or ("PAID" not in o["status"].upper()),
                                updated_at=order_dt,
                            )
                            db.add(rec)
                            await db.commit()
                            if not is_initial_seed:
                                await plugin_manager.dispatch_event({
                                    "type": "new_order",
                                    "order": o,
                                    "account": {
                                        "id": acc.id,
                                        "username": acc.funpay_username,
                                        "golden_key": acc.golden_key,
                                        "user_agent": acc.user_agent,
                                    },
                                })
                                await sio.emit("new_order", o)
                                _spawn_bg(_emit_stats_update_bg())
                                acc_name = getattr(acc, "funpay_username", None) or f"#{acc.id}"
                                order_kb = {
                                    "inline_keyboard": [
                                        [
                                            {"text": "✅ OK", "callback_data": f"fp_order_ok:{acc.id}:{oid}"},
                                            {"text": "↩️ Возврат", "callback_data": f"fp_order_refund:{acc.id}:{oid}"},
                                        ]
                                    ]
                                }
                                _spawn_bg(
                                    send_tg_event(
                                        "order",
                                        f"🎢 Новый заказ #{oid}\n"
                                        f"────────────────────\n"
                                        f"👤 Аккаунт: {acc_name}\n"
                                        f"🛒 Покупатель: {o.get('buyer', '—')}\n"
                                        f"📦 Товар: {o.get('description', '')}\n"
                                        f"💰 Сумма: {o.get('price', 0)}",
                                        reply_markup=order_kb,
                                    )
                                )
                                await emit_log(
                                    "info",
                                    f"Новый заказ #{oid}: {o.get('description', '')} ({o.get('price', 0)} ₽)",
                                    plugin="FunPay",
                                    category="services",
                                    account=acc.funpay_username,
                                    dedupe_sec=0.0,
                                )
                        else:
                            old_st = (rec.status or "").upper()
                            new_st = (o["status"] or "").upper()
                            rec_dt = rec.updated_at if rec.updated_at.tzinfo else rec.updated_at.replace(tzinfo=timezone.utc)
                            need_fix_dt = bool(o.get("date_iso")) and abs((rec_dt - order_dt).total_seconds()) > 60
                            if rec.status != o["status"] or need_fix_dt:
                                rec.status = o["status"]
                                rec.updated_at = order_dt
                                await db.commit()
                                if not is_initial_seed:
                                    try:
                                        from app.core.hold_tracker import (  # noqa: PLC0415
                                            record_order_confirmed,
                                            remove_hold_order,
                                        )

                                        if ("REFUND" in new_st and "REFUND" not in old_st) or (
                                            "PAID" in new_st and "CLOSED" in old_st
                                        ):
                                            remove_hold_order(oid)
                                        elif "CLOSED" in new_st and "CLOSED" not in old_st:
                                            record_order_confirmed(oid, float(o.get("price") or 0.0), "RUB")
                                    except Exception:
                                        pass
                                if not is_initial_seed and "REFUND" in new_st and "REFUND" not in old_st:
                                    await sio.emit("order_refunded", o)
                                    await plugin_manager.dispatch_event({
                                        "type": "order_refunded",
                                        "order": o,
                                        "account": {
                                            "id": acc.id,
                                            "username": acc.funpay_username,
                                            "golden_key": acc.golden_key,
                                            "user_agent": acc.user_agent,
                                        },
                                    })

                        if not is_initial_seed and not rec.delivered and "PAID" in o["status"].upper():
                            try:
                                await db.refresh(rec)
                            except Exception:
                                pass
                        if not is_initial_seed and not rec.delivered and "PAID" in (rec.status or o["status"]).upper():
                            desc_lower = o["description"].lower()
                            for rule in rules:
                                if rule.lot_keyword.lower() in desc_lower:
                                    try:
                                        await asyncio.to_thread(
                                            _deliver_order_sync,
                                            acc.golden_key,
                                            acc.user_agent,
                                            oid,
                                            rule.delivery_text,
                                        )
                                        rec.delivered = True
                                        rec.updated_at = datetime.now(timezone.utc)
                                        await db.commit()
                                        await emit_log(
                                            "info",
                                            f"Автовыдача заказа #{oid} ({rule.lot_keyword})",
                                            plugin="AutoDelivery",
                                            category="plugins",
                                            account=acc.funpay_username,
                                        )
                                    except Exception as d_exc:
                                        await emit_log(
                                            "error",
                                            f"AutoDelivery: ошибка выдачи #{oid} ({d_exc})",
                                            plugin="AutoDelivery",
                                            category="plugins",
                                            account=acc.funpay_username,
                                            dedupe_sec=60.0,
                                        )
                                    break
                    if orders:
                        await plugin_manager.dispatch_event({
                            "type": "sync_paid_orders",
                            "orders": orders,
                            "account": {
                                "id": acc.id,
                                "username": acc.funpay_username,
                                "golden_key": acc.golden_key,
                                "user_agent": acc.user_agent,
                            },
                        })
                    seeded_accounts.add(acc.id)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            is_429, pause_sec = _register_funpay_backoff(exc)
            logger.debug("Orders sync skipped: %s", exc)
            if is_429 or pause_sec > 0:
                await emit_log(
                    "warn",
                    f"Заказы FunPay: {'лимит 429' if is_429 else 'сбой сети'} — защитная пауза на {int(round(pause_sec))} сек.",
                    plugin="FunPay",
                    category="services",
                    dedupe_sec=180.0,
                )
            else:
                await emit_log("error", f"Ошибка синхронизации заказов FunPay: {exc}", plugin="FunPay", category="services", dedupe_sec=120.0)
        await _wait_funpay_wake(_FUNPAY_RUNNER_ORDER_WAKE, _runner_idle_sec(30.0, 8.0))


class _RunnerRateLimitError(RuntimeError):
    def __init__(self, status_code: int = 429) -> None:
        self.status_code = status_code
        super().__init__(f"FunPay runner HTTP {status_code}")


def _poll_funpay_runner_sync(
    golden_key: str,
    user_agent: str,
    chat_tag: str,
    order_tag: str,
) -> dict[str, Any]:
    """Лёгкий AJAX-опрос POST /runner/ (без скачивания HTML заказов/чатов)."""
    from bs4 import BeautifulSoup  # noqa: PLC0415
    from app.funpay_session import get_fp_http_session, invalidate_fp_account  # noqa: PLC0415

    sess, csrf, uid, _uname = get_fp_http_session(golden_key, user_agent, force_refresh=False)
    if not csrf or not uid:
        return {"ok": False}

    objects = [
        {"type": "orders_counters", "id": uid, "tag": order_tag or "00000000", "data": False},
        {"type": "chat_bookmarks", "id": uid, "tag": chat_tag or "00000000", "data": False},
    ]
    headers = {
        "accept": "*/*",
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
        "referer": "https://funpay.com/",
    }
    payload = {
        "objects": json.dumps(objects),
        "request": False,
        "csrf_token": csrf,
    }
    resp = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=10)
    if resp.status_code == 429:
        raise _RunnerRateLimitError(429)
    if resp.status_code == 403:
        invalidate_fp_account(golden_key, user_agent)
        return {"ok": False, "reset": True}
    if resp.status_code != 200:
        return {"ok": False}

    data = resp.json() or {}
    out: dict[str, Any] = {
        "ok": True,
        "order_tag": order_tag,
        "chat_tag": chat_tag,
        "seller_count": None,
        "buyer_count": None,
        "previews": None,
    }
    for obj in data.get("objects") or []:
        otype = obj.get("type")
        if otype == "orders_counters":
            if obj.get("tag"):
                out["order_tag"] = str(obj["tag"])
            odata = obj.get("data")
            if isinstance(odata, dict):
                out["seller_count"] = int(odata.get("seller") or 0)
                out["buyer_count"] = int(odata.get("buyer") or 0)
        elif otype == "chat_bookmarks":
            if obj.get("tag"):
                out["chat_tag"] = str(obj["tag"])
            cdata = obj.get("data")
            if isinstance(cdata, dict) and cdata.get("html"):
                previews: dict[str, tuple[str, str]] = {}
                soup = BeautifulSoup(str(cdata["html"]), "html.parser")
                for item in soup.find_all("a", class_="contact-item"):
                    cid_str = str(item.get("data-id") or "").strip()
                    if not cid_str:
                        continue
                    msg_el = item.find("div", class_="contact-item-message")
                    time_el = item.find("div", class_="contact-item-time")
                    previews[cid_str] = (
                        msg_el.get_text(" ", strip=True) if msg_el else "",
                        time_el.get_text(" ", strip=True) if time_el else "",
                    )
                out["previews"] = previews
    return out


async def funpay_runner_wake_loop() -> None:
    """Мгновенно обнаруживает новые заказы и сообщения через /runner/ раз в ~2.5 сек."""
    global _RUNNER_LAST_OK_AT
    runner_state: dict[int, dict[str, Any]] = {}
    await asyncio.sleep(4.5)
    while True:
        try:
            if _should_skip_funpay_cycle():
                await _sleep_funpay_loop(3.0)
                continue
            async with async_session_factory() as db:
                res = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                )
                accounts = res.scalars().all()
            for acc in accounts:
                st = runner_state.get(acc.id) or {}
                try:
                    poll = await asyncio.to_thread(
                        _poll_funpay_runner_sync,
                        acc.golden_key,
                        acc.user_agent,
                        str(st.get("chat_tag") or ""),
                        str(st.get("order_tag") or ""),
                    )
                except _RunnerRateLimitError as r_exc:
                    _register_funpay_backoff(r_exc)
                    break
                except Exception as exc:
                    if "429" in str(exc) or "Too Many Requests" in str(exc):
                        _register_funpay_backoff(exc)
                        break
                    continue

                if poll.get("reset"):
                    runner_state.pop(acc.id, None)
                    continue
                if not poll.get("ok"):
                    continue

                _RUNNER_LAST_OK_AT = time.monotonic()
                new_otag = str(poll.get("order_tag") or "")
                new_ctag = str(poll.get("chat_tag") or "")
                new_scnt = poll.get("seller_count")
                new_bcnt = poll.get("buyer_count")
                new_prev = poll.get("previews")

                if acc.id not in runner_state:
                    runner_state[acc.id] = {
                        "order_tag": new_otag,
                        "chat_tag": new_ctag,
                        "seller_count": new_scnt,
                        "buyer_count": new_bcnt,
                        "previews": new_prev or {},
                    }
                    continue

                prev_prev: dict[str, tuple[str, str]] = st.get("previews") or {}
                order_changed = bool(
                    (new_otag and st.get("order_tag") and new_otag != st["order_tag"])
                    or (new_scnt is not None and st.get("seller_count") is not None and new_scnt != st["seller_count"])
                )
                chat_changed = bool(
                    (new_ctag and st.get("chat_tag") and new_ctag != st["chat_tag"])
                    or (isinstance(new_prev, dict) and new_prev != prev_prev)
                )

                if isinstance(new_prev, dict):
                    for cid_k, val_t in new_prev.items():
                        if val_t != prev_prev.get(cid_k):
                            low_txt = str(val_t[0] or "").lower()
                            if any(kw in low_txt for kw in ("оплатил заказ", "подтвердил", "вернул деньги", "отзыв")):
                                order_changed = True
                                break

                runner_state[acc.id] = {
                    "order_tag": new_otag or st.get("order_tag") or "",
                    "chat_tag": new_ctag or st.get("chat_tag") or "",
                    "seller_count": new_scnt if new_scnt is not None else st.get("seller_count"),
                    "buyer_count": new_bcnt if new_bcnt is not None else st.get("buyer_count"),
                    "previews": new_prev if isinstance(new_prev, dict) else prev_prev,
                }
                if order_changed:
                    _FUNPAY_RUNNER_ORDER_WAKE.set()
                if chat_changed:
                    _FUNPAY_RUNNER_CHAT_WAKE.set()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("Runner wake loop error: %s", exc)
        await asyncio.sleep(2.5)


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    await init_db()
    await plugin_manager.load_plugins()
    await plugin_manager.start_all()
    await emit_log(
        "info",
        f"Worker v{WORKER_VERSION} запущен (плагинов активно: {len(plugin_manager.running_plugins)})",
        plugin="Worker",
        category="services",
        dedupe_sec=0.0,
    )
    fastapi_app.state.is_licensed = True

    # КРИТИЧНО: дефолтный ThreadPoolExecutor имеет всего ~32 потока.
    # Когда funpay.com недоступен (ConnectTimeout), каждый поток висит 10-30 с.
    # Пять фоновых циклов быстро вычерпывают пул, и HTTP-запросы из приложения
    # (asyncio.to_thread) начинают ждать свободный поток -> "Превышено время
    # ожидания ответа от Worker". Увеличиваем пул с запасом.
    try:
        import concurrent.futures  # noqa: PLC0415

        loop = asyncio.get_running_loop()
        loop.set_default_executor(
            concurrent.futures.ThreadPoolExecutor(
                max_workers=64, thread_name_prefix="fp-worker"
            )
        )
        logger.info("ThreadPoolExecutor увеличен до 64 потоков")
    except Exception as exc:
        logger.warning("Не удалось увеличить пул потоков: %s", exc)

    # Прокси FunPay, сохранённый пользователем в приложении (БД), имеет приоритет
    # над FUNPAY_PROXY из .env. Загружаем до старта фоновых циклов.
    try:
        from app.funpay_session import set_runtime_funpay_proxy  # noqa: PLC0415
        from app.models import Setting  # noqa: PLC0415

        async with async_session_factory() as db:
            row = await db.get(Setting, "funpay_proxy")
            saved_proxy = ""
            saved_enabled = None
            if row is not None and row.value:
                try:
                    pdata = json.loads(row.value) or {}
                    saved_proxy = str(pdata.get("url") or "")
                    saved_enabled = pdata.get("enabled")
                except Exception:
                    saved_proxy = ""
        if saved_enabled is False:
            set_runtime_funpay_proxy("", enabled=False)
            logger.info("Прокси FunPay отключён по настройкам приложения")
        elif saved_proxy:
            set_runtime_funpay_proxy(saved_proxy, enabled=True)
            logger.info("Прокси FunPay загружен из настроек приложения")
    except Exception as exc:
        logger.debug("Прокси FunPay из настроек не загружен: %s", exc)

    license_task = asyncio.create_task(license_check_loop(fastapi_app))
    funpay_task = asyncio.create_task(funpay_sync_loop())
    runner_wake_task = asyncio.create_task(funpay_runner_wake_loop())
    chats_task = asyncio.create_task(chats_sync_loop())
    lots_task = asyncio.create_task(lots_sync_loop())
    orders_task = asyncio.create_task(orders_sync_loop())
    tg_notify_task = asyncio.create_task(tg_notify_bot_loop())
    try:
        yield
    finally:
        bg_tasks = (license_task, funpay_task, runner_wake_task, chats_task, lots_task, orders_task, tg_notify_task)
        for task in bg_tasks:
            task.cancel()
        try:
            await asyncio.wait_for(
                asyncio.gather(*bg_tasks, return_exceptions=True),
                timeout=3.0,
            )
        except Exception:
            pass
        await plugin_manager.stop_all()
        await engine.dispose()


app = FastAPI(title="My FunPay Target Worker", lifespan=lifespan)
app.state.plugin_manager = plugin_manager

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(chats_router)
app.include_router(funpay_router)
app.include_router(license_router)
app.include_router(lots_router)
app.include_router(orders_router)
app.include_router(stats_router)
app.include_router(settings_router)
app.include_router(plugins_router)
app.include_router(vps_router)
app.include_router(extras_router)
app.include_router(autorobux_router)
app.include_router(autorefund_router)
app.include_router(autoresponder_router)
app.include_router(autosmm_router)
app.include_router(autostars_router)
app.include_router(autoticket_router)
app.include_router(rentsteam_router)


_UPDATE_JOB: dict[str, str] = {"state": "idle", "error": "", "target": "", "remote_version": ""}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": WORKER_VERSION}


@app.get("/api/system/update-status")
async def system_update_status() -> dict[str, str]:
    return dict(_UPDATE_JOB)


@app.post("/api/system/update")
async def system_update() -> dict[str, str]:
    import shutil
    import subprocess
    import sys
    import tempfile

    if _UPDATE_JOB.get("state") in ("downloading", "applying", "restarting"):
        return {"status": "updating", "message": "Обновление уже выполняется..."}

    worker_root = Path(__file__).resolve().parent.parent
    url = "https://github.com/amamaloy2010-lab/123/archive/refs/heads/main.tar.gz"
    _UPDATE_JOB.update({"state": "downloading", "error": ""})

    async def _run_job() -> None:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tgz_path = Path(tmpdir) / "main.tar.gz"
                curl_bin = shutil.which("curl")
                downloaded = False
                if curl_bin:
                    proc = await asyncio.create_subprocess_exec(
                        curl_bin, "-fsSL4", "--connect-timeout", "15", "--max-time", "120", "--retry", "2", "--retry-delay", "2", "-o", str(tgz_path), url,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    _, stderr_b = await proc.communicate()
                    downloaded = proc.returncode == 0 and tgz_path.is_file() and tgz_path.stat().st_size > 1000
                if not downloaded:
                    async with httpx.AsyncClient(follow_redirects=True, timeout=90.0) as client:
                        r = await client.get(url)
                        r.raise_for_status()
                        tgz_path.write_bytes(r.content)

                _UPDATE_JOB["state"] = "applying"

                # Ключевые файлы, без которых обновление считаем неполным.
                # GitHub может отдавать архив, пока загрузка ещё идёт — тогда часть
                # файлов отсутствует, и воркер получил бы «рваную» версию.
                REQUIRED_FILES = (
                    "app/main.py",
                    "app/routers/autorobux.py",
                    "app/routers/autorefund.py",
                    "app/routers/autoresponder.py",
                    "app/routers/autoticket.py",
                    "app/routers/rentsteam.py",
                    "app/core/plugin_base.py",
                    "plugins/autorobux_api/plugin.py",
                    "plugins/autorobux_api/manifest.json",
                    "plugins/auto_refund/plugin.py",
                    "plugins/auto_refund/manifest.json",
                    "plugins/auto_responder/plugin.py",
                    "plugins/auto_responder/manifest.json",
                    "plugins/auto_smm/plugin.py",
                    "plugins/auto_smm/smm_client.py",
                    "plugins/auto_smm/manifest.json",
                    "app/routers/autosmm.py",
                    "plugins/auto_stars/plugin.py",
                    "plugins/auto_stars/fragment_engine.py",
                    "plugins/auto_stars/manifest.json",
                    "app/routers/autostars.py",
                    "plugins/auto_ticket/plugin.py",
                    "plugins/auto_ticket/manifest.json",
                    "plugins/steam_rental/plugin.py",
                    "plugins/steam_rental/manifest.json",
                    "requirements.txt",
                )

                def _verify_tar() -> str | None:
                    """Проверяет полноту архива ДО применения (ничего не меняем на диске)."""
                    with tarfile.open(tgz_path, "r:gz") as tar:
                        names = set()
                        for m in tar.getmembers():
                            if m.isfile():
                                names.add(m.name)
                        has_worker = any(n.startswith("123-main/worker/") for n in names)
                        if not has_worker:
                            return (
                                "Архив с GitHub не содержит папку worker/. "
                                "Убедитесь, что на GitHub залито содержимое github_ready."
                            )
                        missing = [
                            f for f in REQUIRED_FILES
                            if f"123-main/worker/{f}" not in names
                        ]
                        if missing:
                            return (
                                "Архив с GitHub неполный — не хватает файлов: "
                                + ", ".join(missing[:5])
                                + ("…" if len(missing) > 5 else "")
                                + ". Похоже, загрузка на GitHub ещё не завершилась. "
                                "Подождите 1–2 минуты и нажмите «Обновить» снова."
                            )
                        # Сверяем версию из архива с ожидаемой
                        try:
                            ver_member = tar.extractfile("123-main/worker/app/main.py")
                            if ver_member is not None:
                                src = ver_member.read().decode("utf-8", "ignore")
                                ver_m = re.search(r'WORKER_VERSION\s*=\s*"([^"]+)"', src)
                                if ver_m:
                                    _UPDATE_JOB["remote_version"] = ver_m.group(1)
                        except Exception:
                            pass
                    return None

                verify_err = await asyncio.to_thread(_verify_tar)
                if verify_err:
                    _UPDATE_JOB.update({"state": "error", "error": verify_err})
                    await emit_log("error", verify_err, plugin="Worker", category="services")
                    return

                def _apply_tar() -> str | None:
                    with tarfile.open(tgz_path, "r:gz") as tar:
                        tar.extractall(tmpdir)
                    src_worker = Path(tmpdir) / "123-main" / "worker"
                    if not src_worker.is_dir():
                        return "В архиве GitHub не найдена папка worker/ (проверьте, что на GitHub залито содержимое github_ready, а не сама папка)"

                    # Полная синхронизация: удаляем то, чего больше нет в новой версии.
                    # Иначе удалённые плагины/файлы оставались бы на VPS навсегда.
                    KEEP_ALWAYS = {"data", ".venv", "dist", "__pycache__", ".env", "worker.db"}

                    def _sync_dir(src: Path, dst: Path) -> None:
                        dst.mkdir(parents=True, exist_ok=True)
                        src_names = {p.name for p in src.iterdir()}
                        # 1) удаляем лишнее в dst
                        for existing in list(dst.iterdir()):
                            if existing.name in KEEP_ALWAYS:
                                continue
                            if existing.name not in src_names:
                                if existing.is_dir():
                                    shutil.rmtree(existing, ignore_errors=True)
                                else:
                                    try:
                                        existing.unlink()
                                    except Exception:
                                        pass
                        # 2) копируем/обновляем из src
                        for item in src.iterdir():
                            target = dst / item.name
                            if item.is_dir():
                                if item.name == "__pycache__":
                                    continue
                                _sync_dir(item, target)
                            else:
                                shutil.copy2(item, target)

                    _sync_dir(src_worker, worker_root)
                    src_dist = Path(tmpdir) / "123-main" / "desktop" / "dist"
                    if (src_dist / "index.html").is_file():
                        _sync_dir(src_dist, worker_root / "miniapp")
                    return None

                err = await asyncio.to_thread(_apply_tar)
                if err:
                    _UPDATE_JOB.update({"state": "error", "error": err})
                    await emit_log("error", err, plugin="Worker", category="services")
                    return

                # Доустанавливаем новые зависимости (например, tonutils для AutoStars), если отсутствуют
                try:
                    import tonutils  # noqa: F401,PLC0415
                except ImportError:
                    try:
                        pip_proc = await asyncio.create_subprocess_exec(
                            sys.executable,
                            "-m",
                            "pip",
                            "install",
                            "-q",
                            "tonutils==0.5.8",
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        await asyncio.wait_for(pip_proc.communicate(), timeout=120.0)
                    except Exception:
                        pass

            if sys.platform.startswith("linux"):
                import os  # noqa: PLC0415
                import signal  # noqa: PLC0415
                import time  # noqa: PLC0415

                _UPDATE_JOB.update({"state": "restarting", "error": ""})
                systemd_run = shutil.which("systemd-run")
                if systemd_run:
                    # Отдельный transient unit не попадает в cgroup funpay-worker и не обрывается при stop
                    subprocess.Popen(
                        [
                            systemd_run,
                            "--no-block",
                            "--collect",
                            f"--unit=funpay-worker-upd-{int(time.time())}",
                            "/bin/bash",
                            "-c",
                            "sleep 1 && systemctl restart --no-block funpay-worker",
                        ],
                        start_new_session=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                elif shutil.which("systemctl"):
                    subprocess.Popen(
                        ["bash", "-c", "sleep 1 && systemctl restart --no-block funpay-worker"],
                        start_new_session=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    async def _delayed_sigterm() -> None:
                        await asyncio.sleep(1.0)
                        os.kill(os.getpid(), signal.SIGTERM)

                    asyncio.create_task(_delayed_sigterm())
            else:
                _UPDATE_JOB.update({"state": "updated", "error": ""})
        except Exception as exc:
            msg = f"Ошибка обновления с GitHub: {exc}"
            _UPDATE_JOB.update({"state": "error", "error": msg})
            await emit_log("error", msg, plugin="Worker", category="services")

    asyncio.create_task(_run_job())
    return {"status": "updating", "message": "Скачивание обновления запущено..."}


@app.get("/install.sh", response_class=PlainTextResponse)
async def get_install_script() -> PlainTextResponse:
    script_path = Path(__file__).resolve().parent.parent / "install.sh"
    return PlainTextResponse(script_path.read_text(encoding="utf-8"))


@app.get("/worker.tar.gz")
async def get_worker_archive() -> Response:
    worker_root = Path(__file__).resolve().parent.parent
    obfuscated_archive = worker_root / "dist" / "worker-obfuscated.tar.gz"
    if obfuscated_archive.is_file():
        return Response(
            content=obfuscated_archive.read_bytes(),
            media_type="application/gzip",
        )

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for item in ("app", "plugins", "requirements.txt"):
            target = worker_root / item
            if target.exists():
                tar.add(
                    target,
                    arcname=item,
                    filter=lambda info: None
                    if any(part in info.name for part in ("__pycache__", ".pyc"))
                    else info,
                )
    return Response(content=buf.getvalue(), media_type="application/gzip")


@app.api_route(
    "/api/vps-proxy/{node_id}/{subpath:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def proxy_to_vps_node(node_id: int, subpath: str, request: Request) -> Response:
    """Прозрачно проксирует HTTPS-запросы из Telegram Mini App к привязанному VPS Worker."""
    from app.models import VpsNode  # noqa: PLC0415

    clean_path = subpath.lstrip("/")
    auth_hdr = request.headers.get("authorization", "")
    if clean_path not in ("health", "api/auth") and not auth_hdr.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Требуется авторизация")

    async with async_session_factory() as db:
        node = await db.get(VpsNode, node_id)
    if node is None or not node.ip or node.ip in ("127.0.0.1", "localhost", "0.0.0.0"):
        raise HTTPException(status_code=404, detail="Привязанный VPS-сервер не найден")

    target_url = f"http://{node.ip}:{node.port}/{clean_path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    fwd_headers: dict[str, str] = {}
    for h in ("authorization", "content-type", "accept"):
        val = request.headers.get(h)
        if val:
            fwd_headers[h] = val
    body_bytes = await request.body()

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            r = await client.request(
                method=request.method,
                url=target_url,
                headers=fwd_headers,
                content=body_bytes if body_bytes else None,
            )
        resp_headers = {}
        ct = r.headers.get("content-type")
        if ct:
            resp_headers["content-type"] = ct
        return Response(content=r.content, status_code=r.status_code, headers=resp_headers)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"VPS Worker недоступен: {exc}") from exc


_MINIAPP_DIR = Path(__file__).resolve().parent.parent / "miniapp"
if not (_MINIAPP_DIR / "index.html").is_file():
    _ALT_DIST = Path(__file__).resolve().parent.parent.parent / "desktop" / "dist"
    if (_ALT_DIST / "index.html").is_file():
        _MINIAPP_DIR = _ALT_DIST
if _MINIAPP_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles  # noqa: PLC0415

    @app.middleware("http")
    async def _miniapp_nocache(request, call_next):
        resp = await call_next(request)
        p = request.url.path
        if p == "/miniapp" or p == "/miniapp/" or p.endswith("/miniapp/index.html"):
            resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["Expires"] = "0"
            resp.headers["Surrogate-Control"] = "no-store"
        return resp

    app.mount("/miniapp", StaticFiles(directory=str(_MINIAPP_DIR), html=True), name="miniapp")


socket_app = socketio.ASGIApp(sio, other_asgi_app=app)

if __name__ == "__main__":
    uvicorn.run(
        "app.main:socket_app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )

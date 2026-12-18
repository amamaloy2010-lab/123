import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session_factory, get_db
from app.models import FunPayAccount, OrderRecord, Setting
from app.security import require_worker_auth
from app.sockets import sio

router = APIRouter(
    prefix="/api/stats",
    tags=["stats"],
    dependencies=[Depends(require_worker_auth)],
)

PERIOD_DAYS = {
    "day": 1,
    "week": 7,
    "month": 30,
}


async def compute_stats_summary(db: AsyncSession, period: str = "week") -> dict:
    days = PERIOD_DAYS.get(period, 7)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows = (
        await db.execute(
            select(OrderRecord).where(OrderRecord.updated_at >= cutoff)
        )
    ).scalars().all()

    valid_orders = [r for r in rows if "REFUND" not in r.status.upper()]
    total_orders = len(valid_orders)
    total_revenue = round(sum(float(r.price or 0.0) for r in valid_orders), 2)
    avg_check = round(total_revenue / total_orders, 2) if total_orders else 0.0

    daily_map: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"revenue": 0.0, "orders": 0}
    )
    product_map: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"count": 0, "revenue": 0.0}
    )

    for order in valid_orders:
        day_key = order.updated_at.strftime("%Y-%m-%d")
        daily_map[day_key]["revenue"] = round(
            float(daily_map[day_key]["revenue"]) + float(order.price or 0.0), 2
        )
        daily_map[day_key]["orders"] = int(daily_map[day_key]["orders"]) + 1

        title = (order.description or "Без названия").strip()[:80]
        product_map[title]["count"] = int(product_map[title]["count"]) + 1
        product_map[title]["revenue"] = round(
            float(product_map[title]["revenue"]) + float(order.price or 0.0), 2
        )

    revenue_chart = [
        {"date": day, "revenue": vals["revenue"], "orders": vals["orders"]}
        for day, vals in sorted(daily_map.items())
    ]
    top_products = [
        {"title": title, "count": vals["count"], "revenue": vals["revenue"]}
        for title, vals in sorted(
            product_map.items(),
            key=lambda item: (item[1]["revenue"], item[1]["count"]),
            reverse=True,
        )[:10]
    ]

    return {
        "period": period,
        "total_orders": total_orders,
        "total_revenue": total_revenue,
        "average_check": avg_check,
        "revenue_chart": revenue_chart,
        "top_products": top_products,
    }


FINANCE_PERIODS = {"day": 1, "week": 7, "month": 30, "all": None}
PLATFORM_LABELS = [
    ("funpay", "FunPay"),
    ("starvell", "Starvell"),
    ("playerok", "Playerok"),
]


def _op_status(raw: str) -> str:
    s = (raw or "").upper()
    if "REFUND" in s:
        return "refund"
    if "CANCEL" in s:
        return "cancelled"
    if "CLOSED" in s or "COMPLET" in s or "CONFIRM" in s or "DONE" in s:
        return "completed"
    return "processing"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _metrics(rows: list) -> dict:
    by_cur: dict[str, float] = defaultdict(float)
    completed = 0
    processing = 0
    refunds_count = 0
    cancelled_count = 0
    active = 0
    refunds = 0.0
    pending = 0.0
    for r in rows:
        st = _op_status(r.status)
        price = float(r.price or 0.0)
        if st == "completed":
            completed += 1
            by_cur["RUB"] += price
        elif st == "processing":
            processing += 1
            pending += price
        elif st == "refund":
            refunds_count += 1
            refunds += price
        elif st == "cancelled":
            cancelled_count += 1
        if st in ("completed", "processing"):
            active += 1
    revenue = round(by_cur.get("RUB", 0.0), 2)
    denom = completed + refunds_count
    return {
        "revenue": revenue,
        "revenue_by_currency": {k: round(v, 2) for k, v in by_cur.items()},
        "orders": active,
        "completed_orders": completed,
        "processing_orders": processing,
        "refunds_count": refunds_count,
        "cancelled_count": cancelled_count,
        "refund_rate": round(refunds_count / denom * 100.0, 1) if denom else 0.0,
        "total_all_statuses": len(rows),
        "average_check": round(revenue / completed, 2) if completed else 0.0,
        "pending_amount": round(pending, 2),
        "refunds_amount": round(refunds, 2),
        "gross_turnover": round(revenue + pending, 2),
    }


def build_periods_summary(
    all_rows: list,
    now: datetime,
    periods_ready: dict[str, bool] | None = None,
) -> dict[str, dict]:
    """Сводка продаж и возвратов сразу по всем 4 периодам (день, неделя, месяц, всё время)."""
    msk_tz = timezone(timedelta(hours=3))
    today_start_utc = now.astimezone(msk_tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    cutoffs: dict[str, datetime | None] = {
        "day": today_start_utc,
        "week": now - timedelta(days=7),
        "month": now - timedelta(days=30),
        "all": None,
    }
    out: dict[str, dict] = {}
    for pkey, start_dt in cutoffs.items():
        subset = [r for r in all_rows if start_dt is None or _aware(r.updated_at) >= start_dt]
        m = _metrics(subset)
        out[pkey] = {
            "ready": bool((periods_ready or {}).get(pkey, True)),
            "sales_count": m["completed_orders"],
            "sales_amount": m["revenue"],
            "processing_count": m["processing_orders"],
            "pending_amount": m["pending_amount"],
            "refunds_count": m["refunds_count"],
            "refunds_amount": m["refunds_amount"],
            "refund_rate": m["refund_rate"],
        }
    return out


_SYNC_STATE: dict = {
    "running": False,
    "pages": 0,
    "synced": 0,
    "added": 0,
    "total_in_db": 0,
    "oldest_order_date": None,
    "error": None,
    "last_sync_at": None,
}
_SYNC_TASK: asyncio.Task | None = None
_LAST_AUTO_RESUME_AT: float = 0.0


def _fetch_sells_page_sync(golden_key: str, user_agent: str, start_from: str | None) -> tuple[str | None, list[dict]]:
    from app.routers.funpay import get_fp_account  # noqa: PLC0415
    from app.funpay_session import invalidate_fp_account  # noqa: PLC0415

    try:
        account = get_fp_account(golden_key, user_agent)
        next_id, sells = account.get_sells(start_from=start_from)
    except Exception as exc:
        from app.funpay_session import report_funpay_error  # noqa: PLC0415

        if "Unauthorized" in type(exc).__name__:
            invalidate_fp_account(golden_key, user_agent)
            account = get_fp_account(golden_key, user_agent, force_refresh=True)
            next_id, sells = account.get_sells(start_from=start_from)
        else:
            report_funpay_error(exc, "finance _fetch_sells_page_sync")
            raise
    items: list[dict] = []
    for s in sells or []:
        oid = str(getattr(s, "id", "") or "").strip()
        if not oid:
            continue
        dt = getattr(s, "date", None)
        date_iso = dt.isoformat() if hasattr(dt, "isoformat") else None
        items.append({
            "order_id": oid,
            "description": str(getattr(s, "description", "") or ""),
            "price": float(getattr(s, "price", 0.0) or 0.0),
            "buyer": str(getattr(s, "buyer_username", "") or ""),
            "buyer_chat_id": int(getattr(s, "chat_id", None) or getattr(s, "buyer_id", 0) or 0),
            "status": str(getattr(getattr(s, "status", ""), "name", getattr(s, "status", "PAID"))),
            "date_iso": date_iso,
        })
    return (str(next_id) if next_id else None), items


def _is_retryable_sync_error(exc: Exception) -> bool:
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(
        k in msg
        for k in (
            "429",
            "too many requests",
            "rate limit",
            "funpayunavailable",
            "max retries exceeded",
            "connection",
            "timeout",
            "timed out",
            "remotedisconnected",
        )
    )


async def _upsert_setting(db: AsyncSession, key: str, value: str | None) -> None:
    row = (await db.execute(select(Setting).where(Setting.key == key))).scalar_one_or_none()
    if value is None:
        if row is not None:
            await db.delete(row)
    elif row is not None:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


async def sync_all_funpay_history_bg(account_id: int | None = None, *, force: bool = False) -> None:
    """Постранично выгружает ВСЮ историю продаж с FunPay (устойчиво к 429, с сохранением курсора)."""
    global _LAST_AUTO_RESUME_AT
    if _SYNC_STATE["running"]:
        return
    _SYNC_STATE.update({"running": True, "pages": 0, "synced": 0, "added": 0, "error": None})
    try:
        async with async_session_factory() as db:
            q = select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
            if account_id is not None:
                q = select(FunPayAccount).where(FunPayAccount.id == account_id)
            accounts = (await db.execute(q)).scalars().all()
            if not accounts:
                _SYNC_STATE["error"] = "Нет активного аккаунта FunPay"
                return

            for acc in accounts:
                flag_key = f"finance_full_sync_done_{acc.id}"
                cursor_key = f"finance_sync_cursor_{acc.id}"

                if force:
                    await _upsert_setting(db, flag_key, None)
                    await _upsert_setting(db, cursor_key, None)
                    await db.commit()
                else:
                    done_row = (await db.execute(select(Setting).where(Setting.key == flag_key))).scalar_one_or_none()
                    if done_row:
                        continue

                saved_cursor = (await db.execute(select(Setting).where(Setting.key == cursor_key))).scalar_one_or_none()
                start_from: str | None = (saved_cursor.value or "").strip() or None if saved_cursor else None
                seen_cursors: set[str] = set()
                reached_end = False

                for _ in range(2000):
                    next_id: str | None = None
                    items: list[dict] = []
                    page_ok = False
                    last_exc: Exception | None = None
                    from app.funpay_session import (  # noqa: PLC0415
                        funpay_available,
                        funpay_cooldown_left,
                        report_funpay_error,
                    )

                    if not funpay_available():
                        cd = max(5, min(300, funpay_cooldown_left()))
                        _SYNC_STATE["error"] = f"Общая пауза FunPay ({cd} сек.) перед продолжением истории..."
                        await asyncio.sleep(cd)

                    for retry_idx, wait_s in enumerate((15.0, 30.0, 45.0, 60.0, 90.0, 0.0)):
                        try:
                            next_id, items = await asyncio.to_thread(
                                _fetch_sells_page_sync, acc.golden_key, acc.user_agent or "", start_from
                            )
                            _SYNC_STATE["error"] = None
                            page_ok = True
                            break
                        except Exception as exc:
                            last_exc = exc
                            report_funpay_error(exc, "finance history sync")
                            if not _is_retryable_sync_error(exc) or retry_idx >= 5 or wait_s <= 0:
                                raise
                            actual_wait = max(wait_s, float(funpay_cooldown_left()))
                            _SYNC_STATE["error"] = f"Лимит/сбой FunPay при загрузке истории — пауза {int(round(actual_wait))} сек..."
                            await asyncio.sleep(actual_wait)

                    if not page_ok and last_exc is not None:
                        raise last_exc

                    if not items:
                        reached_end = True
                        break

                    _SYNC_STATE["pages"] += 1
                    _SYNC_STATE["synced"] += len(items)

                    oids = [it["order_id"] for it in items]
                    existing_rows = (
                        await db.execute(select(OrderRecord).where(OrderRecord.order_id.in_(oids)))
                    ).scalars().all()
                    existing_map = {r.order_id: r for r in existing_rows}
                    now_dt = datetime.now(timezone.utc)

                    for it in items:
                        order_dt = now_dt
                        has_real_dt = False
                        if it.get("date_iso"):
                            try:
                                parsed = datetime.fromisoformat(it["date_iso"])
                                order_dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
                                has_real_dt = True
                            except Exception:
                                pass
                        rec = existing_map.get(it["order_id"])
                        if rec is None:
                            db.add(
                                OrderRecord(
                                    order_id=it["order_id"],
                                    description=it["description"],
                                    price=it["price"],
                                    buyer=it["buyer"],
                                    buyer_chat_id=it["buyer_chat_id"],
                                    status=it["status"],
                                    delivered=True,
                                    updated_at=order_dt,
                                )
                            )
                            _SYNC_STATE["added"] += 1
                        else:
                            rec_dt = rec.updated_at if rec.updated_at.tzinfo else rec.updated_at.replace(tzinfo=timezone.utc)
                            if rec.status != it["status"]:
                                rec.status = it["status"]
                            if float(rec.price or 0.0) != float(it["price"] or 0.0):
                                rec.price = it["price"]
                            if it.get("description") and not rec.description:
                                rec.description = it["description"]
                            if has_real_dt and abs((rec_dt - order_dt).total_seconds()) > 60:
                                rec.updated_at = order_dt

                    if not next_id or next_id == start_from or next_id in seen_cursors:
                        await _upsert_setting(db, cursor_key, None)
                        await db.commit()
                        reached_end = True
                        break

                    seen_cursors.add(next_id)
                    start_from = next_id
                    await _upsert_setting(db, cursor_key, next_id)
                    await db.commit()
                    agg = (await db.execute(select(func.count(OrderRecord.id), func.min(OrderRecord.updated_at)))).one()
                    _SYNC_STATE["total_in_db"] = int(agg[0] or 0)
                    if agg[1] is not None:
                        _SYNC_STATE["oldest_order_date"] = _aware(agg[1]).isoformat()
                    await asyncio.sleep(2.0)

                if reached_end:
                    await _upsert_setting(db, flag_key, datetime.now(timezone.utc).isoformat())
                    await _upsert_setting(db, cursor_key, None)
                    await db.commit()
                    agg = (await db.execute(select(func.count(OrderRecord.id), func.min(OrderRecord.updated_at)))).one()
                    _SYNC_STATE["total_in_db"] = int(agg[0] or 0)
                    if agg[1] is not None:
                        _SYNC_STATE["oldest_order_date"] = _aware(agg[1]).isoformat()
        _SYNC_STATE["error"] = None
        _SYNC_STATE["last_sync_at"] = datetime.now(timezone.utc).isoformat()
    except Exception as exc:
        _LAST_AUTO_RESUME_AT = time.monotonic()
        _SYNC_STATE["error"] = str(exc)
    finally:
        _SYNC_STATE["running"] = False


@router.post("/sync-all")
async def trigger_full_finance_sync(force: bool = Query(default=False)) -> dict:
    """Запускает полную выгрузку всей истории заказов FunPay в фоне."""
    global _SYNC_TASK
    if not _SYNC_STATE["running"]:
        _SYNC_TASK = asyncio.create_task(sync_all_funpay_history_bg(force=force))
    return dict(_SYNC_STATE)


@router.get("/sync-status")
async def get_full_finance_sync_status(db: AsyncSession = Depends(get_db)) -> dict:
    agg = (await db.execute(select(func.count(OrderRecord.id), func.min(OrderRecord.updated_at)))).one()
    active_accs = (
        await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
    ).scalars().all()
    done_keys = {
        s.key
        for s in (
            await db.execute(select(Setting).where(Setting.key.like("finance_full_sync_done_%")))
        ).scalars().all()
    }
    missing = [a for a in active_accs if f"finance_full_sync_done_{a.id}" not in done_keys]
    full_sync_done = (bool(active_accs) and len(missing) == 0) or (not active_accs and bool(done_keys))
    return {
        **_SYNC_STATE,
        "total_in_db": int(agg[0] or 0),
        "oldest_order_date": _aware(agg[1]).isoformat() if agg[1] is not None else _SYNC_STATE.get("oldest_order_date"),
        "full_sync_done": full_sync_done,
    }


def _delta(cur: float, prev: float) -> float | None:
    if not prev:
        return None
    return round((cur - prev) / prev * 100.0, 1)


@router.get("/finance")
async def get_finance_overview(
    period: str = Query(default="week", pattern="^(day|week|month|all)$"),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Финансовая сводка по реальным заказам из БД воркера (без выдуманных данных)."""
    from app.config import settings  # noqa: PLC0415
    from app.models import FunPayAccount  # noqa: PLC0415

    global _SYNC_TASK
    now = datetime.now(timezone.utc)
    active_accs = (
        await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
    ).scalars().all()
    done_keys = {
        s.key
        for s in (
            await db.execute(select(Setting).where(Setting.key.like("finance_full_sync_done_%")))
        ).scalars().all()
    }
    missing = [a for a in active_accs if f"finance_full_sync_done_{a.id}" not in done_keys]
    full_sync_done = bool(active_accs) and (len(missing) == 0)
    if missing and not _SYNC_STATE["running"]:
        from app.funpay_session import funpay_available  # noqa: PLC0415

        can_resume = (not _SYNC_STATE.get("error")) or ((time.monotonic() - _LAST_AUTO_RESUME_AT) >= 90.0)
        if funpay_available() and can_resume:
            _SYNC_TASK = asyncio.create_task(sync_all_funpay_history_bg())
    all_rows = (await db.execute(select(OrderRecord))).scalars().all()

    range_start: datetime | None
    range_end = now
    if start:
        range_start = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
        range_end = (
            datetime.fromisoformat(end).replace(tzinfo=timezone.utc) + timedelta(days=1)
            if end
            else now
        )
        period = "custom"
    else:
        if period == "day":
            msk_tz = timezone(timedelta(hours=3))
            today_msk = now.astimezone(msk_tz).replace(hour=0, minute=0, second=0, microsecond=0)
            range_start = today_msk.astimezone(timezone.utc)
        else:
            days = FINANCE_PERIODS.get(period)
            range_start = None if days is None else now - timedelta(days=days)

    def in_range(r, a: datetime | None, b: datetime) -> bool:
        ts = _aware(r.updated_at)
        return (a is None or ts >= a) and ts < b

    cur_rows = [r for r in all_rows if in_range(r, range_start, range_end)]
    cur = _metrics(cur_rows)
    prev = None
    if range_start is not None:
        span = timedelta(days=1) if period == "day" else (range_end - range_start)
        prev_rows = [r for r in all_rows if in_range(r, range_start - span, range_start)]
        prev = _metrics(prev_rows)

    # График: выручка по дням (или по месяцам, если диапазон > 120 дней — например, "Всё время")
    if range_start is None:
        first = min((_aware(r.updated_at) for r in cur_rows), default=now)
        chart_start = first
    else:
        chart_start = range_start
    span_days = max(1, (range_end.date() - chart_start.date()).days + 1)
    use_monthly = span_days > 120
    day_map: dict[str, dict] = {}
    if use_monthly:
        y, m = chart_start.year, chart_start.month
        end_dt = range_end - timedelta(seconds=1)
        while (y, m) <= (end_dt.year, end_dt.month):
            mk = f"{y:04d}-{m:02d}"
            day_map[mk] = {"date": mk, "revenue": 0.0, "orders": 0, "created_orders": 0}
            m += 1
            if m > 12:
                m = 1
                y += 1
        for r in cur_rows:
            dt_r = _aware(r.updated_at)
            mk = f"{dt_r.year:04d}-{dt_r.month:02d}"
            if mk not in day_map:
                continue
            day_map[mk]["created_orders"] += 1
            if _op_status(r.status) != "completed":
                continue
            day_map[mk]["revenue"] = round(day_map[mk]["revenue"] + float(r.price or 0.0), 2)
            day_map[mk]["orders"] += 1
    else:
        d = chart_start.date()
        while d <= (range_end - timedelta(seconds=1)).date():
            day_map[d.isoformat()] = {"date": d.isoformat(), "revenue": 0.0, "orders": 0, "created_orders": 0}
            d += timedelta(days=1)
        for r in cur_rows:
            k = _aware(r.updated_at).date().isoformat()
            if k not in day_map:
                continue
            day_map[k]["created_orders"] += 1
            if _op_status(r.status) != "completed":
                continue
            day_map[k]["revenue"] = round(day_map[k]["revenue"] + float(r.price or 0.0), 2)
            day_map[k]["orders"] += 1

    accounts = (
        await db.execute(select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key))
    ).scalars().all()
    fp_balance = round(sum(float(a.balance or 0.0) for a in accounts), 2)

    platforms = []
    for pid, label in PLATFORM_LABELS:
        if pid == "funpay":
            platforms.append({
                "id": pid,
                "label": label,
                "connected": bool(accounts),
                "accounts": len(accounts),
                "active_accounts": sum(1 for a in accounts if a.is_active),
                "balance": fp_balance,
                "revenue": cur["revenue"],
                "currency": "RUB",
                "last_sync": max((_aware(a.last_sync).isoformat() for a in accounts if a.last_sync), default=None),
            })
        else:
            platforms.append({
                "id": pid, "label": label, "connected": False, "accounts": 0, "active_accounts": 0,
                "balance": 0.0, "revenue": 0.0, "currency": "RUB", "last_sync": None,
            })

    ops = sorted(cur_rows, key=lambda r: _aware(r.updated_at), reverse=True)[:500]
    operations = [
        {
            "id": r.order_id,
            "title": (r.description or "").strip()[:120],
            "buyer": r.buyer,
            "platform": "funpay",
            "platform_label": "FunPay",
            "amount": round(float(r.price or 0.0), 2),
            "currency": "RUB",
            "status": _op_status(r.status),
            "raw_status": r.status,
            "date": _aware(r.updated_at).isoformat(),
        }
        for r in ops
    ]

    prod_map: dict[str, dict[str, float | int]] = defaultdict(lambda: {"count": 0, "revenue": 0.0})
    buyer_map: dict[str, dict[str, float | int]] = defaultdict(lambda: {"count": 0, "revenue": 0.0})
    for r in cur_rows:
        if _op_status(r.status) != "completed":
            continue
        t = (r.description or "Без названия").strip()[:80]
        prod_map[t]["count"] = int(prod_map[t]["count"]) + 1
        prod_map[t]["revenue"] = round(float(prod_map[t]["revenue"]) + float(r.price or 0.0), 2)
        b = (r.buyer or "").strip()
        if b:
            buyer_map[b]["count"] = int(buyer_map[b]["count"]) + 1
            buyer_map[b]["revenue"] = round(float(buyer_map[b]["revenue"]) + float(r.price or 0.0), 2)

    top_products = [
        {"title": t, "count": v["count"], "revenue": v["revenue"]}
        for t, v in sorted(prod_map.items(), key=lambda x: (x[1]["revenue"], x[1]["count"]), reverse=True)[:8]
    ]
    top_buyers = [
        {"buyer": b, "count": v["count"], "revenue": v["revenue"]}
        for b, v in sorted(buyer_map.items(), key=lambda x: (x[1]["revenue"], x[1]["count"]), reverse=True)[:6]
    ]

    oldest_dt = min((_aware(r.updated_at) for r in all_rows), default=None)
    effective_full_done = full_sync_done if active_accs else bool(done_keys)

    if not active_accs or full_sync_done:
        period_is_complete = True
        incomplete_reason = ""
    elif range_start is None:
        period_is_complete = False
        incomplete_reason = "Выгружается полная история заказов с FunPay"
    elif oldest_dt is not None and oldest_dt <= range_start:
        period_is_complete = True
        incomplete_reason = ""
    else:
        period_is_complete = False
        incomplete_reason = "История заказов за выбранный период ещё загружается с FunPay"

    msk_tz = timezone(timedelta(hours=3))
    today_start_utc = now.astimezone(msk_tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    periods_ready = {
        "day": (not active_accs) or full_sync_done or (oldest_dt is not None and oldest_dt <= today_start_utc),
        "week": (not active_accs) or full_sync_done or (oldest_dt is not None and oldest_dt <= (now - timedelta(days=7))),
        "month": (not active_accs) or full_sync_done or (oldest_dt is not None and oldest_dt <= (now - timedelta(days=30))),
        "all": (not active_accs) or full_sync_done,
    }

    sync_status = {
        **_SYNC_STATE,
        "total_in_db": len(all_rows),
        "oldest_order_date": oldest_dt.isoformat() if oldest_dt else None,
        "full_sync_done": effective_full_done,
    }

    from app.cache import get_cache  # noqa: PLC0415
    from app.core.hold_tracker import get_hold_schedule, get_withdraw_balance  # noqa: PLC0415

    wb = get_cache("withdraw_balance") or get_withdraw_balance()
    avail_rub = wb.get("available_rub") if isinstance(wb, dict) else None
    frozen_rub = wb.get("frozen_rub") if isinstance(wb, dict) else None
    if frozen_rub is None and avail_rub is not None:
        frozen_rub = max(0.0, round(fp_balance - float(avail_rub), 2))
    elif fp_balance > 0 and avail_rub is not None and fp_balance > float(avail_rub):
        frozen_rub = max(0.0, round(fp_balance - float(avail_rub), 2))

    return {
        "period": period,
        "is_complete": period_is_complete,
        "incomplete_reason": incomplete_reason,
        "periods_ready": periods_ready,
        "periods_summary": build_periods_summary(all_rows, now, periods_ready),
        "chart_granularity": "month" if use_monthly else "day",
        "range": {"start": range_start.isoformat() if range_start else None, "end": range_end.isoformat()},
        "balance": {
            "total": fp_balance,
            "available": avail_rub,
            "frozen": frozen_rub,
            "by_currency": wb,
            "currency": "RUB",
        },
        "withdraw_schedule": get_hold_schedule(),
        "current": cur,
        "previous": prev,
        "deltas": {
            "revenue": _delta(cur["revenue"], prev["revenue"]) if prev else None,
            "orders": _delta(cur["orders"], prev["orders"]) if prev else None,
            "average_check": _delta(cur["average_check"], prev["average_check"]) if prev else None,
        },
        "chart": list(day_map.values()),
        "platforms": platforms,
        "top_products": top_products,
        "top_buyers": top_buyers,
        "total_operations_count": len(cur_rows),
        "sync_status": sync_status,
        "operations": operations,
        "generated_at": now.isoformat(),
    }


@router.get("/summary")
async def get_stats_summary(
    period: str = Query(default="week", pattern="^(day|week|month)$"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    summary = await compute_stats_summary(db, period=period)
    await sio.emit("stats_update", summary)
    return summary

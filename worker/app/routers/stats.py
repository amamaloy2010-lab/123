from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import OrderRecord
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

    prod_map: dict[str, dict[str, float | int]] = defaultdict(lambda: {"count": 0, "revenue": 0.0})
    for r in cur_rows:
        if _op_status(r.status) != "completed":
            continue
        t = (r.description or "Без названия").strip()[:80]
        prod_map[t]["count"] = int(prod_map[t]["count"]) + 1
        prod_map[t]["revenue"] = round(float(prod_map[t]["revenue"]) + float(r.price or 0.0), 2)
    top_products = [
        {"title": t, "count": v["count"], "revenue": v["revenue"]}
        for t, v in sorted(prod_map.items(), key=lambda x: (x[1]["revenue"], x[1]["count"]), reverse=True)[:6]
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
            pending += price
        elif st == "refund":
            refunds += price
        if st in ("completed", "processing"):
            active += 1
    revenue = round(by_cur.get("RUB", 0.0), 2)
    return {
        "revenue": revenue,
        "revenue_by_currency": {k: round(v, 2) for k, v in by_cur.items()},
        "orders": active,
        "completed_orders": completed,
        "average_check": round(revenue / completed, 2) if completed else 0.0,
        "pending_amount": round(pending, 2),
        "refunds_amount": round(refunds, 2),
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

    now = datetime.now(timezone.utc)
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
        days = FINANCE_PERIODS.get(period)
        range_start = None if days is None else now - timedelta(days=days)

    def in_range(r, a: datetime | None, b: datetime) -> bool:
        ts = _aware(r.updated_at)
        return (a is None or ts >= a) and ts < b

    cur_rows = [r for r in all_rows if in_range(r, range_start, range_end)]
    cur = _metrics(cur_rows)
    prev = None
    if range_start is not None:
        span = range_end - range_start
        prev_rows = [r for r in all_rows if in_range(r, range_start - span, range_start)]
        prev = _metrics(prev_rows)

    # График: выручка по дням (только завершённые)
    if range_start is None:
        first = min((_aware(r.updated_at) for r in cur_rows), default=now)
        chart_start = max(first, now - timedelta(days=365))
    else:
        chart_start = range_start
    day_map: dict[str, dict] = {}
    d = chart_start.date()
    while d <= (range_end - timedelta(seconds=1)).date():
        day_map[d.isoformat()] = {"date": d.isoformat(), "revenue": 0.0, "orders": 0}
        d += timedelta(days=1)
    for r in cur_rows:
        if _op_status(r.status) != "completed":
            continue
        k = _aware(r.updated_at).date().isoformat()
        if k in day_map:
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
    for r in cur_rows:
        if _op_status(r.status) != "completed":
            continue
        t = (r.description or "Без названия").strip()[:80]
        prod_map[t]["count"] = int(prod_map[t]["count"]) + 1
        prod_map[t]["revenue"] = round(float(prod_map[t]["revenue"]) + float(r.price or 0.0), 2)
    top_products = [
        {"title": t, "count": v["count"], "revenue": v["revenue"]}
        for t, v in sorted(prod_map.items(), key=lambda x: (x[1]["revenue"], x[1]["count"]), reverse=True)[:6]
    ]

    return {
        "period": period,
        "range": {"start": range_start.isoformat() if range_start else None, "end": range_end.isoformat()},
        "balance": {"total": fp_balance, "currency": "RUB"},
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

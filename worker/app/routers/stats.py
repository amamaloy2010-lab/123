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

    return {
        "period": period,
        "total_orders": total_orders,
        "total_revenue": total_revenue,
        "average_check": avg_check,
        "revenue_chart": revenue_chart,
        "top_products": top_products,
    }


@router.get("/summary")
async def get_stats_summary(
    period: str = Query(default="week", pattern="^(day|week|month)$"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    summary = await compute_stats_summary(db, period=period)
    await sio.emit("stats_update", summary)
    return summary

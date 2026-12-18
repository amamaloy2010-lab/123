"""48-hour FunPay hold tracker & withdraw balance snapshot store (inspired by Advanced Profile Stat)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.config import settings

HOLD_SECONDS = 172800.0  # 48h hold on FunPay after confirmation
HOUR_THRESHOLD = 169200.0  # >47h elapsed -> <1h left until unlock
DAY_THRESHOLD = 86400.0  # >24h elapsed -> <1d left until unlock

_LOCK = threading.Lock()


def _default_store_path() -> Path:
    return Path(settings.plugins_dir).parent / "data" / "hold_orders.json"


def _norm_currency(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if s in ("$", "USD"):
        return "USD"
    if s in ("€", "EUR"):
        return "EUR"
    return "RUB"


def _load_store(store_path: Path | None = None) -> dict[str, Any]:
    path = store_path or _default_store_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                if not isinstance(data.get("orders"), dict):
                    data["orders"] = {}
                return data
        except Exception:
            pass
    return {"orders": {}, "withdraw_balance": None}


def _save_store(data: dict[str, Any], store_path: Path | None = None) -> None:
    path = store_path or _default_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def _prune_expired_orders(orders: dict[str, Any], now_ts: float) -> bool:
    changed = False
    for oid in list(orders.keys()):
        rec = orders.get(oid)
        if not isinstance(rec, dict):
            orders.pop(oid, None)
            changed = True
            continue
        try:
            ts = float(rec.get("time") or 0.0)
        except (TypeError, ValueError):
            ts = 0.0
        if ts <= 0.0 or (now_ts - ts) > HOLD_SECONDS:
            orders.pop(oid, None)
            changed = True
    return changed


def record_order_confirmed(
    order_id: str,
    price: float,
    currency: str = "RUB",
    *,
    confirmed_at: float | None = None,
    store_path: Path | None = None,
) -> bool:
    """Records a buyer-confirmed order into the 48h withdraw hold schedule."""
    oid = str(order_id or "").lstrip("#").strip()
    if not oid:
        return False
    now_ts = float(confirmed_at if confirmed_at is not None else time.time())
    amt = max(0.0, round(float(price or 0.0), 2))
    cur = _norm_currency(currency)

    with _LOCK:
        data = _load_store(store_path)
        orders: dict[str, Any] = data["orders"]
        _prune_expired_orders(orders, time.time())
        existing = orders.get(oid)
        if isinstance(existing, dict):
            # Keep original confirmation timestamp; only fill missing price.
            if float(existing.get("price") or 0.0) <= 0.0 and amt > 0.0:
                existing["price"] = amt
                existing["currency"] = cur
                _save_store(data, store_path)
            return False
        orders[oid] = {"time": now_ts, "price": amt, "currency": cur}
        _save_store(data, store_path)
        return True


def remove_hold_order(order_id: str, *, store_path: Path | None = None) -> bool:
    """Removes a refunded or reopened order from the hold schedule."""
    oid = str(order_id or "").lstrip("#").strip()
    if not oid:
        return False
    with _LOCK:
        data = _load_store(store_path)
        orders: dict[str, Any] = data["orders"]
        existed = orders.pop(oid, None) is not None
        changed = _prune_expired_orders(orders, time.time()) or existed
        if changed:
            _save_store(data, store_path)
        return existed


def get_hold_schedule(
    *,
    now: float | None = None,
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Returns upcoming 48h unlock buckets: in_1h, in_1d, in_2d."""
    now_ts = float(now if now is not None else time.time())
    buckets: dict[str, dict[str, Any]] = {
        "in_1h": {"RUB": 0.0, "USD": 0.0, "EUR": 0.0, "count": 0},
        "in_1d": {"RUB": 0.0, "USD": 0.0, "EUR": 0.0, "count": 0},
        "in_2d": {"RUB": 0.0, "USD": 0.0, "EUR": 0.0, "count": 0},
    }
    with _LOCK:
        data = _load_store(store_path)
        orders: dict[str, Any] = data["orders"]
        if _prune_expired_orders(orders, now_ts):
            _save_store(data, store_path)
        items = list(orders.values())

    tracked_rub = 0.0
    for rec in items:
        elapsed = now_ts - float(rec.get("time") or now_ts)
        if elapsed < 0:
            elapsed = 0.0
        if elapsed > HOLD_SECONDS:
            continue
        cur = _norm_currency(rec.get("currency"))
        price = float(rec.get("price") or 0.0)
        if elapsed > HOUR_THRESHOLD:
            bkey = "in_1h"
        elif elapsed > DAY_THRESHOLD:
            bkey = "in_1d"
        else:
            bkey = "in_2d"
        buckets[bkey][cur] = round(float(buckets[bkey][cur]) + price, 2)
        buckets[bkey]["count"] += 1
        if cur == "RUB":
            tracked_rub += price

    return {
        "in_1h": buckets["in_1h"],
        "in_1d": buckets["in_1d"],
        "in_2d": buckets["in_2d"],
        "tracked_count": sum(b["count"] for b in buckets.values()),
        "tracked_total_rub": round(tracked_rub, 2),
    }


def save_withdraw_balance(
    snapshot: dict[str, Any],
    *,
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Persists latest total/available/frozen balance snapshot across currencies."""
    clean = {
        "total_rub": round(float(snapshot.get("total_rub") or 0.0), 2),
        "available_rub": (
            round(float(snapshot["available_rub"]), 2)
            if snapshot.get("available_rub") is not None
            else None
        ),
        "frozen_rub": (
            round(float(snapshot["frozen_rub"]), 2)
            if snapshot.get("frozen_rub") is not None
            else None
        ),
        "total_usd": round(float(snapshot.get("total_usd") or 0.0), 2),
        "available_usd": (
            round(float(snapshot["available_usd"]), 2)
            if snapshot.get("available_usd") is not None
            else None
        ),
        "total_eur": round(float(snapshot.get("total_eur") or 0.0), 2),
        "available_eur": (
            round(float(snapshot["available_eur"]), 2)
            if snapshot.get("available_eur") is not None
            else None
        ),
        "updated_at": float(snapshot.get("updated_at") or time.time()),
    }
    with _LOCK:
        data = _load_store(store_path)
        data["withdraw_balance"] = clean
        _save_store(data, store_path)
    return clean


def get_withdraw_balance(*, store_path: Path | None = None) -> dict[str, Any] | None:
    with _LOCK:
        data = _load_store(store_path)
        wb = data.get("withdraw_balance")
        return dict(wb) if isinstance(wb, dict) else None

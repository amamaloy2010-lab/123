"""AutoRefund plugin — авто-возврат за отзывы (1★–5★) и покупателям из ЧС."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.plugin_base import BasePlugin

DATA_DIR = Path(__file__).resolve().parent / "data"
CONFIG_PATH = DATA_DIR / "autorefund_config.json"
BLACKLIST_PATH = DATA_DIR / "autorefund_blacklist.json"
STATE_PATH = DATA_DIR / "autorefund_state.json"
LOGS_PATH = DATA_DIR / "autorefund_logs.json"


def _default_star_cfg(stars: int) -> dict[str, Any]:
    return {
        "stars": int(stars),
        "refund": False,
        "send_msg": False,
        "text": "Вы добавлены в черный список нашего магазина!",
        "add_bl": False,
        "price_min": 1.0,
        "price_max": 10.0,
    }


DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "user_stopped": False,
    # Чёрный список (оригинальные поля из autoback.py)
    "refund_bl": False,
    "refund_bl_price_min": 1.0,
    "refund_bl_price_max": 10.0,
    "send_msg": False,
    "text": "Вы в чёрном списке нашего магазина!",
    # Настройки по каждой оценке 1..5★
    "stars_configs": {str(i): _default_star_cfg(i) for i in range(1, 6)},
    # Выбранные улучшения
    "skip_autodelivery": True,
    "skip_self_purchases": True,
    "excluded_keywords": [],
}

_INSTANCE: AutoRefundPlugin | None = None


def get_autorefund_plugin() -> AutoRefundPlugin | None:
    return _INSTANCE


def _safe_str_list(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = str(raw or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return max(0.0, float(str(val).replace(",", ".").strip()))
    except (TypeError, ValueError):
        return default


class AutoRefundPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.blacklist: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.processed_orders: dict[str, float] = {}
        self.stats: dict[str, Any] = {
            "refunded_count": 0,
            "refunded_amount": 0.0,
            "bl_refunds": 0,
            "review_refunds": 0,
            "skipped_count": 0,
            "bl_added": 0,
        }
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._load_all()

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
        return default

    def _save_json(self, path: Path, data: Any) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            print(f"[AutoRefund] Не удалось сохранить {path.name}: {exc}")

    def _normalize_stars(self, raw_stars: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        src = raw_stars if isinstance(raw_stars, dict) else {}
        for i in range(1, 6):
            k = str(i)
            base = _default_star_cfg(i)
            item = src.get(k) if isinstance(src.get(k), dict) else {}
            pr = item.get("price_range_refund")
            pmin = item.get("price_min", pr[0] if isinstance(pr, list) and len(pr) >= 1 else base["price_min"])
            pmax = item.get("price_max", pr[-1] if isinstance(pr, list) and len(pr) >= 2 else base["price_max"])
            base["refund"] = bool(item.get("refund", base["refund"]))
            base["send_msg"] = bool(item.get("send_msg", base["send_msg"]))
            txt = item.get("text")
            base["text"] = str(txt if txt is not None else base["text"])
            base["add_bl"] = bool(item.get("add_bl", base["add_bl"]))
            base["price_min"] = _safe_float(pmin, base["price_min"])
            base["price_max"] = max(base["price_min"], _safe_float(pmax, base["price_max"]))
            out[k] = base
        return out

    def _load_all(self) -> None:
        raw_cfg = self._read_json(CONFIG_PATH, {})
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        if isinstance(raw_cfg, dict):
            for k in (
                "enabled",
                "user_stopped",
                "refund_bl",
                "send_msg",
                "skip_autodelivery",
                "skip_self_purchases",
            ):
                if k in raw_cfg:
                    cfg[k] = bool(raw_cfg[k])
            if "text" in raw_cfg and raw_cfg["text"] is not None:
                cfg["text"] = str(raw_cfg["text"])
            bl_pr = raw_cfg.get("refund_bl_price_range")
            cfg["refund_bl_price_min"] = _safe_float(
                raw_cfg.get(
                    "refund_bl_price_min",
                    bl_pr[0] if isinstance(bl_pr, list) and len(bl_pr) >= 1 else DEFAULT_CONFIG["refund_bl_price_min"],
                ),
                DEFAULT_CONFIG["refund_bl_price_min"],
            )
            cfg["refund_bl_price_max"] = max(
                cfg["refund_bl_price_min"],
                _safe_float(
                    raw_cfg.get(
                        "refund_bl_price_max",
                        bl_pr[-1] if isinstance(bl_pr, list) and len(bl_pr) >= 2 else DEFAULT_CONFIG["refund_bl_price_max"],
                    ),
                    DEFAULT_CONFIG["refund_bl_price_max"],
                ),
            )
            cfg["stars_configs"] = self._normalize_stars(raw_cfg.get("stars_configs"))
            cfg["excluded_keywords"] = _safe_str_list(raw_cfg.get("excluded_keywords"))
        self.config = cfg

        bl = self._read_json(BLACKLIST_PATH, [])
        self.blacklist = [x for x in bl if isinstance(x, dict) and str(x.get("username") or "").strip()] if isinstance(bl, list) else []

        st = self._read_json(STATE_PATH, {})
        if isinstance(st, dict):
            if isinstance(st.get("history"), list):
                self.history = st["history"][:200]
            if isinstance(st.get("processed_orders"), dict):
                self.processed_orders = {str(k): float(v) for k, v in st["processed_orders"].items()}
            if isinstance(st.get("stats"), dict):
                for sk in self.stats:
                    if sk in st["stats"]:
                        self.stats[sk] = float(st["stats"][sk]) if sk == "refunded_amount" else int(st["stats"][sk])

        logs = self._read_json(LOGS_PATH, [])
        self.logs = logs[:200] if isinstance(logs, list) else []

    def _persist_all(self) -> None:
        cutoff = time.time() - 30 * 86400
        self.processed_orders = {k: v for k, v in self.processed_orders.items() if float(v) >= cutoff}
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(BLACKLIST_PATH, self.blacklist)
        self._save_json(
            STATE_PATH,
            {
                "history": self.history[:200],
                "processed_orders": self.processed_orders,
                "stats": self.stats,
            },
        )
        self._save_json(LOGS_PATH, self.logs[:200])

    def _add_log(self, msg: str, level: str = "INFO") -> None:
        self.logs.insert(
            0,
            {
                "ts": datetime.now().strftime("%d.%m %H:%M:%S"),
                "level": str(level).upper(),
                "message": str(msg),
            },
        )
        self.logs = self.logs[:200]
        try:
            self._save_json(LOGS_PATH, self.logs)
        except Exception:
            pass
        try:
            from app.sockets import emit_log  # noqa: PLC0415

            loop = asyncio.get_running_loop()
            lvl = "error" if level.upper() == "ERROR" else ("warn" if level.upper() == "WARN" else "info")
            loop.create_task(emit_log(lvl, msg, plugin="AutoRefund", category="plugins", dedupe_sec=2.0))
        except Exception:
            pass

    # --------------------------------------------------------------- lifecycle
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False
        self._persist_all()
        self._add_log("Плагин AutoRefund запущен")
        await self.log("AutoRefund запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True
        self._persist_all()
        self._add_log("Плагин AutoRefund остановлен")
        await self.log("AutoRefund остановлен")

    # ------------------------------------------------------------------ state & CRUD
    def get_state(self) -> dict[str, Any]:
        return {
            "config": json.loads(json.dumps(self.config)),
            "blacklist": list(self.blacklist),
            "history": self.history[:100],
            "stats": {
                **self.stats,
                "refunded_amount": round(float(self.stats.get("refunded_amount") or 0.0), 2),
                "blacklist_count": len(self.blacklist),
            },
            "logs": self.logs[:100],
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_state()
        for k in ("enabled", "refund_bl", "send_msg", "skip_autodelivery", "skip_self_purchases"):
            if k in patch:
                self.config[k] = bool(patch[k])
        if "text" in patch and patch["text"] is not None:
            self.config["text"] = str(patch["text"])
        if "refund_bl_price_min" in patch:
            self.config["refund_bl_price_min"] = _safe_float(patch["refund_bl_price_min"], 1.0)
        if "refund_bl_price_max" in patch:
            self.config["refund_bl_price_max"] = max(
                float(self.config["refund_bl_price_min"]),
                _safe_float(patch["refund_bl_price_max"], 10.0),
            )
        if "stars_configs" in patch and isinstance(patch["stars_configs"], dict):
            merged = dict(self.config.get("stars_configs") or {})
            for sk, sv in patch["stars_configs"].items():
                if sk in ("1", "2", "3", "4", "5") and isinstance(sv, dict):
                    merged[sk] = {**(merged.get(sk) or _default_star_cfg(int(sk))), **sv}
            self.config["stars_configs"] = self._normalize_stars(merged)
        if "excluded_keywords" in patch:
            self.config["excluded_keywords"] = _safe_str_list(patch["excluded_keywords"])
        self._persist_all()
        self._add_log("Настройки AutoRefund обновлены")
        return self.get_state()

    def add_to_blacklist(self, username: str, reason: str = "Добавлен вручную") -> dict[str, Any]:
        clean = str(username or "").strip()
        if not clean:
            raise ValueError("Укажите ник покупателя")
        low = clean.lower()
        for entry in self.blacklist:
            if str(entry.get("username") or "").strip().lower() == low:
                if reason:
                    entry["reason"] = reason
                self._persist_all()
                return self.get_state()
        self.blacklist.insert(
            0,
            {
                "username": clean,
                "reason": str(reason or "Добавлен вручную"),
                "added_at": datetime.now().strftime("%d.%m %H:%M"),
            },
        )
        self._persist_all()
        self._add_log(f"Покупатель {clean} добавлен в чёрный список AutoRefund ({reason})")
        return self.get_state()

    def remove_from_blacklist(self, username: str) -> dict[str, Any]:
        low = str(username or "").strip().lower()
        self.blacklist = [e for e in self.blacklist if str(e.get("username") or "").strip().lower() != low]
        self._persist_all()
        self._add_log(f"Покупатель {username} удалён из чёрного списка AutoRefund")
        return self.get_state()

    def clear_history(self) -> dict[str, Any]:
        self.history = []
        self._persist_all()
        return self.get_state()

    # --------------------------------------------------------------- helpers
    def _is_blacklisted(self, username: str) -> bool:
        low = str(username or "").strip().lower()
        if not low:
            return False
        return any(str(e.get("username") or "").strip().lower() == low for e in self.blacklist)

    def _matches_excluded_keyword(self, title: str) -> str:
        low_title = str(title or "").lower()
        if not low_title:
            return ""
        for kw in self.config.get("excluded_keywords") or []:
            k = str(kw or "").strip().lower()
            if k and k in low_title:
                return str(kw)
        return ""

    async def _is_autodelivery_order(self, order_id: str, description: str, fp_order: Any = None) -> bool:
        """Защита от возврата по заказам, где уже была автовыдача."""
        if fp_order is not None and getattr(fp_order, "order_secrets", None):
            return True
        oid = str(order_id or "").lstrip("#").strip()
        try:
            from sqlalchemy import select  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import AutoDeliveryRule, OrderRecord  # noqa: PLC0415

            async with async_session_factory() as db:
                if oid:
                    rec = (
                        await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))
                    ).scalar_one_or_none()
                    if rec is not None and bool(rec.delivered):
                        return True
                desc_low = str(description or "").lower()
                if desc_low:
                    rules = (
                        await db.execute(select(AutoDeliveryRule).where(AutoDeliveryRule.is_active.is_(True)))
                    ).scalars().all()
                    for rule in rules:
                        if rule.lot_keyword and rule.lot_keyword.lower() in desc_low:
                            return True
        except Exception:
            pass
        return False

    async def _mark_order_refunded_in_db(self, order_id: str) -> None:
        oid = str(order_id or "").lstrip("#").strip()
        if not oid:
            return
        try:
            from sqlalchemy import select  # noqa: PLC0415
            from app.core.hold_tracker import remove_hold_order  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import OrderRecord  # noqa: PLC0415

            remove_hold_order(oid)
            async with async_session_factory() as db:
                rec = (
                    await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))
                ).scalar_one_or_none()
                if rec is not None:
                    rec.status = "REFUNDED"
                    await db.commit()
        except Exception:
            pass

    async def _execute_refund(self, order_id: str, account: dict[str, Any]) -> None:
        from app.routers.orders import _change_order_status_sync  # noqa: PLC0415

        gk = str(account.get("golden_key") or self._account_auth.get("golden_key") or "").strip()
        ua = str(account.get("user_agent") or self._account_auth.get("user_agent") or "").strip()
        if not gk:
            raise ValueError("Нет golden_key аккаунта для возврата")
        await asyncio.to_thread(_change_order_status_sync, gk, ua, order_id, "refund")
        await self._mark_order_refunded_in_db(order_id)

    async def _send_chat_reply(self, chat_id: int, text: str, account: dict[str, Any]) -> bool:
        clean = str(text or "").strip()
        if not clean or not chat_id:
            return False
        gk = str(account.get("golden_key") or self._account_auth.get("golden_key") or "").strip()
        ua = str(account.get("user_agent") or self._account_auth.get("user_agent") or "").strip()
        if not gk:
            return False
        try:
            from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

            await asyncio.to_thread(_send_chat_message_sync, gk, ua, int(chat_id), clean)
            return True
        except Exception as exc:
            self._add_log(f"Не удалось отправить сообщение в чат #{chat_id}: {exc}", "WARN")
            return False

    def _record_history(
        self,
        *,
        order_id: str,
        buyer: str,
        price: float,
        reason: str,
        status: str,
        detail: str = "",
    ) -> None:
        self.history.insert(
            0,
            {
                "order_id": order_id,
                "buyer": buyer,
                "price": round(float(price or 0.0), 2),
                "reason": reason,
                "status": status,  # refunded | skipped | error | bl_only | msg_only
                "detail": detail,
                "ts": datetime.now().strftime("%d.%m %H:%M:%S"),
            },
        )
        self.history = self.history[:200]
        self._persist_all()

    # --------------------------------------------------------------- events
    async def on_event(self, data: dict[str, Any]) -> None:
        acc = data.get("account") or {}
        if isinstance(acc, dict) and acc.get("golden_key"):
            self._account_auth = {
                "golden_key": str(acc["golden_key"]),
                "user_agent": str(acc.get("user_agent") or ""),
                "username": str(acc.get("username") or ""),
            }
        if not self.config.get("enabled"):
            return

        etype = data.get("type")
        if etype == "new_order":
            await self._handle_new_order(data.get("order") or {}, acc)
        elif etype == "new_review":
            await self._handle_new_review(data.get("review") or {}, acc, edited=bool(data.get("edited")))

    async def _handle_new_order(self, order: dict[str, Any], acc: dict[str, Any]) -> None:
        oid = str(order.get("order_id") or "").lstrip("#").strip()
        buyer = str(order.get("buyer") or "").strip()
        desc = str(order.get("description") or "").strip()
        price = float(order.get("price") or 0.0)
        st = str(order.get("status") or "").upper()
        chat_id = int(order.get("buyer_chat_id") or 0)
        my_name = str(acc.get("username") or self._account_auth.get("username") or "").strip().lower()

        if not oid or not buyer:
            return
        if self.config.get("skip_self_purchases", True) and my_name and buyer.lower() == my_name:
            return
        if "REFUND" in st or "CLOSED" in st:
            return
        if not self._is_blacklisted(buyer):
            return

        async with self._lock:
            key = f"bl:{oid}"
            if key in self.processed_orders:
                return
            ex_kw = self._matches_excluded_keyword(desc)
            if ex_kw:
                self.processed_orders[key] = time.time()
                self.stats["skipped_count"] += 1
                self._record_history(
                    order_id=oid,
                    buyer=buyer,
                    price=price,
                    reason="ЧС",
                    status="skipped",
                    detail=f"Исключение по слову «{ex_kw}»",
                )
                self._add_log(f"Заказ #{oid} ({buyer}): пропуск ЧС по ключевому слову «{ex_kw}»")
                return

            pmin = float(self.config.get("refund_bl_price_min") or 0.0)
            pmax = float(self.config.get("refund_bl_price_max") or 0.0)
            if not (pmin <= price <= pmax):
                return

            self.processed_orders[key] = time.time()
            did_refund = False
            if self.config.get("refund_bl"):
                fp_order = None
                if self.config.get("skip_autodelivery", True):
                    try:
                        from app.funpay_session import get_fp_account  # noqa: PLC0415

                        gk = str(acc.get("golden_key") or "").strip()
                        ua = str(acc.get("user_agent") or "").strip()
                        if gk:
                            fp_acc = await asyncio.to_thread(get_fp_account, gk, ua)
                            fp_order = await asyncio.to_thread(fp_acc.get_order, oid)
                            if not chat_id and getattr(fp_order, "chat_id", None):
                                chat_id = int(fp_order.chat_id)
                    except Exception:
                        fp_order = None
                    if await self._is_autodelivery_order(oid, desc, fp_order):
                        self.stats["skipped_count"] += 1
                        self._record_history(
                            order_id=oid,
                            buyer=buyer,
                            price=price,
                            reason="ЧС",
                            status="skipped",
                            detail="Сработала автовыдача (защита от возврата)",
                        )
                        self._add_log(f"Заказ #{oid} ({buyer}): автовыдача — деньги покупателю из ЧС не возвращены", "WARN")
                        return

                try:
                    await self._execute_refund(oid, acc)
                    did_refund = True
                    self.stats["refunded_count"] += 1
                    self.stats["bl_refunds"] += 1
                    self.stats["refunded_amount"] = round(float(self.stats["refunded_amount"]) + price, 2)
                    self._record_history(
                        order_id=oid,
                        buyer=buyer,
                        price=price,
                        reason="ЧС",
                        status="refunded",
                        detail=desc[:80],
                    )
                    self._add_log(f"Авто-возврат по ЧС: заказ #{oid} ({buyer}, {price:.2f} ₽)")
                except Exception as exc:
                    self._record_history(
                        order_id=oid,
                        buyer=buyer,
                        price=price,
                        reason="ЧС",
                        status="error",
                        detail=str(exc)[:140],
                    )
                    self._add_log(f"Ошибка возврата по ЧС #{oid}: {exc}", "ERROR")
                    return

            if self.config.get("send_msg") and str(self.config.get("text") or "").strip():
                if not chat_id and buyer:
                    try:
                        from app.routers.chats import _find_chat_by_username_sync  # noqa: PLC0415

                        found = await asyncio.to_thread(
                            _find_chat_by_username_sync,
                            str(acc.get("golden_key") or ""),
                            str(acc.get("user_agent") or ""),
                            buyer,
                        )
                        if found:
                            chat_id = int(found)
                    except Exception:
                        pass
                if chat_id and await self._send_chat_reply(chat_id, str(self.config["text"]), acc):
                    if not did_refund:
                        self._record_history(
                            order_id=oid,
                            buyer=buyer,
                            price=price,
                            reason="ЧС",
                            status="msg_only",
                            detail="Отправлено предупреждение в чат",
                        )
                    self._add_log(f"ЧС: отправлено сообщение покупателю {buyer} (чат #{chat_id})")

    async def _handle_new_review(self, rev: dict[str, Any], acc: dict[str, Any], *, edited: bool = False) -> None:
        if edited:
            return
        if rev.get("is_buyer_order"):
            return
        oid = str(rev.get("order_id") or "").lstrip("#").strip()
        stars = int(rev.get("rating") or 0)
        buyer = str(rev.get("buyer_name") or "").strip()
        chat_id = int(rev.get("chat_id") or 0)
        title = str(rev.get("order_title") or "").strip()
        my_name = str(acc.get("username") or self._account_auth.get("username") or "").strip().lower()

        if not oid or not (1 <= stars <= 5):
            return
        if self.config.get("skip_self_purchases", True) and my_name and buyer.lower() == my_name:
            return

        scfg = (self.config.get("stars_configs") or {}).get(str(stars))
        if not isinstance(scfg, dict):
            return
        if not (scfg.get("refund") or scfg.get("send_msg") or scfg.get("add_bl")):
            return

        async with self._lock:
            key = f"rev:{oid}"
            if key in self.processed_orders:
                return

            # Получаем сумму/статус/секреты заказа для точной проверки диапазона цен и защиты автовыдачи
            order_price = 0.0
            fp_order = None
            order_status = ""
            try:
                from sqlalchemy import select  # noqa: PLC0415
                from app.database import async_session_factory  # noqa: PLC0415
                from app.models import OrderRecord  # noqa: PLC0415

                async with async_session_factory() as db:
                    rec = (
                        await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))
                    ).scalar_one_or_none()
                    if rec is not None:
                        order_price = float(rec.price or 0.0)
                        order_status = str(rec.status or "").upper()
                        if not title:
                            title = str(rec.description or "").strip()
            except Exception:
                pass

            try:
                from app.funpay_session import get_fp_account  # noqa: PLC0415

                gk = str(acc.get("golden_key") or "").strip()
                ua = str(acc.get("user_agent") or "").strip()
                if gk:
                    fp_acc = await asyncio.to_thread(get_fp_account, gk, ua)
                    fp_order = await asyncio.to_thread(fp_acc.get_order, oid)
                    order_price = float(getattr(fp_order, "sum", order_price) or order_price)
                    if not buyer:
                        buyer = str(getattr(fp_order, "buyer_username", "") or "")
                    if not chat_id and getattr(fp_order, "chat_id", None):
                        chat_id = int(fp_order.chat_id)
                    if not title:
                        title = str(getattr(fp_order, "short_description", "") or "")
                    st_obj = getattr(fp_order, "status", None)
                    order_status = str(getattr(st_obj, "name", st_obj) or order_status).upper()
            except Exception:
                pass

            if self.config.get("skip_self_purchases", True) and my_name and buyer.lower() == my_name:
                return

            ex_kw = self._matches_excluded_keyword(title)
            if ex_kw:
                self.processed_orders[key] = time.time()
                self.stats["skipped_count"] += 1
                self._record_history(
                    order_id=oid,
                    buyer=buyer,
                    price=order_price,
                    reason=f"Отзыв {stars}★",
                    status="skipped",
                    detail=f"Исключение по слову «{ex_kw}»",
                )
                self._add_log(f"Отзыв {stars}★ по #{oid}: пропуск по ключевому слову «{ex_kw}»")
                return

            pmin = float(scfg.get("price_min") or 0.0)
            pmax = float(scfg.get("price_max") or 0.0)
            if not (pmin <= order_price <= pmax):
                return

            self.processed_orders[key] = time.time()
            actions_done: list[str] = []

            if scfg.get("refund"):
                if "REFUND" in order_status:
                    self.stats["skipped_count"] += 1
                    self._record_history(
                        order_id=oid,
                        buyer=buyer,
                        price=order_price,
                        reason=f"Отзыв {stars}★",
                        status="skipped",
                        detail="Заказ уже возвращён",
                    )
                elif self.config.get("skip_autodelivery", True) and await self._is_autodelivery_order(oid, title, fp_order):
                    self.stats["skipped_count"] += 1
                    self._record_history(
                        order_id=oid,
                        buyer=buyer,
                        price=order_price,
                        reason=f"Отзыв {stars}★",
                        status="skipped",
                        detail="Сработала автовыдача (защита от возврата)",
                    )
                    self._add_log(f"Отзыв {stars}★ по #{oid}: заказ с автовыдачей — возврат пропущен", "WARN")
                else:
                    try:
                        await self._execute_refund(oid, acc)
                        self.stats["refunded_count"] += 1
                        self.stats["review_refunds"] += 1
                        self.stats["refunded_amount"] = round(float(self.stats["refunded_amount"]) + order_price, 2)
                        actions_done.append("refunded")
                        self._add_log(f"Авто-возврат за отзыв {stars}★: заказ #{oid} ({buyer}, {order_price:.2f} ₽)")
                    except Exception as exc:
                        self._record_history(
                            order_id=oid,
                            buyer=buyer,
                            price=order_price,
                            reason=f"Отзыв {stars}★",
                            status="error",
                            detail=str(exc)[:140],
                        )
                        self._add_log(f"Ошибка возврата за отзыв #{oid}: {exc}", "ERROR")

            if scfg.get("send_msg") and str(scfg.get("text") or "").strip():
                if await self._send_chat_reply(chat_id, str(scfg["text"]), acc):
                    actions_done.append("msg")
                    self._add_log(f"Отзыв {stars}★ (#{oid}): отправлено сообщение в чат #{chat_id}")

            if scfg.get("add_bl") and buyer:
                if not self._is_blacklisted(buyer):
                    self.add_to_blacklist(buyer, reason=f"Отзыв {stars}★ (#{oid})")
                    self.stats["bl_added"] += 1
                actions_done.append("bl")

            if "refunded" in actions_done:
                self._record_history(
                    order_id=oid,
                    buyer=buyer,
                    price=order_price,
                    reason=f"Отзыв {stars}★",
                    status="refunded",
                    detail=title[:80],
                )
            elif actions_done:
                self._record_history(
                    order_id=oid,
                    buyer=buyer,
                    price=order_price,
                    reason=f"Отзыв {stars}★",
                    status="msg_only" if "msg" in actions_done else "bl_only",
                    detail="Отправлено сообщение / добавлен в ЧС",
                )

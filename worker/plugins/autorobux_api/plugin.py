"""FunPay Target Worker Plugin: AutoRobux API (RBXCRATE GamePass delivery)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import math
from pathlib import Path
import re
import time
from typing import Any

import httpx

from app.core.plugin_base import BasePlugin

RBXCRATE_BASE = "https://rbxcrate.com"
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "autorobux_api"
CONFIG_PATH = DATA_DIR / "config.json"
ORDERS_PATH = DATA_DIR / "orders.json"
LOGS_PATH = DATA_DIR / "logs.json"

DEFAULT_TEMPLATES = {
    "ask_username": (
        "💎 Заказ #{order_id} на {ordered_robux} Robux принят!\n"
        "ℹ️ Режим выдачи: {calc_mode_label}\n\n"
        "1️⃣ Отправьте ваш Roblox username (никнейм, например: Builderman).\n\n"
        "📌 Команды: !гайд — как создать игру и GamePass | !режим — как считается комиссия"
    ),
    "invalid_username": (
        "⚠️ Не удалось распознать Roblox username. Используйте 3–20 латинских букв, цифр или _."
    ),
    "ask_place_id": (
        "✅ Ник принят: {roblox_username}.\n\n"
        "2️⃣ Отправьте Place ID игры или ссылку вида https://www.roblox.com/games/1234567890/\n"
        "(Чтобы изменить ник — отправьте -)"
    ),
    "invalid_place_id": (
        "⚠️ Не удалось распознать Place ID. Отправьте только число или ссылку на игру Roblox (или - для сброса)."
    ),
    "confirm_data": (
        "📋 Проверьте данные заказа #{order_id}:\n\n"
        "👤 Roblox: {roblox_username}\n"
        "🎮 Place ID: {place_id}\n"
        "💎 К выдаче: {provider_robux} Robux\n\n"
        "Напишите +, чтобы подтвердить, или -, чтобы заполнить заново."
    ),
    "confirm_hint": (
        "ℹ️ Для запуска выдачи по заказу #{order_id} отправьте +, или - чтобы ввести данные заново."
    ),
    "order_accepted": (
        "⏳ Данные подтверждены. Заказ #{order_id} передан поставщику RBXCRATE. Статус проверяется автоматически."
    ),
    "order_in_progress": (
        "⏳ Заказ #{order_id} уже в работе у поставщика ({roblox_username}, {provider_robux} R$). Ожидайте завершения."
    ),
    "order_completed": (
        "✅ Заказ #{order_id} выполнен!\nВыдано: {provider_robux} Robux для {roblox_username}.\n\nСпасибо за покупку!"
    ),
    "gamepass_not_found": (
        "⚠️ Game Pass ровно на {provider_robux} Robux не найден в игре {place_id}. "
        "Создайте пасс за эту цену, отключите Regional Pricing и отправьте + (или - для сброса)."
    ),
    "regional_pricing": (
        "⚠️ RBXCRATE не смог обработать Game Pass из-за региональных цен. "
        "Отключите Regional Pricing, подождите 1–2 минуты и отправьте +."
    ),
    "user_not_found": (
        "⚠️ Игрок {roblox_username} не найден или владелец Game Pass не совпадает. Отправьте - чтобы ввести ник заново."
    ),
    "owner_called": (
        "⏳ По заказу #{order_id} сейчас недостаточно средств у поставщика. Мы уже позвали владельца в этот чат!"
    ),
    "rate_too_high": (
        "⏳ Заказ #{order_id} поставлен на проверку администратору (высокий курс поставщика). Скоро всё проверим!"
    ),
    "cmd_guide": (
        "📘 Как создать игру и GamePass в Roblox:\n\n"
        "1️⃣ Откройте create.roblox.com и выберите публичную игру (Public).\n"
        "2️⃣ Перейдите в Monetization → Passes → Create a Pass.\n"
        "3️⃣ Откройте созданный пасс → Sales → включите «Item for Sale».\n"
        "4️⃣ Укажите точную цену в Robux, отключите Regional Pricing и нажмите Save Changes.\n"
        "5️⃣ Откройте страницу игры на roblox.com и отправьте ссылку вида https://www.roblox.com/games/1234567890/"
    ),
    "cmd_mode": (
        "ℹ️ Режим выдачи Robux: {calc_mode_label}\n\n"
        "Если хотите уточнить расчёт по конкретному лоту — скиньте ссылку на лот!"
    ),
}

DEFAULT_CONFIG = {
    "enabled": False,
    "api_key": "",
    "delivery_method": "gamepass",
    "is_pre_order": True,
    "check_ownership": False,
    "max_rate_usd": 0.0,
    "auto_sync_stock": False,
    "sync_lot_ids": [],
    "calc_mode": "after_fee",  # exact | add_percent | after_fee
    "calc_percent": 0.0,
    "lot_rules": [],
    "only_robux_category": True,
    "extract_from_title": True,
    "robux_keywords": "robux,робукс,робуксы,робуксов,рб,rbx,r$",
    "fallback_unit_robux": 1,
    "min_robux": 1,
    "max_robux": 100000,
    "ignore_keywords": "",
    "poll_interval": 20,
    "templates": dict(DEFAULT_TEMPLATES),
}

_INSTANCE: AutoRobuxAPIPlugin | None = None


def get_autorobux_plugin() -> AutoRobuxAPIPlugin | None:
    return _INSTANCE


class AutoRobuxAPIPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.logs: list[dict[str, Any]] = []
        self._market_cache: dict[str, Any] = {"ts": 0.0, "ok": False, "balance": None, "tiers": [], "stock": {}}
        self._poll_task: asyncio.Task[None] | None = None
        self._account_auth: dict[str, str] = {}
        self._load_all()

    def _load_json(self, path: Path, default: Any) -> Any:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return default

    def _save_json(self, path: Path, data: Any) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_all(self) -> None:
        raw_cfg = self._load_json(CONFIG_PATH, {})
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(raw_cfg, dict):
            cfg.update(raw_cfg)
        tpl = dict(DEFAULT_TEMPLATES)
        if isinstance(cfg.get("templates"), dict):
            tpl.update({k: v for k, v in cfg["templates"].items() if isinstance(v, str) and v.strip()})
        cfg["templates"] = tpl
        self.config = cfg
        raw_orders = self._load_json(ORDERS_PATH, {})
        self.orders = raw_orders if isinstance(raw_orders, dict) else {}
        raw_logs = self._load_json(LOGS_PATH, [])
        self.logs = raw_logs if isinstance(raw_logs, list) else []

    def _add_log(self, message: str, level: str = "INFO") -> None:
        ts = datetime.now().strftime("%d.%m. %H:%M")
        self.logs.insert(0, {"ts": ts, "level": level.upper(), "message": message})
        self.logs = self.logs[:150]
        self._save_json(LOGS_PATH, self.logs)

    def _calc_provider_robux(self, ordered: int, mode: str, pct: float) -> int:
        if mode == "add_percent":
            return max(1, int(math.ceil(ordered * (1.0 + max(0.0, pct) / 100.0))))
        if mode == "after_fee":
            return max(1, int(math.ceil(ordered / 0.7)))
        return max(1, int(ordered))

    def _calc_mode_human(self) -> str:
        mode = str(self.config.get("calc_mode", "after_fee"))
        if mode == "after_fee":
            return "Комиссия 30% на продавце (покупатель получает ровно столько, сколько оплатил: 100 → 143 R$)"
        if mode == "add_percent":
            return f"Добавить +{float(self.config.get('calc_percent') or 0):g}%"
        return "Без учёта комиссии (100 → 100 R$, придёт 70)"

    async def on_start(self) -> None:
        self.config["enabled"] = True
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин запущен")
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = asyncio.create_task(self._poll_loop())
        await self.log("AutoRobux API запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин остановлен")
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
        await self.log("AutoRobux API остановлен")

    async def _poll_loop(self) -> None:
        while self.config.get("enabled"):
            try:
                await asyncio.sleep(max(10, int(self.config.get("poll_interval") or 20)))
                if not self.config.get("api_key"):
                    continue
                for oid, rec in list(self.orders.items()):
                    if rec.get("state") == "processing":
                        await self.sync_order(oid)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка фоновой сверки: {exc}", "ERROR")

    async def _rbx_request(self, method: str, path: str, payload: dict | None = None) -> tuple[bool, Any]:
        key = str(self.config.get("api_key") or "").strip()
        if not key:
            return False, "API-ключ RBXCRATE не задан"
        headers = {"api-key": key, "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if method == "GET":
                    r = await client.get(f"{RBXCRATE_BASE}{path}", headers=headers)
                else:
                    r = await client.post(f"{RBXCRATE_BASE}{path}", headers=headers, json=payload or {})
            data = r.json() if r.content else {}
            if r.status_code >= 400:
                msg = data.get("message") or data.get("error") or f"HTTP {r.status_code}"
                return False, msg
            return True, data
        except Exception as exc:
            return False, str(exc)

    async def fetch_rbx_market(self, force: bool = False) -> dict[str, Any]:
        key = str(self.config.get("api_key") or "").strip()
        if not key:
            return {"ok": False, "err": "API-ключ не задан", "balance": None, "tiers": [], "stock": {}}
        now = time.time()
        if not force and (now - float(self._market_cache.get("ts") or 0)) < 60 and self._market_cache.get("ok"):
            return self._market_cache
        ok_b, bal = await self._rbx_request("GET", "/api/shared/balance")
        ok_d, dstk = await self._rbx_request("GET", "/api/orders/detailed-stock")
        ok_s, stk = await self._rbx_request("GET", "/api/orders/stock")
        if not ok_b and not ok_d and not ok_s:
            return {"ok": False, "err": str(bal or dstk or stk), "balance": None, "tiers": [], "stock": {}}
        bal_val = bal.get("balance") if ok_b and isinstance(bal, dict) else None
        tiers = sorted(
            [x for x in dstk if isinstance(x, dict) and x.get("rate") is not None],
            key=lambda x: float(x.get("rate") or 0),
        ) if ok_d and isinstance(dstk, list) else []
        stk_val = stk if ok_s and isinstance(stk, dict) else {}
        self._market_cache = {"ts": now, "ok": True, "balance": bal_val, "tiers": tiers, "stock": stk_val, "err": ""}
        return self._market_cache

    def get_state(self) -> dict[str, Any]:
        orders_list = sorted(self.orders.values(), key=lambda x: x.get("created_at", 0), reverse=True)
        total = len(orders_list)
        confirmed = sum(1 for o in orders_list if o.get("state") in ("processing", "completed"))
        active = sum(1 for o in orders_list if o.get("state") not in ("completed", "cancelled"))
        completed_rbx = sum(int(o.get("provider_robux") or 0) for o in orders_list if o.get("state") == "completed")
        safe_cfg = dict(self.config)
        raw_key = str(safe_cfg.get("api_key") or "")
        safe_cfg["has_api_key"] = bool(raw_key)
        safe_cfg["api_key_masked"] = f"***{raw_key[-4:]}" if len(raw_key) >= 4 else ""
        safe_cfg["api_key"] = ""
        return {
            "config": safe_cfg,
            "orders": orders_list,
            "stats": {
                "total_orders": total,
                "confirmed_rbxcrate": confirmed,
                "active_orders": active,
                "completed_robux": completed_rbx,
            },
            "logs": self.logs,
            "rbx_market": self._market_cache,
            "default_templates": DEFAULT_TEMPLATES,
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k == "api_key":
                if isinstance(v, str) and v.strip():
                    self.config["api_key"] = v.strip()
                continue
            if k == "templates" and isinstance(v, dict):
                self.config["templates"].update(v)
                continue
            if k in DEFAULT_CONFIG:
                self.config[k] = v
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Настройки плагина обновлены")
        return self.get_state()

    def delete_key(self) -> dict[str, Any]:
        self.config["api_key"] = ""
        self._market_cache = {"ts": 0.0, "ok": False, "balance": None, "tiers": [], "stock": {}}
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("API-ключ RBXCRATE удалён", "WARN")
        return self.get_state()

    async def sync_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        ok, info = await self._rbx_request("POST", "/api/orders/info", {"orderId": f"fp_{oid}"})
        if ok and isinstance(info, dict):
            st = str(info.get("status", "")).lower()
            if st in ("completed", "done", "success"):
                was_done = rec.get("state") == "completed"
                rec["state"] = "completed"
                rec["rbx_status"] = "Completed"
                rec["updated_at"] = int(time.time())
                rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
                self._save_json(ORDERS_PATH, self.orders)
                if not was_done:
                    self._add_log(f"Заказ #{oid} выполнен RBXCRATE ({rec['provider_robux']} R$)")
                    if rec.get("buyer_chat_id"):
                        await self._send_fp_chat(rec["buyer_chat_id"], self._render_tpl("order_completed", rec))
            elif st in ("cancelled", "failed", "error"):
                rec["state"] = "cancelled"
                rec["rbx_status"] = st
                rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
        return {"ok": ok, "info": info, "order": rec}

    async def force_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        payload = {
            "orderId": f"fp_{oid}",
            "robloxUsername": rec.get("roblox_username") or "Builderman",
            "robuxAmount": int(rec.get("provider_robux") or 1),
            "placeId": int(rec.get("place_id") or 0),
            "isPreOrder": bool(self.config.get("is_pre_order", True)),
            "checkOwnership": bool(self.config.get("check_ownership", False)),
        }
        ok, res = await self._rbx_request("POST", "/api/orders/gamepass", payload)
        if ok:
            rec["state"] = "processing"
            rec["rbx_status"] = "Processing"
            rec["last_error"] = ""
            self._add_log(f"Заказ #{oid} отправлен в RBXCRATE")
        else:
            rec["state"] = "await_fix"
            rec["last_error"] = str(res)
            self._add_log(f"Заказ #{oid}: {res}", "ERROR")
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        return {"ok": ok, "res": res, "order": rec}

    async def cancel_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        ok, res = await self._rbx_request("POST", "/api/orders/cancel", {"orderId": f"fp_{oid}"})
        if ok:
            rec["state"] = "cancelled"
            rec["rbx_status"] = "Cancelled"
            rec["updated_at"] = int(time.time())
            self._save_json(ORDERS_PATH, self.orders)
            self._add_log(f"Заказ #{oid} отменён в RBXCRATE", "WARN")
        return {"ok": ok, "res": res, "order": rec}

    def create_test_sale(self, ordered_robux: int = 30) -> dict[str, Any]:
        oid = f"TEST{int(time.time()) % 10000}"
        mode = str(self.config.get("calc_mode", "after_fee"))
        pct = float(self.config.get("calc_percent") or 0.0)
        prov = self._calc_provider_robux(ordered_robux, mode, pct)
        rec = {
            "order_id": oid,
            "buyer_username": "TestBuyer",
            "account_label": "Аккаунт #1",
            "ordered_robux": ordered_robux,
            "provider_robux": prov,
            "roblox_username": "",
            "place_id": 0,
            "state": "await_username",
            "rbx_status": "Ждёт данных",
            "last_error": "",
            "greeted": False,
            "created_at": int(time.time()),
            "updated_at": int(time.time()),
            "updated_label": str(o.get("date") or datetime.now().strftime("%d.%m, %H:%M")),
        }
        self.orders[oid] = rec
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(f"Создана пробная продажа #{oid} на {ordered_robux} Robux")
        return rec

    def _calc_mode_label(self) -> str:
        mode = str(self.config.get("calc_mode", "after_fee"))
        if mode == "after_fee":
            return "Комиссия 30% на продавце (вы получаете ровно заказанное количество)"
        if mode == "add_percent":
            pct = float(self.config.get("calc_percent") or 0)
            return f"Доплата +{pct:g}%"
        return "Без учёта комиссии (точное количество)"

    def _render_tpl(self, key: str, rec: dict[str, Any] | None = None) -> str:
        tpls = self.config.get("templates") or DEFAULT_TEMPLATES
        raw = str(tpls.get(key) or DEFAULT_TEMPLATES.get(key) or "")
        rec = rec or {}
        vals = {
            "order_id": rec.get("order_id", ""),
            "ordered_robux": rec.get("ordered_robux", 0),
            "provider_robux": rec.get("provider_robux", 0),
            "roblox_username": rec.get("roblox_username", ""),
            "place_id": rec.get("place_id", 0),
            "calc_mode_label": self._calc_mode_label(),
        }
        for k, v in vals.items():
            raw = raw.replace("{" + k + "}", str(v))
        return raw

    def _extract_robux(self, desc: str) -> int:
        text = (desc or "").lower()
        # Check ignore keywords
        ignores = [w.strip().lower() for w in str(self.config.get("ignore_keywords") or "").split(",") if w.strip()]
        if any(w in text for w in ignores):
            return 0
        # Check robux keywords
        kws = [w.strip().lower() for w in str(self.config.get("robux_keywords") or "").split(",") if w.strip()]
        if kws and not any(w in text for w in kws):
            return 0
        # Extract number before [ед.] robux/r$/рб or first number (ignoring "(5 дней)")
        m = re.search(r"(\d{1,7})\s*(?:ед\.?\s*)?(?:robux|rbx|r\$|робукс\w*|рб)", text)
        if not m:
            cleaned = re.sub(r"\d+\s*(?:дн\w*|day\w*|час\w*|ч\.)", " ", text)
            m = re.search(r"(\d{1,7})", cleaned)
        if not m:
            return int(self.config.get("fallback_unit_robux") or 0)
        val = int(m.group(1))
        # Multiply by amount if present like ", 2 шт" (not "18 ед.")
        m_amt = re.search(r"(\d+)\s*шт\.?", text)
        if m_amt:
            val *= int(m_amt.group(1))
        min_r = int(self.config.get("min_robux") or 1)
        max_r = int(self.config.get("max_robux") or 100000)
        if val < min_r or val > max_r:
            return 0
        return val

    async def _send_fp_chat(self, chat_id: int | str, text: str, account: dict[str, Any] | None = None) -> None:
        if not chat_id or not text:
            return
        gk = (account or {}).get("golden_key") or self._account_auth.get("golden_key")
        ua = (account or {}).get("user_agent") or self._account_auth.get("user_agent")
        if not gk:
            return
        try:
            from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

            await asyncio.to_thread(_send_chat_message_sync, gk, ua, int(chat_id), text)
        except Exception as exc:
            self._add_log(f"Ошибка отправки в чат #{chat_id}: {exc}", "ERROR")

    async def _resolve_chat_id(self, buyer_username: str, account: dict[str, Any] | None = None) -> int:
        if not buyer_username:
            return 0
        gk = (account or {}).get("golden_key") or self._account_auth.get("golden_key")
        ua = (account or {}).get("user_agent") or self._account_auth.get("user_agent")
        if not gk:
            return 0
        try:
            from app.routers.funpay import _fetch_chats_sync  # noqa: PLC0415

            chats = await asyncio.to_thread(_fetch_chats_sync, gk, ua)
            target = buyer_username.strip().lower()
            for ch in chats or []:
                if str(ch.get("name") or "").strip().lower() == target and ch.get("chat_id"):
                    return int(ch["chat_id"])
        except Exception:
            pass
        return 0

    async def _ensure_order_record(
        self, o: dict[str, Any], acc: dict[str, Any], notify_buyer: bool = False
    ) -> dict[str, Any] | None:
        oid = str(o.get("order_id") or "").strip()
        if not oid:
            return None
        fp_status = str(o.get("status") or "").upper()
        is_fp_refund = "REFUND" in fp_status
        is_fp_closed = any(x in fp_status for x in ("CLOSED", "COMPLET", "DONE"))

        existing = self.orders.get(oid)
        if existing is not None:
            if is_fp_refund and existing.get("state") != "cancelled":
                existing["state"] = "cancelled"
                existing["rbx_status"] = "Возврат средств"
                existing["updated_at"] = int(time.time())
                existing["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
                self._save_json(ORDERS_PATH, self.orders)
                self._add_log(f"Заказ #{oid} отменён (возврат средств на FunPay)", "WARN")
            elif is_fp_closed and existing.get("state") not in ("completed", "cancelled"):
                existing["state"] = "completed"
                existing["rbx_status"] = "Выдан на FunPay"
                existing["updated_at"] = int(time.time())
                existing["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
                self._save_json(ORDERS_PATH, self.orders)
            elif (
                notify_buyer
                and existing.get("state") == "await_username"
                and not existing.get("greeted")
            ):
                cid = int(existing.get("buyer_chat_id") or o.get("buyer_chat_id") or 0)
                if not cid and existing.get("buyer_username"):
                    cid = await self._resolve_chat_id(existing["buyer_username"], acc)
                if cid:
                    existing["buyer_chat_id"] = cid
                    existing["greeted"] = True
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", existing), acc)
            return None

        if is_fp_refund:
            return None
        desc = str(o.get("description") or "")
        ordered = self._extract_robux(desc)
        if ordered <= 0:
            return None
        mode = str(self.config.get("calc_mode", "after_fee"))
        pct = float(self.config.get("calc_percent") or 0.0)
        for rule in self.config.get("lot_rules") or []:
            kw = str(rule.get("keyword") or "").strip().lower()
            if kw and kw in desc.lower():
                mode = str(rule.get("mode") or mode)
                pct = float(rule.get("percent") or pct)
                if int(rule.get("robux_override") or 0) > 0:
                    ordered = int(rule["robux_override"])
                break
        prov = self._calc_provider_robux(ordered, mode, pct)
        fp_status = str(o.get("status") or "").upper()
        is_fp_closed = any(x in fp_status for x in ("CLOSED", "COMPLET", "DONE"))
        rec = {
            "order_id": oid,
            "buyer_username": str(o.get("buyer") or ""),
            "buyer_chat_id": int(o.get("buyer_chat_id") or 0),
            "account_label": str(acc.get("username") or "FunPay"),
            "ordered_robux": ordered,
            "provider_robux": prov,
            "roblox_username": "",
            "place_id": 0,
            "state": "completed" if is_fp_closed else "await_username",
            "rbx_status": "Выдан на FunPay" if is_fp_closed else "Ждёт имя Roblox",
            "last_error": "",
            "greeted": False,
            "created_at": int(time.time()),
            "updated_at": int(time.time()),
            "updated_label": str(o.get("date") or datetime.now().strftime("%d.%m, %H:%M")),
        }
        # Check if already registered in RBXCRATE
        if self.config.get("api_key"):
            ok, info = await self._rbx_request("POST", "/api/orders/info", {"orderId": f"fp_{oid}"})
            if ok and isinstance(info, dict) and info.get("status"):
                st = str(info.get("status", "")).lower()
                if st in ("completed", "done", "success"):
                    rec["state"] = "completed"
                    rec["rbx_status"] = "Подтверждено RBXCRATE"
                elif st in ("cancelled", "failed", "error"):
                    rec["state"] = "cancelled"
                    rec["rbx_status"] = st
                else:
                    rec["state"] = "processing"
                    rec["rbx_status"] = "Подтверждено RBXCRATE"
        self.orders[oid] = rec
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(f"Найден заказ #{oid} на {ordered} R$ ({rec['rbx_status']})")
        if notify_buyer and rec["state"] == "await_username":
            if not rec["buyer_chat_id"] and rec.get("buyer_username"):
                rec["buyer_chat_id"] = await self._resolve_chat_id(rec["buyer_username"], acc)
            if rec["buyer_chat_id"]:
                rec["greeted"] = True
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(rec["buyer_chat_id"], self._render_tpl("ask_username", rec), acc)
        return rec

    async def on_event(self, data: dict[str, Any]) -> None:
        if not self.config.get("enabled"):
            return
        acc = data.get("account") or {}
        if acc.get("golden_key"):
            self._account_auth = {"golden_key": acc["golden_key"], "user_agent": acc.get("user_agent", "")}

        etype = data.get("type")
        if etype == "sync_paid_orders":
            for o in data.get("orders") or []:
                await self._ensure_order_record(o, acc, notify_buyer=True)
            return

        if etype == "new_order":
            o = data.get("order") or {}
            await self._ensure_order_record(o, acc, notify_buyer=True)
            return

        if etype == "new_message":
            ch = data.get("chat") or {}
            cid = int(ch.get("chat_id") or 0)
            msg = str(ch.get("last_message") or "").strip()
            if not cid or not msg:
                return
            low = msg.lower()
            # Ignore FunPay system notifications and our own bot messages
            if (
                ("оплатил заказ" in low)
                or ("вернул деньги" in low)
                or ("подтвердил успешное выполнение" in low)
                or ("не забудьте потом нажать" in low)
                or ("подтвердить получение валюты" in low)
                or ("оставил отзыв" in low)
                or ("не удалось распознать" in low)
                or ("отправьте ваш roblox username" in low)
                or ("укажите place id" in low)
                or ("проверьте данные заказа" in low)
            ):
                return
            if low == "!гайд":
                await self._send_fp_chat(cid, self._render_tpl("cmd_guide"), acc)
                return
            if low == "!режим":
                await self._send_fp_chat(cid, self._render_tpl("cmd_mode"), acc)
                return

            # Find active order for this buyer/chat
            target_rec = None
            buyer_name = str(ch.get("name") or "").lower()
            for rec in sorted(self.orders.values(), key=lambda x: x.get("created_at", 0), reverse=True):
                if rec.get("state") in ("await_username", "await_place_id", "await_confirm", "await_fix"):
                    if (rec.get("buyer_chat_id") and int(rec["buyer_chat_id"]) == cid) or (
                        buyer_name and str(rec.get("buyer_username") or "").lower() == buyer_name
                    ):
                        target_rec = rec
                        break
            if not target_rec:
                return

            oid = target_rec["order_id"]
            st = target_rec["state"]

            if st == "await_username":
                uname = msg.lstrip("@").strip()
                if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", uname):
                    if not target_rec.get("greeted"):
                        target_rec["greeted"] = True
                        target_rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                        await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                        return
                    await self._send_fp_chat(cid, self._render_tpl("invalid_username", target_rec), acc)
                    return
                target_rec["roblox_username"] = uname
                target_rec["buyer_chat_id"] = cid
                target_rec["state"] = "await_place_id"
                target_rec["rbx_status"] = "Ждёт Place ID"
                target_rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("ask_place_id", target_rec), acc)
                return

            if st == "await_place_id":
                if msg == "-":
                    target_rec["state"] = "await_username"
                    target_rec["roblox_username"] = ""
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                m_pid = re.search(r"games/(\d+)", msg) or re.fullmatch(r"(\d{4,15})", msg)
                if not m_pid:
                    await self._send_fp_chat(cid, self._render_tpl("invalid_place_id", target_rec), acc)
                    return
                target_rec["place_id"] = int(m_pid.group(1))
                target_rec["state"] = "await_confirm"
                target_rec["rbx_status"] = "Ждёт подтверждения"
                target_rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", target_rec), acc)
                return

            if st in ("await_confirm", "await_fix"):
                if msg == "-":
                    target_rec["state"] = "await_username"
                    target_rec["roblox_username"] = ""
                    target_rec["place_id"] = 0
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                if msg == "+":
                    res = await self.force_order(oid)
                    if res.get("ok"):
                        await self._send_fp_chat(cid, self._render_tpl("order_accepted", target_rec), acc)
                    else:
                        err_low = str(res.get("res") or "").lower()
                        if "regional" in err_low:
                            tpl_k = "regional_pricing"
                        elif "pass" in err_low or "not found" in err_low:
                            tpl_k = "gamepass_not_found"
                        elif "user" in err_low or "owner" in err_low:
                            tpl_k = "user_not_found"
                        elif "balance" in err_low or "insufficient" in err_low:
                            tpl_k = "owner_called"
                        else:
                            tpl_k = "gamepass_not_found"
                        await self._send_fp_chat(cid, self._render_tpl(tpl_k, target_rec), acc)
                    return
                await self._send_fp_chat(cid, self._render_tpl("confirm_hint", target_rec), acc)

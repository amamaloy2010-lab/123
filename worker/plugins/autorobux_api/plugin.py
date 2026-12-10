"""FunPay Target Worker Plugin: AutoRobux API (RBXCRATE GamePass delivery)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import time
from typing import Any

import httpx

from app.core.plugin_base import BasePlugin

RBXCRATE_BASE = "https://rbxcrate.com"
DATA_DIR = Path(os.environ.get("AUTOROBUX_DATA_DIR") or (Path(__file__).resolve().parent.parent.parent / "data" / "autorobux_api"))
# Каталог с «затравкой» данных, которая коммитится в репозиторий.
# На Render диск эфемерный: после редеплоя DATA_DIR пуст, поэтому заказы читаем отсюда.
SEED_DIR = Path(__file__).resolve().parent / "data"
CONFIG_PATH = DATA_DIR / "config.json"
ORDERS_PATH = DATA_DIR / "orders.json"
LOGS_PATH = DATA_DIR / "logs.json"
SEED_ORDERS_PATH = SEED_DIR / "orders.json"

DEFAULT_TEMPLATES = {
    "ask_start_cmd": (
        "💎 Заказ #{order_id} на {ordered_robux} Robux принят!\n"
        "ℹ️ Режим выдачи: {calc_mode_label}\n\n"
        "📋 Что нужно сделать для успешной выдачи:\n"
        "1️⃣ Создайте GamePass ровно на {provider_robux} R$ (вам придёт {ordered_robux} R$) и отключите Regional Pricing.\n"
        "2️⃣ Сделайте ваш плейс (игру) публичным (Public).\n"
        "3️⃣ Подготовьте ссылку именно на страницу игры (плейс) вида https://www.roblox.com/games/1234567890/ (НЕ ссылку на сам GamePass!).\n\n"
        "▶️ Когда будете готовы, напишите команду: !выдать\n\n"
        "📌 Команды: !выдать — начать выдачу | !гайд — подробная инструкция | !режим — как считается комиссия"
    ),
    "ask_username": (
        "💎 Заказ #{order_id} на {ordered_robux} Robux принят!\n"
        "ℹ️ Режим выдачи: {calc_mode_label}\n"
        "🎫 Нужный GamePass: ровно {provider_robux} R$ (вам придёт {ordered_robux} R$), плейс должен быть Public.\n\n"
        "1️⃣ Отправьте ваш Roblox username (никнейм, например: Builderman).\n\n"
        "📌 Команды: !гайд — как создать игру и GamePass | !режим — как считается комиссия"
    ),
    "continue_order": (
        "💎 Заказ #{order_id} на {ordered_robux} Robux в работе.\n"
        "{next_step_hint}\n\n"
        "📌 Команды: !гайд | !режим | !старт — показать это сообщение заново"
    ),
    "continue_default_hint": (
        "ℹ️ Продолжаем оформление — просто ответьте на сообщение выше, "
        "или отправьте !старт, чтобы получить инструкцию заново."
    ),
    "continue_need_username": "1️⃣ Отправьте ваш Roblox username (никнейм, например: Builderman).",
    "continue_need_place_id": (
        "2️⃣ Отправьте Place ID игры или ссылку вида https://www.roblox.com/games/1234567890/ "
        "(ник: {roblox_username})."
    ),
    "continue_need_confirm": (
        "📋 Данные приняты (ник {roblox_username}, Place ID {place_id}). "
        "Напишите + для запуска выдачи или - чтобы заполнить заново."
    ),
    "continue_await_fix": "⚠️ Нужно поправить данные заказа. Отправьте - чтобы ввести ник заново или + чтобы повторить отправку.",
    "continue_in_progress": (
        "⏳ Заказ #{order_id} в работе, ожидайте! Напишем вам, как только будут переданы робуксы."
    ),
    "continue_completed": "✅ Заказ #{order_id} уже выполнен. Если нужен новый заказ — просто оформите его на FunPay.",
    "no_active_order": (
        "ℹ️ У вас нет активного заказа в работе.\n\n"
        "Если вы только что оплатили лот — подождите пару секунд, заказ подхватится автоматически.\n"
        "Если вы хотите сделать заказ — оформите его на FunPay, и я сразу напишу инструкцию.\n\n"
        "📌 Команды: !гайд — как создать игру и GamePass | !режим — как считается комиссия"
    ),
    "invalid_username": (
        "⚠️ Не удалось распознать Roblox username. Используйте 3–20 латинских букв, цифр или _."
    ),
    "ask_place_id": (
        "✅ Ник принят: {roblox_username}.\n\n"
        "2️⃣ Отправьте ссылку ИМЕННО на вашу публичную игру (плейс) вида https://www.roblox.com/games/1234567890/ "
        "(НЕ на сам GamePass!) — внутри должен быть пасс на {provider_robux} R$.\n"
        "(Чтобы изменить ник — отправьте -)"
    ),
    "invalid_place_id": (
        "⚠️ Не удалось распознать Place ID. Отправьте только число или ссылку на игру Roblox (или - для сброса)."
    ),
    "confirm_data": (
        "3️⃣ Проверьте данные заказа #{order_id}:\n\n"
        "👤 Roblox: {roblox_username}\n"
        "🎮 Place ID: {place_id}\n"
        "💎 К выдаче: {provider_robux} Robux\n\n"
        "Напишите +, чтобы подтвердить, или -, чтобы заполнить заново."
    ),
    "confirm_hint": (
        "ℹ️ Для запуска выдачи по заказу #{order_id} отправьте +."
    ),
    "order_accepted": (
        "⏳ Данные подтверждены. Заказ #{order_id} в работе, ожидайте! "
        "Напишем вам, как только будут переданы робуксы."
    ),
    "order_in_progress": (
        "⏳ Заказ #{order_id} уже в очереди на выдачу ({roblox_username}, {provider_robux} R$). Ожидайте завершения."
    ),
    "order_completed": (
        "✅ Заказ #{order_id} выполнен! Пожалуйста, подтвердите выполнение заказа на FunPay."
    ),
    "gamepass_not_found": (
        "⚠️ Game Pass ровно на {provider_robux} Robux не найден в игре {place_id}. "
        "Создайте пасс за эту цену, отключите Regional Pricing и отправьте + (или - для сброса)."
    ),
    "regional_pricing": (
        "⚠️ Не удалось обработать Game Pass из-за региональных цен (Regional Pricing). "
        "Отключите Regional Pricing, подождите 1–2 минуты и отправьте +."
    ),
    "user_not_found": (
        "⚠️ Игрок {roblox_username} не найден или владелец Game Pass не совпадает. Отправьте - чтобы ввести ник заново."
    ),
    "owner_called": (
        "⏳ Заказ #{order_id} поставлен в ручную обработку — мы уже позвали продавца в этот чат!"
    ),
    "rate_too_high": (
        "⏳ Заказ #{order_id} встал в очередь на проверку. Скоро запустим выдачу!"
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
    "paused_to_cmd": (
        "⏸ Похоже, вы сейчас общаетесь в чате. Автовыдача по заказу #{order_id} приостановлена, чтобы не мешать.\n"
        "Когда будете готовы продолжить — напишите команду: !выдать"
    ),
    "robux_changed": (
        "✏️ Продавец изменил количество выдачи по заказу #{order_id}:\n"
        "🎫 Создайте GamePass ровно на: {provider_robux} R$ (вам придёт {ordered_robux} R$)\n"
        "🌍 Убедитесь, что плейс публичный (Public), и подготовьте ссылку именно на игру.\n\n"
        "▶️ Напишите команду !выдать, чтобы встать на выдачу товара!"
    ),
}

DEFAULT_CONFIG = {
    "enabled": False,
    "require_start_command": True,
    "api_key": "",
    "delivery_method": "gamepass",
    "is_pre_order": True,
    "check_ownership": False,
    "max_rate_usd": 0.0,
    "min_balance_usd": 4.0,
    "auto_disable_lots": True,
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
    "chat_scan_limit": 5,
    "resume_cooldown": 90,
    "opener_repeat_limit": 1,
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
        self._greet_attempt: dict[str, float] = {}
        self._greet_count: dict[str, int] = {}
        self._resume_task: asyncio.Task[None] | None = None
        self._resume_checked: dict[str, float] = {}
        self._load_all()

    def _load_json(self, path: Path, default: Any) -> Any:
        try:
            if path.is_file():
                # utf-8-sig — чтобы корректно читать файлы с BOM (PowerShell пишет BOM)
                return json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
        return default

    def _save_json(self, path: Path, data: Any) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            # На Render каталог может быть read-only — не роняем плагин из-за этого
            print(f"[AutoRobux API] Не удалось сохранить {path.name}: {exc}")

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
        seeded = False
        if not raw_orders and SEED_ORDERS_PATH.is_file():
            # После редеплоя на Render DATA_DIR пуст — восстанавливаем заказы из бандла
            raw_orders = self._load_json(SEED_ORDERS_PATH, {})
            seeded = bool(raw_orders)
        self.orders = raw_orders if isinstance(raw_orders, dict) else {}
        raw_logs = self._load_json(LOGS_PATH, [])
        self.logs = raw_logs if isinstance(raw_logs, list) else []
        if seeded:
            try:
                self._save_json(ORDERS_PATH, self.orders)
            except Exception:
                pass
            self._add_log(f"Восстановлено заказов из бандла: {len(self.orders)}")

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
        if self._resume_task is None or self._resume_task.done():
            self._resume_task = asyncio.create_task(self._resume_loop())
        await self.log("AutoRobux API запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин остановлен")
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
        if self._resume_task and not self._resume_task.done():
            self._resume_task.cancel()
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

    async def _resume_loop(self) -> None:
        """Подхватывает «зависшие» заказы: приветствие не ушло, покупатель молчит и т.п."""
        await asyncio.sleep(8)
        while self.config.get("enabled"):
            try:
                await asyncio.sleep(max(15, int(self.config.get("poll_interval") or 20)))
                if self._account_auth.get("golden_key"):
                    await self.resume_stale_orders()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка автовосстановления заказов: {exc}", "ERROR")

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
        if not force and (now - float(self._market_cache.get("ts") or 0)) < 15 and self._market_cache.get("ok"):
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
        min_bal = float(self.config.get("min_balance_usd") or 4.0)
        if (
            bal_val is not None
            and self.config.get("auto_disable_lots", True)
            and float(bal_val) < min_bal
            and (now - getattr(self, "_last_low_bal_check", 0.0)) > 300.0
        ):
            self._last_low_bal_check = now
            asyncio.create_task(self._disable_gamepass_lots(float(bal_val), min_bal))
        return self._market_cache

    async def _disable_gamepass_lots(self, bal_val: float, min_bal: float) -> None:
        gk = self._account_auth.get("golden_key")
        ua = self._account_auth.get("user_agent") or ""
        if not gk:
            return
        try:
            from app.routers.funpay import fetch_funpay_profile_sync  # noqa: PLC0415
            from app.routers.lots import _update_lot_sync  # noqa: PLC0415

            profile = await asyncio.to_thread(fetch_funpay_profile_sync, gk, ua)
            disabled = 0
            for lot in profile.get("lots") or []:
                if not lot.get("active", True):
                    continue
                title = str(lot.get("title") or "").lower()
                if any(k in title for k in ("gamepass", "геймпасс", "robux", "робукс")):
                    try:
                        await asyncio.to_thread(_update_lot_sync, gk, ua, int(lot["id"]), False, None)
                        disabled += 1
                    except Exception:
                        pass
            if disabled > 0:
                self._add_log(
                    f"⚠️ Баланс RBXCRATE (${bal_val:.2f}) ниже ${min_bal:.2f} — отключено лотов: {disabled}",
                    "WARN",
                )
        except Exception as exc:
            self._add_log(f"Ошибка автоотключения лотов при низком балансе: {exc}", "ERROR")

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
            "build": {
                "plugin_version": self.version,
                "has_resume": hasattr(self, "resume_stale_orders"),
                "data_dir": str(DATA_DIR),
                "seeded_orders": SEED_ORDERS_PATH.is_file(),
            },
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
                    self._add_log(f"Заказ #{oid} выполнен ({rec['provider_robux']} R$)")
                    if not rec.get("buyer_chat_id") and rec.get("buyer_username"):
                        cid = await self._resolve_chat_id(str(rec["buyer_username"]))
                        if cid:
                            rec["buyer_chat_id"] = cid
                            self._save_json(ORDERS_PATH, self.orders)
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

    def pause_order(self, oid: str, paused: bool = True) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        rec["paused"] = bool(paused)
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(
            f"Заказ #{oid}: автовыдача {'приостановлена' if rec['paused'] else 'возобновлена'}",
            "WARN" if rec["paused"] else "INFO",
        )
        return {"ok": True, "paused": rec["paused"], "order": rec}

    async def reset_order(self, oid: str, account: dict[str, Any] | None = None) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        init_state = "await_start_cmd" if self.config.get("require_start_command", True) else "await_username"
        init_rbx = "Ждёт !выдать" if self.config.get("require_start_command", True) else "Ждёт имя Roblox"
        rec["roblox_username"] = ""
        rec["place_id"] = 0
        rec["last_error"] = ""
        rec["paused"] = False
        rec["hint_sent_for_state"] = ""
        rec["greeted"] = False
        rec["state"] = init_state
        rec["rbx_status"] = init_rbx
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(f"Заказ #{oid}: выдача сброшена и начата заново")
        sent = await self.send_opener(oid, account=account, force=True)
        return {"ok": True, "sent": sent, "order": rec}

    async def update_order_robux(
        self,
        oid: str,
        ordered_robux: int | None = None,
        provider_robux: int | None = None,
        account: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        if ordered_robux is not None and int(ordered_robux) > 0:
            rec["ordered_robux"] = int(ordered_robux)
        if provider_robux is not None and int(provider_robux) > 0:
            rec["provider_robux"] = int(provider_robux)
        else:
            mode = str(self.config.get("calc_mode", "after_fee"))
            pct = float(self.config.get("calc_percent") or 0.0)
            rec["provider_robux"] = self._calc_provider_robux(int(rec.get("ordered_robux") or 1), mode, pct)

        rec["roblox_username"] = ""
        rec["place_id"] = 0
        rec["last_error"] = ""
        rec["paused"] = False
        rec["hint_sent_for_state"] = ""
        rec["greeted"] = True
        rec["state"] = "await_start_cmd" if self.config.get("require_start_command", True) else "await_username"
        rec["rbx_status"] = "Ждёт !выдать" if rec["state"] == "await_start_cmd" else "Ждёт имя Roblox"
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(
            f"Заказ #{oid}: изменено количество R$ ({rec['ordered_robux']} → {rec['provider_robux']})"
        )

        cid = int(rec.get("buyer_chat_id") or 0)
        if not cid and rec.get("buyer_username"):
            cid = await self._resolve_chat_id(str(rec["buyer_username"]), account)
            if cid:
                rec["buyer_chat_id"] = cid
                self._save_json(ORDERS_PATH, self.orders)
        if cid:
            await self._send_fp_chat(cid, self._render_tpl("robux_changed", rec), account)
        return {"ok": True, "notified": bool(cid), "order": rec}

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
        # Заменяем устаревшие дефолтные тексты с упоминанием поставщика на нейтральные
        low_raw = raw.lower()
        if any(w in low_raw for w in ("rbxcrate", "у поставщика", "курс поставщика", "передан поставщику")):
            raw = str(DEFAULT_TEMPLATES.get(key) or raw)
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
        # Extract number (including decimals like 279.38) before [ед.] robux/r$/рб or first number (ignoring "(5 дней)")
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:ед\.?\s*)?(?:robux|rbx|r\$|робукс\w*|рб)", text)
        if not m:
            cleaned = re.sub(r"\d+\s*(?:дн\w*|day\w*|час\w*|ч\.)", " ", text)
            m = re.search(r"(\d+(?:[.,]\d+)?)", cleaned)
        if not m:
            return int(self.config.get("fallback_unit_robux") or 0)
        raw_num = float(m.group(1).replace(",", "."))
        # Multiply by amount if present like ", 2 шт" (not "18 ед.")
        m_amt = re.search(r"(\d+)\s*шт\.?", text)
        if m_amt:
            raw_num *= int(m_amt.group(1))
        val = int(round(raw_num))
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

    async def _send_no_active_order(self, cid: int, acc: dict[str, Any] | None = None) -> None:
        now = time.time()
        cd_map = getattr(self, "_no_order_cd", None)
        if cd_map is None:
            cd_map = {}
            self._no_order_cd = cd_map
        if now - cd_map.get(cid, 0.0) < 600.0:
            return
        cd_map[cid] = now
        await self._send_fp_chat(cid, self._render_tpl("no_active_order"), acc)

    async def _resolve_chat_id(self, buyer_username: str, account: dict[str, Any] | None = None) -> int:
        if not buyer_username:
            return 0
        gk = (account or {}).get("golden_key") or self._account_auth.get("golden_key")
        ua = (account or {}).get("user_agent") or self._account_auth.get("user_agent")
        if not gk:
            return 0
        target = buyer_username.strip().lower()
        try:
            from app.routers.chats import _sync_chats_from_funpay  # noqa: PLC0415

            chats = await asyncio.to_thread(_sync_chats_from_funpay, gk, ua)
            for ch in chats or []:
                if str(ch.get("name") or "").strip().lower() == target and ch.get("chat_id"):
                    return int(ch["chat_id"])
        except Exception:
            pass
        try:
            from app.routers.funpay import _fetch_chats_sync  # noqa: PLC0415

            chats = await asyncio.to_thread(_fetch_chats_sync, gk, ua)
            for ch in chats or []:
                if str(ch.get("name") or "").strip().lower() == target and ch.get("chat_id"):
                    return int(ch["chat_id"])
        except Exception:
            pass
        return 0

    @staticmethod
    def _is_noise_message(msg: str, bot_name: str = "") -> bool:
        """Отсекает системные уведомления FunPay и наши же сообщения."""
        low = (msg or "").strip().lower()
        if not low:
            return True
        if bot_name and low == bot_name.strip().lower():
            return True
        noise = (
            "оплатил заказ",
            "вернул деньги",
            "подтвердил успешное выполнение",
            "не забудьте потом нажать",
            "подтвердить получение валюты",
            "оставил отзыв",
            "не удалось распознать",
            "отправьте ваш roblox username",
            "укажите place id",
            "проверьте данные заказа",
            "заказ #",
            "команды:",
            "режим выдачи",
            "ник принят",
            "данные приняты",
            "выдано:",
            "ожидайте",
            "gamepass",
            "game pass",
            "готов к принятию",
        )
        return any(x in low for x in noise)

    async def _recent_messages(
        self, chat_id: int, account: dict[str, Any] | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        gk = (account or {}).get("golden_key") or self._account_auth.get("golden_key")
        ua = (account or {}).get("user_agent") or self._account_auth.get("user_agent")
        if not gk or not chat_id:
            return []
        try:
            from app.routers.chats import _fetch_chat_history_sync  # noqa: PLC0415

            if time.time() < getattr(self, "_chat_429_until", 0.0):
                return []
            await asyncio.sleep(1.2)
            msgs = await asyncio.to_thread(_fetch_chat_history_sync, gk, ua, int(chat_id))
        except Exception as exc:
            if "429" in str(exc):
                self._chat_429_until = time.time() + 30.0
            self._add_log(f"Не удалось прочитать чат #{chat_id}: {exc}", "WARN")
            return []
        return [m for m in (msgs or []) if isinstance(m, dict)][-max(1, limit):]

    async def _was_opener_sent(
        self, rec: dict[str, Any], bot_name: str, account: dict[str, Any] | None = None
    ) -> bool:
        """Проверяет по истории чата, уходило ли уже приветствие по этому заказу."""
        cid = int(rec.get("buyer_chat_id") or 0)
        if not cid:
            return False
        oid = str(rec.get("order_id") or "").lower()
        for m in await self._recent_messages(cid, account):
            text = str(m.get("text") or m.get("last_message") or "").lower()
            if not text:
                continue
            if oid and oid in text:
                return True
            if "принят" in text and "robux" in text:
                return True
            if "отправьте ваш roblox username" in text:
                return True
        return False

    def _can_retry_opener(self, oid: str) -> bool:
        cd = max(30, int(self.config.get("resume_cooldown") or 90))
        limit = max(1, int(self.config.get("opener_repeat_limit") or 1))
        if self._greet_count.get(oid, 0) >= limit:
            return False
        return (time.time() - self._greet_attempt.get(oid, 0.0)) >= cd

    def _mark_opener_attempt(self, oid: str) -> None:
        self._greet_attempt[oid] = time.time()
        self._greet_count[oid] = self._greet_count.get(oid, 0) + 1

    async def send_opener(self, oid: str, account: dict[str, Any] | None = None, force: bool = False) -> bool:
        """Гарантированно отправляет покупателю стартовое сообщение по заказу."""
        rec = self.orders.get(oid)
        if not rec or rec.get("state") == "cancelled":
            return False
        if not rec.get("greeted"):
            # Приветствие не ушло — сначала пробуем штатный путь (он сам подтянет данные заказа)
            await self._ensure_order_record(
                {"order_id": oid, "status": rec.get("fp_status") or "PAID"},
                account or {},
                notify_buyer=True,
            )
            rec = self.orders.get(oid) or rec
            if rec.get("greeted"):
                return True
        cid = int(rec.get("buyer_chat_id") or 0)
        if not cid and rec.get("buyer_username"):
            cid = await self._resolve_chat_id(str(rec["buyer_username"]), account)
            if cid:
                rec["buyer_chat_id"] = cid
                self._save_json(ORDERS_PATH, self.orders)
        if not cid:
            self._add_log(
                f"Заказ #{oid}: не удалось найти чат покупателя {rec.get('buyer_username')}", "WARN"
            )
            return False
        bot_name = str((account or {}).get("username") or self._account_auth.get("username") or "")
        if not force and await self._was_opener_sent(rec, bot_name, account):
            rec["greeted"] = True
            self._save_json(ORDERS_PATH, self.orders)
            return False
        self._mark_opener_attempt(oid)
        tpl_key = "ask_start_cmd" if rec.get("state") == "await_start_cmd" else "ask_username"
        await self._send_fp_chat(cid, self._render_tpl(tpl_key, rec), account)
        rec["greeted"] = True
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(f"Заказ #{oid}: покупателю отправлено стартовое сообщение")
        return True

    async def _ensure_order_record(
        self, o: dict[str, Any], acc: dict[str, Any], notify_buyer: bool = False
    ) -> dict[str, Any] | None:
        oid = str(o.get("order_id") or "").strip()
        if not oid:
            return None
        # Вызов со «сжатым» статусом из send_opener — деталей заказа нет, только ID
        is_probe = not o.get("description") and not o.get("buyer") and len(o.keys()) <= 2
        fp_status = str(o.get("status") or "").upper()
        is_fp_refund = "REFUND" in fp_status
        is_fp_closed = any(x in fp_status for x in ("CLOSED", "COMPLET", "DONE"))

        existing = self.orders.get(oid)
        if existing is not None:
            existing["fp_status"] = fp_status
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
                    tpl_key = "ask_start_cmd" if existing.get("state") == "await_start_cmd" else "ask_username"
                    await self._send_fp_chat(cid, self._render_tpl(tpl_key, existing), acc)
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
        init_state = "await_start_cmd" if self.config.get("require_start_command", True) else "await_username"
        init_rbx = "Ждёт !выдать" if self.config.get("require_start_command", True) else "Ждёт имя Roblox"
        rec = {
            "order_id": oid,
            "buyer_username": str(o.get("buyer") or ""),
            "buyer_chat_id": int(o.get("buyer_chat_id") or 0),
            "account_label": str(acc.get("username") or "FunPay"),
            "ordered_robux": ordered,
            "provider_robux": prov,
            "roblox_username": "",
            "place_id": 0,
            "state": "completed" if is_fp_closed else init_state,
            "rbx_status": "Выдан на FunPay" if is_fp_closed else init_rbx,
            "last_error": "",
            "greeted": False,
            "fp_status": fp_status,
            "created_at": int(time.time()),
            "updated_at": int(time.time()),
            "updated_label": str(o.get("date") or datetime.now().strftime("%d.%m, %H:%M")),
        }
        # Check if already registered in RBXCRATE
        if self.config.get("api_key") and not is_probe:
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
        if notify_buyer and rec["state"] in ("await_username", "await_start_cmd"):
            if not rec["buyer_chat_id"] and rec.get("buyer_username"):
                rec["buyer_chat_id"] = await self._resolve_chat_id(rec["buyer_username"], acc)
            if rec["buyer_chat_id"]:
                rec["greeted"] = True
                self._save_json(ORDERS_PATH, self.orders)
                tpl_key = "ask_start_cmd" if rec["state"] == "await_start_cmd" else "ask_username"
                await self._send_fp_chat(rec["buyer_chat_id"], self._render_tpl(tpl_key, rec), acc)
        return rec

    def _next_step_key(self, rec: dict[str, Any]) -> str:
        st = str(rec.get("state") or "")
        if st == "await_username":
            return "continue_need_username"
        if st == "await_place_id":
            return "continue_need_place_id"
        if st == "await_confirm":
            return "continue_need_confirm"
        if st == "await_fix":
            return "continue_await_fix"
        if st == "processing":
            return "continue_in_progress"
        if st == "completed":
            return "continue_completed"
        return "continue_default_hint"

    def _render_continue(self, rec: dict[str, Any]) -> str:
        hint = self._render_tpl(self._next_step_key(rec), rec).strip()
        if not hint:
            hint = self._render_tpl("continue_default_hint", rec)
        return self._render_tpl("continue_order", rec).replace("{next_step_hint}", hint)

    async def _handle_resume_message(
        self,
        cid: int,
        msg: str,
        rec: dict[str, Any] | None,
        account: dict[str, Any] | None = None,
    ) -> None:
        """Сообщение покупателя без активного шага — молчим, если нет активного заказа."""
        if rec is None or rec.get("paused") or rec.get("state") in ("completed", "cancelled", "await_start_cmd"):
            return
        st = str(rec.get("state") or "")
        low = msg.strip().lower()
        uname = msg.lstrip("@").strip()
        rec["buyer_chat_id"] = cid
        if st == "await_username" and re.fullmatch(r"[A-Za-z0-9_]{3,20}", uname):
            rec["roblox_username"] = uname
            rec["state"] = "await_place_id"
            rec["rbx_status"] = "Ждёт Place ID"
            rec["updated_at"] = int(time.time())
            self._save_json(ORDERS_PATH, self.orders)
            await self._send_fp_chat(cid, self._render_tpl("ask_place_id", rec), account)
            return
        if st == "await_place_id":
            m_pid = re.search(r"games/(\d+)", msg) or re.fullmatch(r"(\d{4,15})", msg)
            if m_pid:
                rec["place_id"] = int(m_pid.group(1))
                rec["state"] = "await_confirm"
                rec["rbx_status"] = "Ждёт подтверждения"
                rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", rec), account)
                return
        if st in ("await_confirm", "await_fix") and low == "+":
            res = await self.force_order(str(rec.get("order_id")))
            if res.get("ok"):
                await self._send_fp_chat(cid, self._render_tpl("order_accepted", rec), account)
            else:
                await self._send_fp_chat(cid, self._render_tpl("gamepass_not_found", rec), account)
            return
        if st in ("await_confirm", "await_fix") and low == "-":
            rec["state"] = "await_username"
            rec["roblox_username"] = ""
            rec["place_id"] = 0
            self._save_json(ORDERS_PATH, self.orders)
            await self._send_fp_chat(cid, self._render_tpl("ask_username", rec), account)
            return
        self._save_json(ORDERS_PATH, self.orders)
        await self._send_fp_chat(cid, self._render_continue(rec), account)

    async def resume_stale_orders(self) -> int:
        """Досылает стартовые сообщения по заказам, где бот промолчал (например, был выключен)."""
        if not self.config.get("enabled"):
            return 0
        acc = dict(self._account_auth)
        if not acc.get("golden_key"):
            return 0
        active_states = ("await_start_cmd", "await_username", "await_place_id", "await_confirm", "await_fix")
        bot_name = str(acc.get("username") or "")
        sent = 0
        for oid, rec in list(self.orders.items()):
            try:
                if rec.get("paused") or rec.get("greeted") or rec.get("state") not in active_states:
                    continue
                cid = int(rec.get("buyer_chat_id") or 0)
                if not cid:
                    cid = await self._resolve_chat_id(str(rec.get("buyer_username") or ""), acc)
                    if cid:
                        rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                if not cid:
                    continue
                if await self._was_opener_sent(rec, bot_name, acc):
                    if not rec.get("greeted"):
                        rec["greeted"] = True
                        rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                    continue
                if not self._can_retry_opener(oid):
                    continue
                if await self.send_opener(oid, acc):
                    sent += 1
            except Exception as exc:
                self._add_log(f"Заказ #{oid}: ошибка автовосстановления ({exc})", "WARN")
        if sent:
            self._add_log(f"Автовосстановление: отправлено стартовых сообщений — {sent}")
        return sent

    async def on_event(self, data: dict[str, Any]) -> None:
        if not self.config.get("enabled"):
            return
        acc = data.get("account") or {}
        if acc.get("golden_key"):
            self._account_auth = {"golden_key": acc["golden_key"], "user_agent": acc.get("user_agent", "")}

        etype = data.get("type")
        if etype == "sync_paid_orders":
            orders = data.get("orders") or []
            for o in orders:
                await self._ensure_order_record(o, acc, notify_buyer=True)
            if acc.get("golden_key"):
                self._account_auth = {
                    "golden_key": acc["golden_key"],
                    "user_agent": acc.get("user_agent", ""),
                    "username": acc.get("username", ""),
                }
            await self.resume_stale_orders()
            return

        if etype == "new_order":
            o = data.get("order") or {}
            await self._ensure_order_record(o, acc, notify_buyer=True)
            return

        if etype == "new_message":
            ch = data.get("chat") or {}
            cid = int(ch.get("chat_id") or 0)
            msg = str(ch.get("last_message") or "").strip()
            msg_id = str(ch.get("msg_id") or "").strip()
            if not cid or not msg:
                return
            if msg_id:
                seen_ids = getattr(self, "_seen_msg_ids", None)
                if seen_ids is None:
                    seen_ids = set()
                    self._seen_msg_ids = seen_ids
                dedup_key = f"{cid}:{msg_id}"
                if dedup_key in seen_ids:
                    return
                seen_ids.add(dedup_key)
                if len(seen_ids) > 2000:
                    seen_ids.clear()
            low = msg.lower().strip()
            bot_name = str(acc.get("username") or "")
            if self._is_noise_message(msg, bot_name):
                return
            if low == "!гайд":
                await self._send_fp_chat(cid, self._render_tpl("cmd_guide"), acc)
                return
            if low == "!режим":
                await self._send_fp_chat(cid, self._render_tpl("cmd_mode"), acc)
                return

            # Ищем заказ этого покупателя: сначала активный, потом любой последний
            target_rec = None
            last_rec = None
            buyer_name = str(ch.get("name") or "").lower()
            for rec in sorted(self.orders.values(), key=lambda x: x.get("created_at", 0), reverse=True):
                same_buyer = (rec.get("buyer_chat_id") and int(rec["buyer_chat_id"]) == cid) or (
                    buyer_name and str(rec.get("buyer_username") or "").lower() == buyer_name
                )
                if not same_buyer:
                    continue
                if last_rec is None:
                    last_rec = rec
                if rec.get("state") in (
                    "await_start_cmd",
                    "await_username",
                    "await_place_id",
                    "await_confirm",
                    "await_fix",
                    "processing",
                ):
                    target_rec = rec
                    break

            if target_rec and target_rec.get("paused"):
                return

            if low in ("!выдать", "!выдача", "!старт", "!start"):
                if target_rec and target_rec.get("state") == "await_start_cmd":
                    target_rec["state"] = "await_username"
                    target_rec["rbx_status"] = "Ждёт имя Roblox"
                    target_rec["buyer_chat_id"] = cid
                    target_rec["updated_at"] = int(time.time())
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                elif target_rec:
                    target_rec["buyer_chat_id"] = cid
                    self._save_json(ORDERS_PATH, self.orders)
                    msg_txt = (
                        self._render_tpl("continue_in_progress", target_rec)
                        if target_rec.get("state") == "processing"
                        else self._render_continue(target_rec)
                    )
                    await self._send_fp_chat(cid, msg_txt, acc)
                elif low in ("!старт", "!start"):
                    await self._send_no_active_order(cid, acc)
                return

            if target_rec and target_rec.get("state") == "await_start_cmd":
                # Пока покупатель не написал !выдать — бот молчит, чтобы не мешать общению
                return

            if not target_rec:
                # Активного шага нет — не молчим, а продолжаем диалог
                if buyer_name.startswith("funpay") or buyer_name in ("funpay", "support"):
                    return
                await self._handle_resume_message(cid, msg, last_rec, acc)
                return

            oid = target_rec["order_id"]
            st = target_rec["state"]
            target_rec["buyer_chat_id"] = cid

            if msg == "[Изображение]":
                return

            async def _send_hint_once(tpl_k: str) -> None:
                if target_rec.get("hint_sent_for_state") == st:
                    target_rec["state"] = "await_start_cmd"
                    target_rec["rbx_status"] = "Ждёт !выдать"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["updated_at"] = int(time.time())
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("paused_to_cmd", target_rec), acc)
                    return
                target_rec["hint_sent_for_state"] = st
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl(tpl_k, target_rec), acc)

            if st == "await_username":
                uname = msg.lstrip("@").strip()
                if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", uname):
                    if not target_rec.get("greeted"):
                        target_rec["greeted"] = True
                        target_rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                        await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                        return
                    await _send_hint_once("invalid_username")
                    return
                target_rec["roblox_username"] = uname
                target_rec["buyer_chat_id"] = cid
                target_rec["state"] = "await_place_id"
                target_rec["hint_sent_for_state"] = ""
                target_rec["rbx_status"] = "Ждёт Place ID"
                target_rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("ask_place_id", target_rec), acc)
                return

            if st == "await_place_id":
                if msg == "-":
                    target_rec["state"] = "await_username"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["roblox_username"] = ""
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                m_pid = re.search(r"games/(\d+)", msg) or re.fullmatch(r"(\d{4,15})", msg)
                if not m_pid:
                    await _send_hint_once("invalid_place_id")
                    return
                target_rec["place_id"] = int(m_pid.group(1))
                target_rec["state"] = "await_confirm"
                target_rec["hint_sent_for_state"] = ""
                target_rec["rbx_status"] = "Ждёт подтверждения"
                target_rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", target_rec), acc)
                return

            if st in ("await_confirm", "await_fix"):
                if msg == "-":
                    target_rec["state"] = "await_username"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["roblox_username"] = ""
                    target_rec["place_id"] = 0
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                if msg == "+":
                    target_rec["hint_sent_for_state"] = ""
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
                        elif "rate" in err_low or "price" in err_low or "limit" in err_low:
                            tpl_k = "rate_too_high"
                        else:
                            tpl_k = "gamepass_not_found"
                        await self._send_fp_chat(cid, self._render_tpl(tpl_k, target_rec), acc)
                    return
                await _send_hint_once("confirm_hint")
                return

            # Заказ уже в работе — не спамим, отвечаем максимум 1 раз
            if target_rec.get("hint_sent_for_state") != st:
                target_rec["hint_sent_for_state"] = st
                self._save_json(ORDERS_PATH, self.orders)
                tpl_done = "continue_in_progress" if st == "processing" else "continue_default_hint"
                await self._send_fp_chat(cid, self._render_tpl(tpl_done, target_rec), acc)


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
        "3️⃣ Подготовьте ОДНУ из трёх ссылок:\n"
        "   • ссылку на игру — https://www.roblox.com/games/1234567890/\n"
        "   • ссылку на GamePass — https://www.roblox.com/game-pass/123456789/\n"
        "   • ссылку из режима разработчика — https://create.roblox.com/dashboard/creations/experiences/123456789/overview\n\n"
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
        "2️⃣ Отправьте одну из трёх ссылок: 🎮 на игру (roblox.com/games/...), "
        "🎫 на GamePass (roblox.com/game-pass/...) или 🛠 из режима разработчика "
        "(create.roblox.com/.../experiences/...) — я сам найду игру и проверю цену "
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
        "2️⃣ Отправьте ОДНУ из трёх ссылок:\n\n"
        "🎮 Ссылку на игру (плейс):\n"
        "https://www.roblox.com/games/1234567890/\n\n"
        "🎫 Или ссылку на GamePass:\n"
        "https://www.roblox.com/game-pass/123456789/\n\n"
        "🛠 Или ссылку из режима разработчика (Studio):\n"
        "https://create.roblox.com/dashboard/creations/experiences/123456789/overview\n\n"
        "💎 GamePass должен стоить ровно {provider_robux} R$.\n"
        "(Чтобы изменить ник — отправьте -)"
    ),
    "invalid_place_id": (
        "⚠️ Не удалось распознать ссылку. Отправьте ОДНУ из трёх:\n"
        "🎮 ссылку на игру (roblox.com/games/...),\n"
        "🎫 ссылку на GamePass (roblox.com/game-pass/...) или\n"
        "🛠 ссылку из режима разработчика (create.roblox.com/.../experiences/...).\n"
        "Чтобы изменить ник — отправьте -."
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
        "5️⃣ Пришлите мне одну из трёх ссылок:\n"
        "   • на игру — https://www.roblox.com/games/1234567890/\n"
        "   • на GamePass — https://www.roblox.com/game-pass/123456789/\n"
        "   • из режима разработчика — https://create.roblox.com/dashboard/creations/experiences/123456789/overview"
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
        "🌍 Убедитесь, что плейс публичный (Public), и подготовьте одну из трёх ссылок (на игру, на GamePass или из режима разработчика).\n\n"
        "▶️ Напишите команду !выдать, чтобы встать на выдачу товара!"
    ),
}

DEFAULT_CONFIG = {
    "enabled": False,
    "user_stopped": False,
    "require_start_command": True,
    "api_key": "",
    "templates_version": 2,
    "merchants": [],  # [{"id": str, "name": str, "rate": float, "api_key": str, "enabled": bool}]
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
    "cleared_order_ids": [],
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
        self._market_cache: dict[str, Any] = {
            "ts": 0.0,
            "ok": False,
            "balance": None,
            "tiers": [],
            "stock": {},
            "merchants_status": {},
        }
        self._poll_task: asyncio.Task[None] | None = None
        self._watch_task: asyncio.Task[None] | None = None
        self._account_auth: dict[str, str] = {}
        self._greet_attempt: dict[str, float] = {}
        self._greet_count: dict[str, int] = {}
        self._resume_task: asyncio.Task[None] | None = None
        self._resume_checked: dict[str, float] = {}
        self._recent_cmd_ts: dict[tuple[int, str], float] = {}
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
        # Миграция шаблонов: при обновлении плагина принудительно обновляем
        # «канареечные» ключи на новые формулировки (приём 4 типов ссылок).
        # Индивидуально отредактированные пользователем тексты других ключей не трогаем.
        # Важно: версию берём из сохранённого raw_cfg, а не из DEFAULT_CONFIG —
        # иначе у свежего пользователя всегда стоит актуальная версия и миграция пропускается.
        try:
            saved_ver = int((raw_cfg if isinstance(raw_cfg, dict) else {}).get("templates_version") or 0)
        except (TypeError, ValueError):
            saved_ver = 0
        cfg["templates_version"] = 2
        if saved_ver < 2:
            _MIGRATE_KEYS = (
                "ask_start_cmd",
                "ask_place_id",
                "invalid_place_id",
                "continue_need_place_id",
                "cmd_guide",
                "robux_changed",
            )
            for k in _MIGRATE_KEYS:
                if k in DEFAULT_TEMPLATES:
                    tpl[k] = DEFAULT_TEMPLATES[k]
            cfg["templates_version"] = 2
        cfg["templates"] = tpl
        self.config = cfg
        raw_orders = self._load_json(ORDERS_PATH, {})
        seeded = False
        if not raw_orders and not ORDERS_PATH.is_file() and SEED_ORDERS_PATH.is_file():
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
        # Персистим конфиг после миграции шаблонов (templates_version -> 2)
        if int(cfg.get("templates_version") or 0) >= 2:
            try:
                self._save_json(CONFIG_PATH, self.config)
            except Exception:
                pass

    def _add_log(self, message: str, level: str = "INFO") -> None:
        lvl_up = level.upper()
        ts = datetime.now().strftime("%d.%m. %H:%M")
        self.logs.insert(0, {"ts": ts, "level": lvl_up, "message": message})
        self.logs = self.logs[:150]
        self._save_json(LOGS_PATH, self.logs)
        if message in ("Плагин запущен", "Плагин остановлен"):
            return
        try:
            loop = asyncio.get_running_loop()
            from app.sockets import emit_log  # noqa: PLC0415

            acc_name = str(self._account_auth.get("username") or "")
            emit_lvl = "error" if lvl_up == "ERROR" else ("warn" if lvl_up == "WARN" else "info")
            loop.create_task(
                emit_log(
                    emit_lvl,
                    message,
                    plugin="AutoRobux API",
                    category="plugins",
                    account=acc_name,
                    dedupe_sec=30.0 if emit_lvl in ("warn", "error") else 3.0,
                )
            )
        except Exception:
            pass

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

    async def _cancel_task(self, attr_name: str) -> None:
        task = getattr(self, attr_name, None)
        setattr(self, attr_name, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False  # снимаем защиту при явном запуске
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин запущен")
        await self._cancel_task("_watch_task")
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = asyncio.create_task(self._poll_loop())
        if self._resume_task is None or self._resume_task.done():
            self._resume_task = asyncio.create_task(self._resume_loop())
        await self.log("AutoRobux API запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True  # защита от авто-возобновления
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин остановлен")
        await self._cancel_task("_poll_task")
        await self._cancel_task("_resume_task")
        await self._cancel_task("_watch_task")
        await self.log("AutoRobux API остановлен")

    def _ensure_processing_watcher(self) -> None:
        """Запускает лёгкий фоновый поллер для ручных заказов, даже если автоответчик выключен."""
        if self._poll_task and not self._poll_task.done():
            return
        wt = getattr(self, "_watch_task", None)
        if wt and not wt.done():
            return
        self._watch_task = asyncio.create_task(self._watch_processing_loop())

    async def _watch_processing_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(max(10, int(self.config.get("poll_interval") or 20)))
                if self._poll_task and not self._poll_task.done():
                    break
                processing_ids = [oid for oid, r in list(self.orders.items()) if r.get("state") == "processing"]
                if not processing_ids or not self._has_any_api_key():
                    break
                for oid in processing_ids:
                    await self.sync_order(oid)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка фоновой сверки ручного заказа: {exc}", "ERROR")

    async def _poll_loop(self) -> None:
        while self.config.get("enabled"):
            try:
                await asyncio.sleep(max(10, int(self.config.get("poll_interval") or 20)))
                if not self._has_any_api_key():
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
        while True:
            try:
                # Самовосстановление: если воркер работает, а плагин «забыл», что включён —
                # поднимаем флаг. Но только если пользователь НЕ остановил его вручную.
                if not self.config.get("enabled") and not self.config.get("user_stopped"):
                    self.config["enabled"] = True
                    self._save_json(CONFIG_PATH, self.config)
                    self._add_log("Плагин автоматически возобновлён (был выключен)", "WARN")
                if self.config.get("user_stopped"):
                    await asyncio.sleep(30)
                    continue
                await asyncio.sleep(max(15, int(self.config.get("poll_interval") or 20)))
                if not self._account_auth.get("golden_key"):
                    continue
                # FunPay недоступен (breaker открыт) — не тратим потоки впустую
                from app.funpay_session import funpay_available  # noqa: PLC0415

                if not funpay_available():
                    continue
                # Жёсткий предел: обход заказов не должен блокировать воркер
                await asyncio.wait_for(self.resume_stale_orders(), timeout=60.0)
            except asyncio.TimeoutError:
                self._add_log("Автовосстановление заказов: превышен лимит 60 с, повтор позже", "WARN")
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка автовосстановления заказов: {exc}", "ERROR")

    def _get_merchants_ladder(
        self, max_rate: float | None = None, enabled_only: bool = True
    ) -> list[dict[str, Any]]:
        """Возвращает список мерчантов по возрастанию курса (или fallback на legacy api_key)."""
        raw_list = self.config.get("merchants") or []
        result: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                continue
            key = str(item.get("api_key") or "").strip()
            if not key:
                continue
            en = bool(item.get("enabled", True))
            if enabled_only and not en:
                continue
            try:
                rate = float(str(item.get("rate") or 0).replace(",", "."))
            except Exception:
                rate = 0.0
            if max_rate is not None and max_rate > 0 and rate > max_rate + 1e-6:
                continue
            mid = str(item.get("id") or f"m_{idx + 1}")
            name = str(item.get("name") or f"Мерчант ${rate:.2f}").strip()
            result.append({
                "id": mid,
                "name": name,
                "rate": rate,
                "api_key": key,
                "enabled": en,
            })
        if result:
            return sorted(result, key=lambda x: float(x.get("rate") or 0.0))
        if raw_list:
            # Список мерчантов задан, но ни один включённый не подошёл (например, из-за потолка max_rate)
            return []
        legacy_key = str(self.config.get("api_key") or "").strip()
        if legacy_key:
            return [{"id": "default", "name": "Основной ключ", "rate": 0.0, "api_key": legacy_key, "enabled": True}]
        return []

    def _has_any_api_key(self) -> bool:
        if str(self.config.get("api_key") or "").strip():
            return True
        return any(
            isinstance(m, dict) and str(m.get("api_key") or "").strip()
            for m in (self.config.get("merchants") or [])
        )

    def _primary_api_key(self) -> str:
        ladder = self._get_merchants_ladder(enabled_only=True)
        if ladder:
            return str(ladder[0]["api_key"])
        all_m = self._get_merchants_ladder(enabled_only=False)
        if all_m:
            return str(all_m[0]["api_key"])
        return str(self.config.get("api_key") or "").strip()

    def _resolve_order_api_key(self, rec: dict[str, Any] | None) -> str:
        if rec and rec.get("merchant_id"):
            mid = str(rec["merchant_id"])
            for m in self.config.get("merchants") or []:
                if isinstance(m, dict) and str(m.get("id") or "") == mid:
                    k = str(m.get("api_key") or "").strip()
                    if k:
                        return k
        return self._primary_api_key()

    @staticmethod
    def _is_buyer_error(err_text: str) -> bool:
        """Отличает ошибки покупателя (пасс/ник/регион) от нехватки стока/лимита курса мерчанта."""
        low = (err_text or "").lower()
        if any(w in low for w in ("stock", "offer", "preorder", "pre-order", "enough robux", "max rate", "maxrate")):
            return False
        if any(w in low for w in ("regional", "owner", "gamepass", "game pass", "place not found", "user not found")):
            return True
        if "rate" in low or "limit" in low or "balance" in low or "insufficient" in low:
            return False
        return "not found" in low

    async def _rbx_request(
        self, method: str, path: str, payload: dict | None = None, api_key: str | None = None
    ) -> tuple[bool, Any]:
        key = (api_key if api_key is not None else self._primary_api_key()).strip()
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

    async def check_merchant_balance(self, merchant_id: str) -> dict[str, Any]:
        """Проверяет баланс конкретного мерчанта и обновляет кэш статусов."""
        target = None
        for m in self.config.get("merchants") or []:
            if isinstance(m, dict) and str(m.get("id") or "") == str(merchant_id):
                target = m
                break
        if not target or not str(target.get("api_key") or "").strip():
            return {"ok": False, "balance": None, "err": "Ключ мерчанта не найден"}
        ok_b, bal = await self._rbx_request("GET", "/api/shared/balance", api_key=str(target["api_key"]))
        bal_val = bal.get("balance") if ok_b and isinstance(bal, dict) else None
        status = {
            "ok": bool(ok_b),
            "balance": bal_val,
            "err": "" if ok_b else str(bal),
        }
        ms = dict(self._market_cache.get("merchants_status") or {})
        ms[str(merchant_id)] = status
        self._market_cache["merchants_status"] = ms
        return status

    async def fetch_rbx_market(self, force: bool = False) -> dict[str, Any]:
        key = self._primary_api_key()
        if not key:
            return {"ok": False, "err": "API-ключ не задан", "balance": None, "tiers": [], "stock": {}, "merchants_status": {}}
        now = time.time()
        if not force and (now - float(self._market_cache.get("ts") or 0)) < 15 and self._market_cache.get("ok"):
            return self._market_cache
        ok_b, bal = await self._rbx_request("GET", "/api/shared/balance", api_key=key)
        ok_d, dstk = await self._rbx_request("GET", "/api/orders/detailed-stock", api_key=key)
        ok_s, stk = await self._rbx_request("GET", "/api/orders/stock", api_key=key)
        if not ok_b and not ok_d and not ok_s:
            return {"ok": False, "err": str(bal or dstk or stk), "balance": None, "tiers": [], "stock": {}, "merchants_status": {}}
        bal_val = bal.get("balance") if ok_b and isinstance(bal, dict) else None
        tiers = sorted(
            [x for x in dstk if isinstance(x, dict) and x.get("rate") is not None],
            key=lambda x: float(x.get("rate") or 0),
        ) if ok_d and isinstance(dstk, list) else []
        stk_val = stk if ok_s and isinstance(stk, dict) else {}

        ms = dict(self._market_cache.get("merchants_status") or {})
        merchants_raw = [m for m in (self.config.get("merchants") or []) if isinstance(m, dict) and m.get("api_key")]
        if force and merchants_raw:
            async def _chk(m_item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
                mid = str(m_item.get("id") or "")
                ok_m, bal_m = await self._rbx_request("GET", "/api/shared/balance", api_key=str(m_item["api_key"]))
                b_val = bal_m.get("balance") if ok_m and isinstance(bal_m, dict) else None
                return mid, {"ok": bool(ok_m), "balance": b_val, "err": "" if ok_m else str(bal_m)}

            checked = await asyncio.gather(*[_chk(m) for m in merchants_raw], return_exceptions=True)
            for item in checked:
                if isinstance(item, tuple):
                    ms[item[0]] = item[1]

        self._market_cache = {
            "ts": now,
            "ok": True,
            "balance": bal_val,
            "tiers": tiers,
            "stock": stk_val,
            "merchants_status": ms,
            "err": "",
        }
        min_bal = float(self.config.get("min_balance_usd") or 4.0)
        if (
            self.config.get("enabled")
            and not self.config.get("user_stopped")
            and bal_val is not None
            and self.config.get("auto_disable_lots", True)
            and float(bal_val) < min_bal
            and (now - getattr(self, "_last_low_bal_check", 0.0)) > 300.0
        ):
            self._last_low_bal_check = now
            asyncio.create_task(self._disable_gamepass_lots(float(bal_val), min_bal))
        return self._market_cache

    async def _disable_gamepass_lots(self, bal_val: float, min_bal: float) -> None:
        if not self.config.get("enabled") or self.config.get("user_stopped"):
            return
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
        safe_merchants = []
        for idx, m in enumerate(self.config.get("merchants") or []):
            if not isinstance(m, dict):
                continue
            mk = str(m.get("api_key") or "").strip()
            try:
                mrate = float(str(m.get("rate") or 0).replace(",", "."))
            except Exception:
                mrate = 0.0
            safe_merchants.append({
                "id": str(m.get("id") or f"m_{idx + 1}"),
                "name": str(m.get("name") or f"Мерчант ${mrate:.2f}"),
                "rate": mrate,
                "enabled": bool(m.get("enabled", True)),
                "has_api_key": bool(mk),
                "api_key_masked": f"{mk[:6]}***" if len(mk) >= 6 else (f"{mk[:3]}***" if mk else ""),
            })
        safe_merchants.sort(key=lambda x: float(x.get("rate") or 0.0))
        safe_cfg["merchants"] = safe_merchants
        safe_cfg["has_any_key"] = self._has_any_api_key()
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
                # Диагностика: почему плагин может не реагировать на заказы
                "enabled": bool(self.config.get("enabled")),
                "poll_loop_alive": bool(self._poll_task and not self._poll_task.done()),
                "resume_loop_alive": bool(self._resume_task and not self._resume_task.done()),
                "has_account_auth": bool(self._account_auth.get("golden_key")),
                "templates_version": self.config.get("templates_version"),
            },
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k == "api_key":
                if isinstance(v, str) and v.strip():
                    self.config["api_key"] = v.strip()
                continue
            if k == "merchants":
                # Обновление списка мерчантов через config сохраняет уже привязанные api_key по id
                if isinstance(v, list):
                    prev_by_id = {
                        str(m.get("id") or ""): m
                        for m in (self.config.get("merchants") or [])
                        if isinstance(m, dict)
                    }
                    merged: list[dict[str, Any]] = []
                    for idx, item in enumerate(v):
                        if not isinstance(item, dict):
                            continue
                        mid = str(item.get("id") or f"m_{int(time.time() * 1000)}_{idx}")
                        new_k = str(item.get("api_key") or "").strip()
                        old_k = str((prev_by_id.get(mid) or {}).get("api_key") or "").strip()
                        eff_k = new_k or old_k
                        if not eff_k:
                            continue
                        try:
                            mrate = round(float(str(item.get("rate") or 0).replace(",", ".")), 4)
                        except Exception:
                            mrate = 0.0
                        merged.append({
                            "id": mid,
                            "name": str(item.get("name") or f"Мерчант ${mrate:.2f}").strip(),
                            "rate": mrate,
                            "api_key": eff_k,
                            "enabled": bool(item.get("enabled", True)),
                        })
                    merged.sort(key=lambda x: float(x.get("rate") or 0.0))
                    self.config["merchants"] = merged
                continue
            if k == "max_rate_usd":
                try:
                    self.config["max_rate_usd"] = max(0.0, round(float(str(v or 0).replace(",", ".")), 4))
                except Exception:
                    self.config["max_rate_usd"] = 0.0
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
        self._market_cache = {
            "ts": 0.0,
            "ok": False,
            "balance": None,
            "tiers": [],
            "stock": {},
            "merchants_status": {},
        }
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("API-ключ RBXCRATE удалён", "WARN")
        return self.get_state()

    def upsert_merchant(self, data: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Добавляет или обновляет мерчанта (курс $/1k + ключ + вкл/выкл)."""
        merchants = [dict(m) for m in (self.config.get("merchants") or []) if isinstance(m, dict)]
        mid = str(data.get("id") or "").strip()
        try:
            rate = round(float(str(data.get("rate") or 0).replace(",", ".")), 4)
        except Exception:
            rate = 0.0
        if rate <= 0:
            raise ValueError("Укажите корректный курс мерчанта (> 0)")
        new_key = str(data.get("api_key") or "").strip()
        enabled = bool(data.get("enabled", True))
        name = str(data.get("name") or "").strip() or f"Мерчант ${rate:.2f}"

        existing = next((m for m in merchants if str(m.get("id") or "") == mid), None) if mid else None
        if existing:
            existing["name"] = name
            existing["rate"] = rate
            existing["enabled"] = enabled
            if new_key:
                existing["api_key"] = new_key
            target_id = str(existing["id"])
        else:
            if not new_key:
                raise ValueError("Укажите API-ключ нового мерчанта")
            target_id = mid or f"m_{int(time.time() * 1000)}_{len(merchants) + 1}"
            merchants.append({
                "id": target_id,
                "name": name,
                "rate": rate,
                "api_key": new_key,
                "enabled": enabled,
            })
        merchants.sort(key=lambda x: float(x.get("rate") or 0.0))
        self.config["merchants"] = merchants
        self._save_json(CONFIG_PATH, self.config)
        self._add_log(f"Мерчант «{name}» (${rate:.2f}/1k) сохранён")
        return self.get_state(), target_id

    def delete_merchant(self, merchant_id: str) -> dict[str, Any]:
        merchants = [
            m for m in (self.config.get("merchants") or [])
            if isinstance(m, dict) and str(m.get("id") or "") != str(merchant_id)
        ]
        self.config["merchants"] = merchants
        ms = dict(self._market_cache.get("merchants_status") or {})
        ms.pop(str(merchant_id), None)
        self._market_cache["merchants_status"] = ms
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Мерчант удалён из списка", "WARN")
        return self.get_state()

    async def sync_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        order_key = self._resolve_order_api_key(rec)
        ok, info = await self._rbx_request("POST", "/api/orders/info", {"orderId": f"fp_{oid}"}, api_key=order_key)
        if not ok and not rec.get("merchant_id"):
            for m in self._get_merchants_ladder(enabled_only=False):
                if m["api_key"] == order_key:
                    continue
                ok2, info2 = await self._rbx_request("POST", "/api/orders/info", {"orderId": f"fp_{oid}"}, api_key=m["api_key"])
                if ok2:
                    ok, info = ok2, info2
                    rec["merchant_id"] = m["id"]
                    rec["merchant_name"] = m["name"]
                    rec["merchant_rate"] = m["rate"]
                    self._save_json(ORDERS_PATH, self.orders)
                    break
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
                    if rec.get("buyer_chat_id") and rec.get("notify_on_complete", True):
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
        cap = float(rec.get("max_rate_usd") or 0.0) or float(self.config.get("max_rate_usd") or 0.0)
        ladder = self._get_merchants_ladder(max_rate=cap if cap > 0 else None, enabled_only=True)
        if not ladder:
            msg = (
                f"Нет включённых мерчантов с курсом ≤ ${cap:.2f}/1k"
                if (self._has_any_api_key() and cap > 0)
                else "API-ключ RBXCRATE не задан"
            )
            rec["state"] = "await_fix"
            rec["last_error"] = msg
            rec["updated_at"] = int(time.time())
            rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
            self._save_json(ORDERS_PATH, self.orders)
            self._add_log(f"Заказ #{oid}: {msg}", "WARN")
            return {"ok": False, "res": msg, "order": rec}

        covr = rec.get("check_ownership_override")
        eff_check_ownership = bool(covr) if covr is not None else bool(self.config.get("check_ownership", False))
        base_payload = {
            "orderId": f"fp_{oid}",
            "robloxUsername": rec.get("roblox_username") or "Builderman",
            "robuxAmount": int(rec.get("provider_robux") or 1),
            "placeId": int(rec.get("place_id") or 0),
            "checkOwnership": eff_check_ownership,
        }
        allow_pre_order = bool(self.config.get("is_pre_order", True))
        is_multi = len(ladder) > 1 or any(m.get("id") != "default" for m in ladder)

        last_err: Any = "Не удалось оформить заказ"
        bought_by: dict[str, Any] | None = None
        buyer_blocked = False

        # Проход 1: перебираем мерчантов от минимального курса вверх с мгновенным выкупом (без предзаказа при лесенке)
        pass1_preorder = allow_pre_order if not is_multi else False
        for m in ladder:
            payload = {**base_payload, "isPreOrder": pass1_preorder}
            ok, res = await self._rbx_request("POST", "/api/orders/gamepass", payload, api_key=m["api_key"])
            if ok:
                bought_by = m
                break
            last_err = res
            err_str = str(res)
            if self._is_buyer_error(err_str):
                buyer_blocked = True
                self._add_log(f"Заказ #{oid}: ошибка данных покупателя ({err_str})", "ERROR")
                break
            if is_multi:
                self._add_log(
                    f"Заказ #{oid}: мерчант «{m['name']}» (${m['rate']:.2f}/1k) не подошёл ({err_str}) — пробуем выше",
                    "WARN",
                )

        # Проход 2: если лесенка не нашла мгновенного стока, при включённом предзаказе ставим очередь на старшего мерчанта
        if not bought_by and not buyer_blocked and is_multi and allow_pre_order:
            for m in reversed(ladder):
                payload = {**base_payload, "isPreOrder": True}
                ok, res = await self._rbx_request("POST", "/api/orders/gamepass", payload, api_key=m["api_key"])
                if ok:
                    bought_by = m
                    self._add_log(
                        f"Заказ #{oid}: мгновенного стока нет, поставлен в предзаказ через «{m['name']}» (${m['rate']:.2f}/1k)"
                    )
                    break
                last_err = res
                if self._is_buyer_error(str(res)):
                    buyer_blocked = True
                    break

        if bought_by:
            rec["state"] = "processing"
            rec["merchant_id"] = bought_by["id"]
            rec["merchant_name"] = bought_by["name"]
            rec["merchant_rate"] = bought_by["rate"]
            rec["rbx_status"] = (
                f"Processing (${bought_by['rate']:.2f})" if bought_by.get("rate") else "Processing"
            )
            rec["last_error"] = ""
            if not is_multi or bought_by.get("rate", 0) <= 0:
                self._add_log(f"Заказ #{oid} отправлен в RBXCRATE")
            else:
                self._add_log(
                    f"✅ Заказ #{oid} принят мерчантом «{bought_by['name']}» (курс ${bought_by['rate']:.2f}/1k)"
                )
            ok_final = True
            res_final: Any = bought_by
        else:
            rec["state"] = "await_fix"
            if not buyer_blocked and cap > 0:
                last_err = f"До потолка ${cap:.2f}/1k нет подходящего стока ({last_err})"
            rec["last_error"] = str(last_err)
            self._add_log(f"Заказ #{oid}: {last_err}", "ERROR")
            ok_final = False
            res_final = last_err

        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        return {"ok": ok_final, "res": res_final, "order": rec}

    async def cancel_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            return {"ok": False, "detail": "Заказ не найден"}
        order_key = self._resolve_order_api_key(rec)
        ok, res = await self._rbx_request("POST", "/api/orders/cancel", {"orderId": f"fp_{oid}"}, api_key=order_key)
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
        rec["merchant_id"] = ""
        rec["merchant_name"] = ""
        rec["merchant_rate"] = 0.0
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
        rec["merchant_id"] = ""
        rec["merchant_name"] = ""
        rec["merchant_rate"] = 0.0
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

    async def inspect_roblox_target(self, target: str) -> dict[str, Any]:
        """Получает Place ID, Universe ID и список продаваемых GamePass с ценами для точной проверки."""
        raw = str(target or "").strip()
        pid = self._extract_place_id_input(raw)
        pass_id = self._extract_gamepass_id_input(raw)
        exp_id = self._extract_create_experience_id(raw)
        if not pid and not pass_id and not exp_id:
            return {"ok": False, "error": "Не распознан Place ID или ссылка на игру / GamePass"}

        async def _fetch_universe_passes(client: httpx.AsyncClient, uid: int) -> tuple[list[dict[str, Any]], bool]:
            passes: list[dict[str, Any]] = []
            page_token = ""
            truncated = False
            v1_ok = False
            for page in range(3):
                url = f"https://apis.roblox.com/game-passes/v1/universes/{uid}/game-passes?passView=Full&pageSize=100"
                if page_token:
                    url += f"&pageToken={page_token}"
                r = await client.get(url)
                if r.status_code >= 400:
                    break
                v1_ok = True
                j = r.json() if r.content else {}
                for gp in j.get("gamePasses") or []:
                    creator = gp.get("creator") or {}
                    passes.append({
                        "id": int(gp.get("id") or 0),
                        "name": str(gp.get("name") or gp.get("displayName") or f"Pass #{gp.get('id')}"),
                        "price": int(gp["price"]) if gp.get("price") is not None else None,
                        "is_for_sale": bool(gp.get("isForSale", gp.get("price") is not None)),
                        "seller_name": str(creator.get("name") or ""),
                        "creator_type": str(creator.get("creatorType") or ""),
                    })
                page_token = str(j.get("nextPageToken") or "")
                if not page_token:
                    break
                if page == 2:
                    truncated = True
            if not v1_ok:
                r2 = await client.get(f"https://games.roblox.com/v1/games/{uid}/game-passes?limit=100")
                if r2.status_code < 400:
                    j2 = r2.json() if r2.content else {}
                    for gp in j2.get("data") or []:
                        passes.append({
                            "id": int(gp.get("id") or 0),
                            "name": str(gp.get("name") or gp.get("displayName") or f"Pass #{gp.get('id')}"),
                            "price": int(gp["price"]) if gp.get("price") is not None else None,
                            "is_for_sale": bool(gp.get("price") is not None),
                            "seller_name": str(gp.get("sellerName") or ""),
                            "creator_type": "",
                        })
                    truncated = bool(j2.get("nextPageCursor"))
                else:
                    return [], True
            return passes, truncated

        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                universe_id = 0
                passes: list[dict[str, Any]] = []
                truncated = False
                target_pass_name = ""
                target_pass_price: int | None = None

                if exp_id and not pid and not pass_id:
                    # create.roblox.com ссылка — это universeId. Конвертируем в root placeId.
                    # Рабочий эндпоинт: games.roblox.com/v1/games?universeIds={id} -> data[0].rootPlaceId
                    root_pid = 0
                    rg2 = await client.get(f"https://games.roblox.com/v1/games?universeIds={exp_id}")
                    if rg2.status_code < 400:
                        data = (rg2.json() or {}).get("data") or []
                        if data:
                            root_pid = int(data[0].get("rootPlaceId") or 0)
                    if not root_pid:
                        return {
                            "ok": False,
                            "experience_id": exp_id,
                            "error": "Не удалось найти Place ID по ссылке create.roblox.com. Отправьте обычную ссылку на игру roblox.com/games/...",
                        }
                    universe_id = exp_id
                    pid = root_pid
                    passes, truncated = await _fetch_universe_passes(client, universe_id)
                    return {
                        "ok": True,
                        "place_id": pid,
                        "universe_id": universe_id,
                        "experience_id": exp_id,
                        "target_pass_id": 0,
                        "target_pass_name": "",
                        "target_pass_price": None,
                        "passes": passes,
                        "truncated": truncated,
                    }

                if pass_id and not pid:
                    rp = await client.get(f"https://apis.roblox.com/game-passes/v1/game-passes/{pass_id}/product-info")
                    if rp.status_code >= 400:
                        return {"ok": False, "error": f"Roblox API вернул {rp.status_code} при поиске GamePass #{pass_id}"}
                    pinfo = rp.json() if rp.content else {}
                    target_pass_name = str(pinfo.get("Name") or "")
                    if pinfo.get("PriceInRobux") is not None:
                        target_pass_price = int(pinfo["PriceInRobux"])
                    creator = pinfo.get("Creator") or {}
                    cid = creator.get("CreatorTargetId") or creator.get("Id")
                    ctype = str(creator.get("CreatorType") or "User")
                    if cid:
                        scope = "groups" if ctype.lower() == "group" else "users"
                        rg = await client.get(f"https://games.roblox.com/v2/{scope}/{cid}/games?limit=50")
                        if rg.status_code < 400:
                            for exp in (rg.json() or {}).get("data") or []:
                                u_id = int(exp.get("id") or 0)
                                root_pid = int((exp.get("rootPlace") or {}).get("id") or 0)
                                if not u_id or not root_pid:
                                    continue
                                gp_list, gp_trunc = await _fetch_universe_passes(client, u_id)
                                if any(p["id"] == pass_id for p in gp_list):
                                    universe_id = u_id
                                    pid = root_pid
                                    passes = gp_list
                                    truncated = gp_trunc
                                    break
                    if not pid:
                        return {
                            "ok": False,
                            "target_pass_id": pass_id,
                            "target_pass_name": target_pass_name,
                            "target_pass_price": target_pass_price,
                            "error": "Не удалось автоматически найти Place ID игры для этого GamePass — вставьте ссылку вида roblox.com/games/...",
                        }
                    return {
                        "ok": True,
                        "place_id": pid,
                        "universe_id": universe_id,
                        "target_pass_id": pass_id,
                        "target_pass_name": target_pass_name,
                        "target_pass_price": target_pass_price,
                        "passes": passes,
                        "truncated": truncated,
                    }

                ru = await client.get(f"https://apis.roblox.com/universes/v1/places/{pid}/universe")
                if ru.status_code >= 400:
                    return {"ok": False, "place_id": pid, "error": f"Не удалось получить Universe ID (HTTP {ru.status_code})"}
                universe_id = int((ru.json() or {}).get("universeId") or 0)
                if not universe_id:
                    return {"ok": False, "place_id": pid, "error": "Universe ID не найден"}
                passes, truncated = await _fetch_universe_passes(client, universe_id)
                return {
                    "ok": True,
                    "place_id": pid,
                    "universe_id": universe_id,
                    "target_pass_id": 0,
                    "target_pass_name": "",
                    "target_pass_price": None,
                    "passes": passes,
                    "truncated": truncated,
                }
        except Exception as exc:
            return {"ok": False, "place_id": pid, "error": str(exc)}

    async def manual_deliver(
        self,
        oid: str,
        roblox_username: str,
        place_input: str | int,
        provider_robux: int | None = None,
        ordered_robux: int | None = None,
        buyer_username: str = "",
        buyer_chat_id: int = 0,
        description: str = "",
        notify_buyer: bool = True,
        check_ownership: bool | None = None,
        allow_ambiguous_price: bool = False,
        account: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Ручной ввод ника и Place ID/ссылки в приложении: проверяет уникальный пасс, запускает выдачу и уведомляет."""
        clean_uname = self._extract_username_input(roblox_username) or str(roblox_username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", clean_uname):
            return {
                "ok": False,
                "error": "Укажите корректный Roblox username (3–20 латинских букв, цифр или _)",
            }

        raw_place = str(place_input or "").strip()
        pid = self._extract_place_id_input(raw_place)
        target_info: dict[str, Any] = {}
        if pid > 0 or self._extract_gamepass_id_input(raw_place) > 0:
            target_info = await self.inspect_roblox_target(raw_place)
            if target_info.get("place_id"):
                pid = int(target_info["place_id"])
            elif not pid:
                return {
                    "ok": False,
                    "error": str(target_info.get("error") or "Не удалось определить Place ID для этой ссылки на GamePass"),
                }

        if pid <= 0:
            return {
                "ok": False,
                "error": "Укажите корректный Place ID или ссылку на игру Roblox",
            }

        if account and account.get("golden_key"):
            self._account_auth = dict(account)

        rec = self.orders.get(oid)
        mode = str(self.config.get("calc_mode", "after_fee"))
        pct = float(self.config.get("calc_percent") or 0.0)
        max_rate_cap = 0.0
        desc_low = str(description or "").lower()
        for rule in self.config.get("lot_rules") or []:
            kw = str(rule.get("keyword") or "").strip().lower()
            if kw and kw in desc_low:
                mode = str(rule.get("mode") or mode)
                pct = float(rule.get("percent") or pct)
                try:
                    mr = float(str(rule.get("max_rate") or 0).replace(",", "."))
                except Exception:
                    mr = 0.0
                if mr > 0:
                    max_rate_cap = mr
                break

        if provider_robux is None and target_info.get("target_pass_price"):
            provider_robux = int(target_info["target_pass_price"])

        if rec:
            target_prov = int(provider_robux) if provider_robux and int(provider_robux) > 0 else int(rec.get("provider_robux") or 1)
        else:
            ord_guess = int(ordered_robux or 0) or (self._extract_robux(description) if description else 0)
            if ord_guess <= 0 and provider_robux and int(provider_robux) > 0:
                ord_guess = max(1, round(int(provider_robux) * 0.7)) if mode == "after_fee" else int(provider_robux)
            ord_guess = max(1, ord_guess)
            target_prov = (
                int(provider_robux)
                if provider_robux and int(provider_robux) > 0
                else self._calc_provider_robux(ord_guess, mode, pct)
            )

        # Проверяем геймпассы на плейсе, чтобы гарантировать покупку именно нужного пасса
        eff_ownership_override = check_ownership
        passes = target_info.get("passes") or []
        if target_info.get("ok") and passes:
            on_sale = [p for p in passes if p.get("is_for_sale", True) and p.get("price") is not None]
            exact_matches = [p for p in on_sale if int(p["price"]) == int(target_prov)]
            if len(exact_matches) > 1 and not allow_ambiguous_price:
                names = ", ".join(f"«{p['name']}»" for p in exact_matches[:5])
                return {
                    "ok": False,
                    "ambiguous": True,
                    "matches": exact_matches,
                    "passes": on_sale,
                    "error": (
                        f"На плейсе {pid} найдено {len(exact_matches)} пасса по одинаковой цене {target_prov} R$: {names}. "
                        "RBXCRATE выбирает по сумме, поэтому может купиться другой пасс! Отметьте подтверждение или смените цену."
                    ),
                }
            if len(exact_matches) == 0 and not target_info.get("truncated") and len(on_sale) > 0:
                avail = ", ".join(f"{p['name']} ({p['price']} R$)" for p in on_sale[:6])
                return {
                    "ok": False,
                    "no_price_match": True,
                    "passes": on_sale,
                    "error": f"На плейсе {pid} нет пасса в продаже ровно за {target_prov} R$. Доступные пассы: {avail}",
                }
            if len(exact_matches) == 1:
                matched_gp = exact_matches[0]
                self._add_log(
                    f"Заказ #{oid}: подтверждён единственный пасс «{matched_gp['name']}» ({target_prov} R$) на плейсе {pid}"
                )
                seller = str(matched_gp.get("seller_name") or "").lower()
                if eff_ownership_override is None and (
                    matched_gp.get("creator_type") == "Group" or (seller and seller != clean_uname.lower())
                ):
                    eff_ownership_override = False

        # Если заказ ранее убирали из очереди — возвращаем в работу по ручному запуску
        cleared = list(self.config.get("cleared_order_ids") or [])
        if oid in cleared:
            self.config["cleared_order_ids"] = [x for x in cleared if x != oid]
            self._save_json(CONFIG_PATH, self.config)

        if not rec:
            ord_r = int(ordered_robux or 0) or (self._extract_robux(description) if description else 0)
            if ord_r <= 0:
                ord_r = max(1, round(target_prov * 0.7)) if mode == "after_fee" else target_prov
            rec = {
                "order_id": oid,
                "buyer_username": str(buyer_username or ""),
                "buyer_chat_id": int(buyer_chat_id or 0),
                "account_label": str((account or {}).get("username") or "FunPay"),
                "ordered_robux": ord_r,
                "provider_robux": target_prov,
                "max_rate_usd": max_rate_cap,
                "roblox_username": "",
                "place_id": 0,
                "state": "await_confirm",
                "rbx_status": "Ожидает выдачи",
                "last_error": "",
                "greeted": True,
                "fp_status": "PAID",
                "created_at": int(time.time()),
                "updated_at": int(time.time()),
                "updated_label": datetime.now().strftime("%d.%m, %H:%M"),
            }
            self.orders[oid] = rec
        else:
            if ordered_robux and int(ordered_robux) > 0:
                rec["ordered_robux"] = int(ordered_robux)
            rec["provider_robux"] = int(target_prov)
            if buyer_username and not rec.get("buyer_username"):
                rec["buyer_username"] = str(buyer_username)
            if buyer_chat_id and not rec.get("buyer_chat_id"):
                rec["buyer_chat_id"] = int(buyer_chat_id)

        rec["roblox_username"] = clean_uname
        rec["place_id"] = pid
        rec["paused"] = False
        rec["manual_entry"] = True
        rec["notify_on_complete"] = bool(notify_buyer)
        if eff_ownership_override is not None:
            rec["check_ownership_override"] = bool(eff_ownership_override)
        rec["hint_sent_for_state"] = ""
        rec["updated_at"] = int(time.time())
        rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
        self._save_json(ORDERS_PATH, self.orders)
        self._add_log(
            f"Заказ #{oid}: ручной ввод данных ({clean_uname}, Place ID {pid}, {rec['provider_robux']} R$)"
        )

        res = await self.force_order(oid)
        if not res.get("ok"):
            return {
                "ok": False,
                "error": str(res.get("res") or res.get("detail") or "Не удалось отправить заказ в RBXCRATE"),
                "order": rec,
            }

        notified = False
        if notify_buyer:
            cid = int(rec.get("buyer_chat_id") or 0)
            if not cid and rec.get("buyer_username"):
                cid = await self._resolve_chat_id(str(rec["buyer_username"]), account)
                if cid:
                    rec["buyer_chat_id"] = cid
                    self._save_json(ORDERS_PATH, self.orders)
            if cid:
                notified = await self._send_fp_chat(cid, self._render_tpl("order_accepted", rec), account)

        self._ensure_processing_watcher()
        return {
            "ok": True,
            "notified": notified,
            "merchant_rate": rec.get("merchant_rate"),
            "merchant_name": rec.get("merchant_name"),
            "order": rec,
        }

    def clear_orders(self, order_ids: list[str] | None = None, mode: str = "selected") -> int:
        """Удаляет выбранные или все заказы из очереди и запоминает их ID, чтобы они не возвращались при синке."""
        if mode == "all":
            to_del = list(self.orders.keys())
        elif mode == "done":
            to_del = [oid for oid, r in self.orders.items() if r.get("state") in ("completed", "cancelled")]
        else:
            want = {str(x).strip() for x in (order_ids or []) if str(x).strip()}
            to_del = [oid for oid in list(self.orders.keys()) if oid in want]
        if not to_del:
            return 0
        for oid in to_del:
            self.orders.pop(oid, None)
        cleared = list(self.config.get("cleared_order_ids") or [])
        seen = set(cleared)
        for oid in to_del:
            if oid not in seen:
                cleared.append(oid)
                seen.add(oid)
        self.config["cleared_order_ids"] = cleared[-500:]
        self._save_json(ORDERS_PATH, self.orders)
        self._save_json(CONFIG_PATH, self.config)
        self._add_log(f"Очищено заказов из очереди: {len(to_del)}")
        return len(to_del)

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

    async def _get_fp_auth(self, account: dict[str, Any] | None = None) -> tuple[str, str]:
        gk = str((account or {}).get("golden_key") or self._account_auth.get("golden_key") or "").strip()
        ua = str((account or {}).get("user_agent") or self._account_auth.get("user_agent") or "")
        if gk:
            return gk, ua
        try:
            from sqlalchemy import select  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import FunPayAccount  # noqa: PLC0415

            async with async_session_factory() as db:
                acc = (
                    await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
                ).scalar_one_or_none()
            if acc and acc.golden_key:
                self._account_auth = {
                    "id": acc.id,
                    "username": acc.funpay_username,
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent or "",
                }
                return str(acc.golden_key), str(acc.user_agent or "")
        except Exception:
            pass
        return "", ""

    async def _send_fp_chat(self, chat_id: int | str, text: str, account: dict[str, Any] | None = None) -> bool:
        if not chat_id or not text:
            return False
        gk, ua = await self._get_fp_auth(account)
        if not gk:
            return False
        try:
            from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

            await asyncio.to_thread(_send_chat_message_sync, gk, ua, int(chat_id), text)
            return True
        except Exception as exc:
            self._add_log(f"Ошибка отправки в чат #{chat_id}: {exc}", "ERROR")
            return False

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
        target = buyer_username.strip().lower()
        # 1. Мгновенный поиск по уже известным заказам и локальному кэшу чатов
        for rec in self.orders.values():
            if str(rec.get("buyer_username") or "").strip().lower() == target and rec.get("buyer_chat_id"):
                return int(rec["buyer_chat_id"])
        try:
            from app.cache import get_cache  # noqa: PLC0415

            for ch in get_cache("chats") or []:
                if str(ch.get("name") or "").strip().lower() == target and ch.get("chat_id"):
                    return int(ch["chat_id"])
        except Exception:
            pass

        gk, ua = await self._get_fp_auth(account)
        if not gk:
            return 0
        try:
            from app.routers.chats import _sync_chats_from_funpay  # noqa: PLC0415

            chats = await asyncio.to_thread(_sync_chats_from_funpay, gk, ua)
            for ch in chats or []:
                if str(ch.get("name") or "").strip().lower() == target and ch.get("chat_id"):
                    return int(ch["chat_id"])
            return 0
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
        if existing is None and not is_probe and oid in set(self.config.get("cleared_order_ids") or []):
            return None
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
        max_rate_cap = 0.0
        for rule in self.config.get("lot_rules") or []:
            kw = str(rule.get("keyword") or "").strip().lower()
            if kw and kw in desc.lower():
                mode = str(rule.get("mode") or mode)
                pct = float(rule.get("percent") or pct)
                if int(rule.get("robux_override") or 0) > 0:
                    ordered = int(rule["robux_override"])
                try:
                    mr = float(str(rule.get("max_rate") or 0).replace(",", "."))
                except Exception:
                    mr = 0.0
                if mr > 0:
                    max_rate_cap = mr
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
            "max_rate_usd": max_rate_cap,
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
        if self._has_any_api_key() and not is_probe:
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

    @staticmethod
    def _extract_commands(msg: str) -> tuple[list[str], set[str]]:
        """Извлекает команды (!выдать, ! гайд, /старт и т.п.), допуская пробелы после ! или /."""
        low = (msg or "").lower()
        matches = re.findall(r"(?:^|[\s,.;:(\[])[!/]+\s*([a-zа-яё0-9_-]{2,24})", low)
        aliases: dict[str, str] = {
            "гайд": "guide",
            "гайды": "guide",
            "инструкция": "guide",
            "помощь": "guide",
            "help": "guide",
            "guide": "guide",
            "режим": "mode",
            "комиссия": "mode",
            "комка": "mode",
            "mode": "mode",
            "выдать": "start",
            "выдача": "start",
            "выдай": "start",
            "старт": "start",
            "start": "start",
            "начать": "start",
            "сброс": "reset",
            "заново": "reset",
            "отмена": "reset",
            "reset": "reset",
        }
        ordered: list[str] = []
        raw_tokens: set[str] = set()
        for raw in matches:
            canon = aliases.get(raw)
            if canon:
                raw_tokens.add(raw)
                if canon not in ordered:
                    ordered.append(canon)
        return ordered, raw_tokens

    def _can_handle_cmd(self, cid: int, canon: str, cooldown: float = 8.0) -> bool:
        """Защищает от спама при дублях одной команды подряд (например, '! выдать' дважды)."""
        cache = getattr(self, "_recent_cmd_ts", None)
        if cache is None:
            cache = {}
            self._recent_cmd_ts = cache
        now = time.time()
        key = (int(cid), canon)
        prev = cache.get(key, 0.0)
        if now - prev < cooldown:
            return False
        cache[key] = now
        if len(cache) > 1000:
            cutoff = now - 60.0
            for k in [k for k, ts in cache.items() if ts < cutoff]:
                cache.pop(k, None)
        return True

    @staticmethod
    def _extract_username_input(msg: str) -> str:
        """Достаёт Roblox username из 'ник', '@ник', 'ник: Builderman' или 'Builderman https://...'."""
        s = (msg or "").strip()
        if not s:
            return ""
        no_url = re.sub(r"https?://\S+", " ", s, flags=re.IGNORECASE).strip()
        candidate = no_url if no_url != s else s
        if not candidate or "/" in candidate or "roblox.com" in candidate.lower():
            return ""
        m_pref = re.fullmatch(
            r"(?:мой\s+)?(?:ник(?:нейм)?|логин|юзер(?:нейм)?|username|nick)\s*[:=\-–—]?\s*@?([A-Za-z0-9_]{3,20})[!.,]*",
            candidate,
            re.IGNORECASE,
        )
        if m_pref:
            return m_pref.group(1)
        clean = candidate.lstrip("@").strip(" \t\r\n.,!?:;-")
        if re.fullmatch(r"[A-Za-z0-9_]{3,20}", clean):
            return clean
        return ""

    @staticmethod
    def _extract_place_id_input(msg: str) -> int:
        """Извлекает Place ID из ссылки на плейс (/games/..., /places/...), placeId=... или числа (до 20 цифр)."""
        s = (msg or "").strip()
        low_s = s.lower()
        if not s or "game-pass" in low_s or "/pass" in low_s:
            return 0
        m = (
            re.search(r"(?:games|places)(?:/|%2f)(\d{4,20})", s, re.IGNORECASE)
            or re.search(r"[?&]placeId=(\d{4,20})", s, re.IGNORECASE)
            or re.fullmatch(
                r"(?:(?:place\s*)?id\s*[:=\-–—]?\s*|плейс\s*[:=\-–—]?\s*)?(\d{4,20})[!.,]*",
                s,
                re.IGNORECASE,
            )
        )
        return int(m.group(1)) if m else 0

    @staticmethod
    def _extract_create_experience_id(msg: str) -> int:
        """Извлекает universeId (опыт) из ссылки create.roblox.com вида
        /dashboard/creations/experiences/7370624204/overview.

        Это НЕ placeId — для выдачи нужно сконвертировать в root placeId
        через Roblox API (см. inspect_roblox_target).
        """
        s = (msg or "").strip()
        # create.roblox.com/dashboard/creations/experiences/7370624204/...
        m = re.search(
            r"(?:create\.roblox\.com|roblox\.com)/dashboard/creations/experiences(?:/|%2f)(\d{4,20})",
            s,
            re.IGNORECASE,
        )
        if m:
            return int(m.group(1))
        # универсальный: /experiences/ID (без create)
        m = re.search(r"/experiences/(\d{4,20})", s, re.IGNORECASE)
        return int(m.group(1)) if m else 0

    @staticmethod
    def _extract_gamepass_id_input(msg: str) -> int:
        """Извлекает GamePass ID из ссылки вида roblox.com/game-pass/123456/..."""
        s = (msg or "").strip()
        m = re.search(r"game-pass(?:es)?(?:/|%2f)(\d{4,20})", s, re.IGNORECASE)
        return int(m.group(1)) if m else 0

    async def _resolve_place_from_message(self, msg: str, rec: dict[str, Any]) -> tuple[int, str]:
        """Распознаёт Place ID из ссылки на плейс/числа, GamePass или create.roblox.com (опыт)."""
        pid = self._extract_place_id_input(msg)
        if pid > 0:
            return pid, ""
        gp_id = self._extract_gamepass_id_input(msg)
        exp_id = self._extract_create_experience_id(msg)
        if gp_id <= 0 and exp_id <= 0:
            return 0, ""
        info = await self.inspect_roblox_target(msg)
        if info.get("ok") and info.get("place_id"):
            tp = info.get("target_pass_price")
            req_p = int(rec.get("provider_robux") or 0)
            if tp is not None and req_p > 0 and int(tp) != req_p:
                return 0, (
                    f"⚠️ По этой ссылке GamePass стоит {tp} R$, а для заказа #{rec['order_id']} "
                    f"нужен GamePass ровно на {req_p} R$. Измените цену и отправьте ссылку снова (или - для сброса)."
                )
            if gp_id:
                self._add_log(
                    f"Заказ #{rec['order_id']}: по ссылке GamePass #{gp_id} определён Place ID {info['place_id']}"
                )
            else:
                self._add_log(
                    f"Заказ #{rec['order_id']}: по ссылке create.roblox.com (опыт #{exp_id}) определён Place ID {info['place_id']}"
                )
            return int(info["place_id"]), ""
        return 0, str(
            info.get("error")
            or "⚠️ Не удалось определить игру по ссылке на GamePass. Отправьте ссылку именно на плейс https://www.roblox.com/games/1234567890/ (или - для сброса)."
        )

    @staticmethod
    def _parse_confirm_signal(msg: str) -> str:
        """Распознаёт '+' (с пробелами/повтором/готово) и '-' (сброс)."""
        s = (msg or "").strip()
        low_s = s.lower()
        if not s or "?" in s:
            return ""
        if s in ("-", "—", "–", "--") or low_s in ("сброс", "заново", "назад", "отмена"):
            return "-"
        if (
            s in ("+", "++", "+++", "✅", "👍")
            or bool(re.fullmatch(r"\++[\s,!.]*(?:готово|да|подтверждаю|верно|создал|ок|ok)?[!.]*", low_s))
            or low_s in ("подтверждаю", "верно", "готово")
        ):
            return "+"
        return ""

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
        sig = self._parse_confirm_signal(msg)
        uname = self._extract_username_input(msg)
        pid = self._extract_place_id_input(msg)
        rec["buyer_chat_id"] = cid
        if st == "await_username" and uname:
            rec["roblox_username"] = uname
            if pid:
                rec["place_id"] = pid
                rec["state"] = "await_confirm"
                rec["rbx_status"] = "Ждёт подтверждения"
                rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", rec), account)
                return
            rec["state"] = "await_place_id"
            rec["rbx_status"] = "Ждёт Place ID"
            rec["updated_at"] = int(time.time())
            self._save_json(ORDERS_PATH, self.orders)
            await self._send_fp_chat(cid, self._render_tpl("ask_place_id", rec), account)
            return
        if st == "await_place_id" and pid:
            rec["place_id"] = pid
            rec["state"] = "await_confirm"
            rec["rbx_status"] = "Ждёт подтверждения"
            rec["updated_at"] = int(time.time())
            self._save_json(ORDERS_PATH, self.orders)
            await self._send_fp_chat(cid, self._render_tpl("confirm_data", rec), account)
            return
        if (
            st == "await_place_id"
            and not pid
            and (
                self._extract_gamepass_id_input(msg) > 0
                or self._extract_create_experience_id(msg) > 0
            )
        ):
            # Покупатель прислал ссылку на GamePass или create.roblox.com вместо плейса — определяем Place ID автоматически
            pid2, gp_err = await self._resolve_place_from_message(msg, rec)
            if pid2:
                rec["place_id"] = pid2
                rec["state"] = "await_confirm"
                rec["rbx_status"] = "Ждёт подтверждения"
                rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", rec), account)
                return
            if gp_err:
                await self._send_fp_chat(cid, gp_err, account)
                return
        if st in ("await_confirm", "await_fix") and sig == "+":
            res = await self.force_order(str(rec.get("order_id")))
            if res.get("ok"):
                await self._send_fp_chat(cid, self._render_tpl("order_accepted", rec), account)
            else:
                await self._send_fp_chat(cid, self._render_tpl("gamepass_not_found", rec), account)
            return
        if st in ("await_confirm", "await_fix") and sig == "-":
            rec["state"] = "await_username"
            rec["roblox_username"] = ""
            rec["place_id"] = 0
            self._save_json(ORDERS_PATH, self.orders)
            await self._send_fp_chat(cid, self._render_tpl("ask_username", rec), account)
            return
        self._save_json(ORDERS_PATH, self.orders)
        await self._send_fp_chat(cid, self._render_continue(rec), account)

    def _is_falsely_completed(self, rec: dict[str, Any]) -> bool:
        """Заказ помечен completed, но фактически не выдан.

        Признаки: на FunPay заказ ещё PAID (не CLOSED/REFUNDED),
        покупателю ничего не отправляли и данных Roblox нет.
        """
        fp = str(rec.get("fp_status") or "").upper()
        if not fp or not any(x in fp for x in ("PAID", "CONFIRM")):
            return False
        if rec.get("greeted") or rec.get("roblox_username"):
            return False
        # Если RBXCRATE уже подтвердил выдачу — не трогаем
        if str(rec.get("rbx_status") or "").lower().startswith("подтверждено") and rec.get("place_id"):
            return False
        return True

    async def resume_stale_orders(
        self, order_ids: list[str] | None = None, force: bool = False
    ) -> int:
        """Досылает стартовые сообщения по заказам (всем подходящим или выбранным order_ids)."""
        selected_set = {str(x).strip() for x in (order_ids or []) if str(x).strip()} if order_ids is not None else None
        if selected_set is None and not self.config.get("enabled"):
            return 0
        gk, ua = await self._get_fp_auth()
        if not gk:
            return 0
        acc = dict(self._account_auth) or {"golden_key": gk, "user_agent": ua, "username": ""}
        active_states = ("await_start_cmd", "await_username", "await_place_id", "await_confirm", "await_fix")
        bot_name = str(acc.get("username") or "")
        sent = 0
        for oid, rec in list(self.orders.items()):
            try:
                if selected_set is not None and oid not in selected_set:
                    continue
                if rec.get("paused"):
                    continue
                # Заказ помечен completed, но на FunPay он ещё PAID, а покупателю
                # ничего не писали — значит выдачи не было, возвращаем в работу.
                if rec.get("state") == "completed" and self._is_falsely_completed(rec):
                    rec["state"] = "await_username"
                    rec["rbx_status"] = "Ждёт имя Roblox"
                    rec["greeted"] = False
                    rec["updated_at"] = int(time.time())
                    rec["updated_label"] = datetime.now().strftime("%d.%m, %H:%M")
                    self._save_json(ORDERS_PATH, self.orders)
                    self._add_log(
                        f"Заказ #{oid} возвращён в работу (был completed, но на FunPay PAID и без выдачи)",
                        "WARN",
                    )
                if rec.get("state") not in active_states:
                    continue
                if not force and rec.get("greeted"):
                    continue
                cid = int(rec.get("buyer_chat_id") or 0)
                if not cid:
                    cid = await self._resolve_chat_id(str(rec.get("buyer_username") or ""), acc)
                    if cid:
                        rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                if not cid:
                    continue
                if not force and await self._was_opener_sent(rec, bot_name, acc):
                    if not rec.get("greeted"):
                        rec["greeted"] = True
                        rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                    continue
                if not force and not self._can_retry_opener(oid):
                    continue
                if await self.send_opener(oid, acc, force=force):
                    sent += 1
            except Exception as exc:
                self._add_log(f"Заказ #{oid}: ошибка автовосстановления ({exc})", "WARN")

        # Часть 2: дочитываем хвост чата активных заказов, если сообщение покупателя (!выдать / ник / +) пропустилось при рестарте или прочтении на сайте
        if selected_set is None and self.config.get("enabled"):
            tail_ts = getattr(self, "_tail_checked_ts", None)
            if tail_ts is None:
                tail_ts = {}
                self._tail_checked_ts = tail_ts
            now_ts = time.time()
            for oid, rec in list(self.orders.items()):
                try:
                    if rec.get("paused") or rec.get("state") not in active_states:
                        continue
                    if now_ts - float(tail_ts.get(oid, 0.0)) < 25.0:
                        continue
                    tail_ts[oid] = now_ts
                    cid = int(rec.get("buyer_chat_id") or 0)
                    if not cid and rec.get("buyer_username"):
                        cid = await self._resolve_chat_id(str(rec["buyer_username"]), acc)
                        if cid:
                            rec["buyer_chat_id"] = cid
                            self._save_json(ORDERS_PATH, self.orders)
                    if not cid:
                        continue
                    msgs = await self._recent_messages(cid, acc, limit=8)
                    if not msgs:
                        continue
                    tail: list[dict[str, Any]] = []
                    for m in reversed(msgs):
                        if m.get("by_bot"):
                            break
                        tail.append(m)
                    if not tail:
                        continue
                    try:
                        last_handled_i = int(str(rec.get("last_handled_msg_id") or "0"))
                    except Exception:
                        last_handled_i = 0
                    seen_ids = getattr(self, "_seen_msg_ids", set())
                    for m in reversed(tail):
                        m_txt = str(m.get("text") or "").strip()
                        mid_str = str(m.get("id") or "").strip()
                        if not m_txt or self._is_noise_message(m_txt, bot_name):
                            continue
                        if mid_str:
                            if f"{cid}:{mid_str}" in seen_ids:
                                continue
                            if mid_str.isdigit() and last_handled_i > 0 and int(mid_str) <= last_handled_i:
                                continue
                        await self.on_event({
                            "type": "new_message",
                            "chat": {
                                "chat_id": cid,
                                "name": str(rec.get("buyer_username") or ""),
                                "last_message": m_txt,
                                "msg_id": mid_str,
                            },
                            "account": acc,
                        })
                except Exception as exc:
                    self._add_log(f"Заказ #{oid}: ошибка проверки хвоста чата ({exc})", "WARN")

        if sent:
            self._add_log(f"Автовосстановление: отправлено стартовых сообщений — {sent}")
        return sent

    async def on_event(self, data: dict[str, Any]) -> None:
        # Не блокируемся по config["enabled"]: включён ли плагин, решает
        # PluginManager (running_plugins). Флаг в config мог остаться False
        # после прошлой остановки — из-за этого оплаченные заказы игнорировались.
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
            # Тяжёлый обход заказов (resume_stale_orders) здесь НЕ вызываем:
            # это событие приходит каждые 5 с, а обход делает HTTP-запросы к FunPay
            # и блокировал плагины -> «бесконечная загрузка» в UI.
            # Восстановлением занимается отдельный _resume_loop с лимитом времени.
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
            bot_name = str(acc.get("username") or "")
            if self._is_noise_message(msg, bot_name):
                return

            cmds, raw_cmds = self._extract_commands(msg)
            if "guide" in cmds and self._can_handle_cmd(cid, "guide"):
                await self._send_fp_chat(cid, self._render_tpl("cmd_guide"), acc)
            if "mode" in cmds and self._can_handle_cmd(cid, "mode"):
                await self._send_fp_chat(cid, self._render_tpl("cmd_mode"), acc)
            if cmds and "start" not in cmds and "reset" not in cmds:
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

            if target_rec and msg_id:
                target_rec["last_handled_msg_id"] = msg_id

            if "reset" in cmds and target_rec and target_rec.get("state") in ("await_place_id", "await_confirm", "await_fix"):
                if self._can_handle_cmd(cid, "reset", cooldown=5.0):
                    target_rec["state"] = "await_username"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["roblox_username"] = ""
                    target_rec["place_id"] = 0
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                return

            if "start" in cmds:
                if not self._can_handle_cmd(cid, "start"):
                    return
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
                elif "старт" in raw_cmds or "start" in raw_cmds:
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

            async def _send_hint_once(tpl_k: str, custom_text: str = "") -> None:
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
                msg_out = custom_text or self._render_tpl(tpl_k, target_rec)
                await self._send_fp_chat(cid, msg_out, acc)

            sig = self._parse_confirm_signal(msg)

            if st == "await_username":
                uname = self._extract_username_input(msg)
                if not uname:
                    if not target_rec.get("greeted"):
                        target_rec["greeted"] = True
                        target_rec["buyer_chat_id"] = cid
                        self._save_json(ORDERS_PATH, self.orders)
                        await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                        return
                    await _send_hint_once("invalid_username")
                    return
                pid, gp_err = await self._resolve_place_from_message(msg, target_rec)
                target_rec["roblox_username"] = uname
                target_rec["buyer_chat_id"] = cid
                target_rec["hint_sent_for_state"] = ""
                target_rec["updated_at"] = int(time.time())
                if pid:
                    target_rec["place_id"] = pid
                    target_rec["state"] = "await_confirm"
                    target_rec["rbx_status"] = "Ждёт подтверждения"
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("confirm_data", target_rec), acc)
                    return
                target_rec["state"] = "await_place_id"
                target_rec["rbx_status"] = "Ждёт Place ID"
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, gp_err or self._render_tpl("ask_place_id", target_rec), acc)
                return

            if st == "await_place_id":
                if sig == "-":
                    target_rec["state"] = "await_username"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["roblox_username"] = ""
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                pid, gp_err = await self._resolve_place_from_message(msg, target_rec)
                if not pid:
                    await _send_hint_once("invalid_place_id", gp_err)
                    return
                target_rec["place_id"] = pid
                target_rec["state"] = "await_confirm"
                target_rec["hint_sent_for_state"] = ""
                target_rec["rbx_status"] = "Ждёт подтверждения"
                target_rec["updated_at"] = int(time.time())
                self._save_json(ORDERS_PATH, self.orders)
                await self._send_fp_chat(cid, self._render_tpl("confirm_data", target_rec), acc)
                return

            if st in ("await_confirm", "await_fix"):
                if sig == "-":
                    target_rec["state"] = "await_username"
                    target_rec["hint_sent_for_state"] = ""
                    target_rec["roblox_username"] = ""
                    target_rec["place_id"] = 0
                    self._save_json(ORDERS_PATH, self.orders)
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", target_rec), acc)
                    return
                if sig == "+":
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


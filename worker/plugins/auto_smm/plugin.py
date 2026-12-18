"""AutoSMM plugin — автоматическая накрутка (SMM Panel API v2) с API 1 + API 2."""

from __future__ import annotations

import asyncio
import html
import importlib.util
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from app.core.plugin_base import BasePlugin

try:
    from .smm_client import (
        SmmApiClient,
        clean_order_desc,
        extract_links,
        is_funpay_link,
        is_noise_message,
        normalize_api_url,
        parse_smm_description_tags,
    )
except ImportError:
    _smm_path = Path(__file__).resolve().parent / "smm_client.py"
    _smm_mod = sys.modules.get("auto_smm_client")
    if _smm_mod is None:
        _smm_spec = importlib.util.spec_from_file_location("auto_smm_client", _smm_path)
        if _smm_spec is None or _smm_spec.loader is None:
            raise ImportError(f"Cannot load {_smm_path}")
        _smm_mod = importlib.util.module_from_spec(_smm_spec)
        sys.modules["auto_smm_client"] = _smm_mod
        _smm_spec.loader.exec_module(_smm_mod)
    SmmApiClient = _smm_mod.SmmApiClient
    clean_order_desc = _smm_mod.clean_order_desc
    extract_links = _smm_mod.extract_links
    is_funpay_link = _smm_mod.is_funpay_link
    is_noise_message = _smm_mod.is_noise_message
    normalize_api_url = _smm_mod.normalize_api_url
    parse_smm_description_tags = _smm_mod.parse_smm_description_tags

DATA_DIR = Path(__file__).resolve().parent / "data"
CONFIG_PATH = DATA_DIR / "autosmm_config.json"
ORDERS_PATH = DATA_DIR / "autosmm_orders.json"
LOGS_PATH = DATA_DIR / "autosmm_logs.json"

_LEGACY_TEMPLATES_V1: dict[str, str] = {
    "welcome": (
        "🎉 Спасибо за ваш заказ #{order_id}!\n\n"
        "📋 Детали заказа:\n"
        "🛒 Лот: {order_title}\n"
        "🔢 Количество: {amount} шт.\n"
        "💰 Сумма: {price} {currency}\n\n"
        "🔗 Отправьте одним сообщением ссылку, на которую нужно выполнить накрутку "
        "(пост, видео, канал или профиль)."
    ),
    "confirm": (
        "✅ Ссылка получена!\n\n"
        "📋 Проверьте данные заказа #{order_id}:\n"
        "🛒 Лот: {order_title}\n"
        "🔢 Количество: {amount} шт.\n"
        "🔗 Ссылка: {link}\n\n"
        "📝 Что дальше?\n"
        "• Если всё верно — отправьте: +\n"
        "• Для отмены и возврата — отправьте: -\n"
        "• Для замены ссылки — просто пришлите новую ссылку"
    ),
    "created": (
        "📊 Ваш заказ СОЗДАН и отправлен в работу!\n"
        "🆔 ID накрутки: {smm_order_id}\n"
        "🔢 Количество: {amount} шт.\n\n"
        "📋 Доступные команды в этом чате:\n"
        "• #{status_cmd} {smm_order_id} — проверить прогресс и остаток\n"
        "• #рефилл {smm_order_id} — запрос докрутки (если доступно)\n\n"
        "⌛ Срок выполнения зависит от услуги и обычно занимает от нескольких минут до 48 часов."
    ),
    "completed": (
        "✅ Заказ #{order_id} (SMM #{smm_order_id}) полностью выполнен!\n"
        "Пожалуйста, проверьте результат и подтвердите выполнение заказа:\n"
        "https://funpay.com/orders/{order_id}/"
    ),
}

_LEGACY_TEMPLATES_V2_WELCOME = (
    "🎉 Спасибо за ваш заказ #{order_id}!\n\n"
    "📋 Детали заказа:\n"
    "🛒 Лот: {order_title}\n"
    "🔢 Количество: {amount} шт.\n"
    "💰 Сумма: {price} {currency}\n\n"
    "🔗 Отправьте одним сообщением ссылку, на которую нужно выполнить накрутку "
    "(пост, видео, канал или профиль)."
    "{refill_hint_block}"
)

_LEGACY_TEMPLATES_V2_CREATED = (
    "📊 Ваш заказ СОЗДАН и отправлен в работу!\n"
    "🆔 ID накрутки: {smm_order_id}\n"
    "🔢 Количество: {amount} шт.\n\n"
    "📌 Доступные команды в этом чате:\n"
    "• {refill_cmd} — запросить докрутку (рефилл), если будут списания\n"
    "• !{status_cmd} {smm_order_id} — проверить прогресс и остаток\n\n"
    "⌛ Срок выполнения зависит от услуги и обычно занимает от нескольких минут до 48 часов."
)

_LEGACY_TEMPLATES_V2_COMPLETED = (
    "✅ Заказ #{order_id} (SMM #{smm_order_id}) полностью выполнен!\n"
    "Пожалуйста, проверьте результат и подтвердите выполнение заказа:\n"
    "https://funpay.com/orders/{order_id}/"
    "{refill_after_block}"
)

DEFAULT_TEMPLATES: dict[str, str] = {
    "welcome": (
        "🎉 Спасибо за ваш заказ #{order_id}!\n\n"
        "📋 Детали заказа:\n"
        "🛒 Лот: {order_title}\n"
        "🔢 Количество: {amount} шт.\n"
        "💰 Сумма: {price} {currency}\n\n"
        "🔗 Отправьте одним сообщением ссылку в формате http://ссылка или https://ссылка\n"
        "Пример: https://t.me/channel"
        "{refill_hint_block}"
    ),
    "confirm": (
        "✅ Ссылка получена!\n\n"
        "📋 Проверьте данные заказа #{order_id}:\n"
        "🛒 Лот: {order_title}\n"
        "🔢 Количество: {amount} шт.\n"
        "🔗 Ссылка: {link}\n\n"
        "📝 Что дальше?\n"
        "• Если всё верно — отправьте: +\n"
        "• Для отмены и возврата — отправьте: -\n"
        "• Для замены ссылки — просто пришлите новую ссылку"
        "{refill_hint_block}"
    ),
    "created": (
        "📊 Ваш заказ #{order_id} СОЗДАН и отправлен в работу!\n"
        "🆔 ID накрутки: {smm_order_id}\n"
        "🔢 Количество: {amount} шт.\n\n"
        "📌 Доступные команды в этом чате:\n"
        "• {refill_cmd} {order_id} — запросить докрутку (рефилл), если будут списания\n"
        "• !{status_cmd} {order_id} — проверить прогресс и остаток\n"
        "• !заказы — список всех ваших заказов\n\n"
        "⌛ Срок выполнения зависит от услуги и обычно занимает от нескольких минут до 48 часов."
    ),
    "completed": (
        "✅ Заказ #{order_id} (SMM #{smm_order_id}) полностью выполнен!\n"
        "Пожалуйста, проверьте результат и подтвердите выполнение заказа:\n"
        "https://funpay.com/orders/{order_id}/"
        "{refill_after_block}"
    ),
    "canceled": (
        "❌ Заказ #{order_id} (SMM #{smm_order_id}) отменён SMM-панелью.\n"
        "Если включён автовозврат, средства уже возвращены на ваш баланс FunPay."
    ),
    "partial": (
        "📈 По заказу #{order_id} выполнено частично — остаток {remains} шт. "
        "перезапущен (новый SMM ID: {new_smm_order_id})."
    ),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "user_stopped": False,
    # Основной API 1 (ID:) и дополнительный API 2 (ID2:)
    "api_url": "",
    "api_key": "",
    "api_url_2": "",
    "api_key_2": "",
    "request_timeout": 20,
    "usd_rub_rate": 95.0,
    # Привязка лотов FunPay (RentSteam-стиль) и память заказов
    "lot_ids": [],
    "processed_orders": [],
    # Поведение заказов и защит
    "require_confirmation": True,
    "auto_refund_on_error": False,
    "auto_recreate_partial": False,
    "max_recreate_attempts": 3,
    "auto_refill": False,
    "refill_command_enabled": True,
    "refill_command": "!рефилл",
    "require_order_id_in_cmd": False,
    "poll_interval_sec": 60,
    # Уведомления в Telegram
    "notify_tg": True,
    "notify_new_order": True,
    "notify_error_order": True,
    "notify_balance_before": False,
    "notify_balance_after": True,
    "templates": dict(DEFAULT_TEMPLATES),
}

_INSTANCE: AutoSmmPlugin | None = None


def get_autosmm_plugin() -> AutoSmmPlugin | None:
    return _INSTANCE


def _mask_token(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) >= 8:
        return f"{s[:4]}...{s[-4:]}"
    return "****" if s else ""


def _normalize_lot_ids(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            lid = str(item or "").strip()
            if lid and lid not in seen:
                seen.add(lid)
                out.append({"id": lid, "title": "", "api_slot": "api1", "service_id": None, "multiplier": 1})
            continue
        lid = str(item.get("id") or "").strip()
        if not lid or lid in seen:
            continue
        seen.add(lid)
        slot = "api2" if str(item.get("api_slot") or "").lower() == "api2" else "api1"
        sid_raw = item.get("service_id")
        sid: int | None = None
        if sid_raw not in (None, "", 0, "0"):
            try:
                v = int(sid_raw)
                if v > 0:
                    sid = v
            except (TypeError, ValueError):
                pass
        try:
            mult = max(1, int(item.get("multiplier") or 1))
        except (TypeError, ValueError):
            mult = 1
        out.append({
            "id": lid,
            "title": str(item.get("title") or "").strip(),
            "api_slot": slot,
            "service_id": sid,
            "service_name": str(item.get("service_name") or "").strip(),
            "refill_supported": item.get("refill_supported") if isinstance(item.get("refill_supported"), bool) else None,
            "multiplier": mult,
        })
    return out


class AutoSmmPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        self._order_lock = asyncio.Lock()
        self._chat_lock = asyncio.Lock()
        self._monitor_task: asyncio.Task[None] | None = None
        self._seeded_orders: set[str] = set()
        self._recent_chat_msgs: dict[str, float] = {}
        self._cmd_cooldowns: dict[Any, float] = {}
        self._last_cmd_choices: dict[int, tuple[float, list[str]]] = {}
        self._initial_sync_done: bool = False
        self._last_balances: dict[str, Any] = {}
        self._cached_fx_rate: tuple[float, float] = (0.0, 0.0)
        self._load_all()

    # --------------------------------------------------------------- storage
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
            print(f"[AutoSMM] Не удалось сохранить {path.name}: {exc}")

    def _load_all(self) -> None:
        raw_cfg = self._read_json(CONFIG_PATH, {})
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        migrated = False
        if isinstance(raw_cfg, dict):
            migrated = bool(raw_cfg.get("_refill_v2_migrated"))
            for k, v in raw_cfg.items():
                if k == "templates" and isinstance(v, dict):
                    cfg["templates"].update({str(a): str(b) for a, b in v.items() if isinstance(b, str) and b.strip()})
                elif k in DEFAULT_CONFIG:
                    cfg[k] = v
        if not migrated:
            if str(cfg.get("refill_command") or "").strip() == "#рефилл":
                cfg["refill_command"] = "!рефилл"
            for tk, old_val in _LEGACY_TEMPLATES_V1.items():
                if str(cfg["templates"].get(tk) or "").strip() == old_val.strip():
                    cfg["templates"][tk] = DEFAULT_TEMPLATES[tk]
        if str(cfg["templates"].get("welcome") or "").strip() in (
            _LEGACY_TEMPLATES_V1["welcome"].strip(),
            _LEGACY_TEMPLATES_V2_WELCOME.strip(),
        ):
            cfg["templates"]["welcome"] = DEFAULT_TEMPLATES["welcome"]
        if str(cfg["templates"].get("created") or "").strip() in (
            _LEGACY_TEMPLATES_V1["created"].strip(),
            _LEGACY_TEMPLATES_V2_CREATED.strip(),
        ):
            cfg["templates"]["created"] = DEFAULT_TEMPLATES["created"]
        if str(cfg["templates"].get("completed") or "").strip() in (
            _LEGACY_TEMPLATES_V1["completed"].strip(),
            _LEGACY_TEMPLATES_V2_COMPLETED.strip(),
        ):
            cfg["templates"]["completed"] = DEFAULT_TEMPLATES["completed"]
        cfg["_refill_v2_migrated"] = True
        cfg["lot_ids"] = _normalize_lot_ids(cfg.get("lot_ids"))
        cfg["processed_orders"] = [
            str(x).lstrip("#").strip() for x in (cfg.get("processed_orders") or []) if str(x).strip()
        ][-2000:]
        self.config = cfg

        raw_orders = self._read_json(ORDERS_PATH, {})
        self.orders = raw_orders if isinstance(raw_orders, dict) else {}
        raw_logs = self._read_json(LOGS_PATH, [])
        self.logs = raw_logs[:200] if isinstance(raw_logs, list) else []

    def _persist_all(self) -> None:
        if len(self.orders) > 500:
            items = sorted(self.orders.items(), key=lambda kv: int(kv[1].get("updated_at") or 0), reverse=True)
            self.orders = dict(items[:500])
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(ORDERS_PATH, self.orders)
        self._save_json(LOGS_PATH, self.logs[:200])

    def _add_log(self, message: str, level: str = "INFO") -> None:
        lvl = str(level or "INFO").upper()
        self.logs.insert(0, {"ts": datetime.now().strftime("%d.%m %H:%M:%S"), "level": lvl, "message": str(message)})
        self.logs = self.logs[:200]
        self._save_json(LOGS_PATH, self.logs)
        if message in ("Плагин AutoSMM запущен", "Плагин AutoSMM остановлен"):
            return
        try:
            from app.sockets import emit_log  # noqa: PLC0415

            loop = asyncio.get_running_loop()
            emit_lvl = "error" if lvl == "ERROR" else ("warn" if lvl == "WARN" else "info")
            loop.create_task(emit_log(emit_lvl, message, plugin="AutoSMM", category="plugins", dedupe_sec=3.0))
        except Exception:
            pass

    async def _notify_tg(self, text: str) -> None:
        if not self.config.get("notify_tg", True):
            return
        try:
            from app.routers.extras import send_tg_event  # noqa: PLC0415

            await send_tg_event("order", text)
        except Exception:
            pass

    # --------------------------------------------------------------- lifecycle
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False
        self._initial_sync_done = False
        self._persist_all()
        if self._monitor_task is None or self._monitor_task.done():
            self._monitor_task = asyncio.create_task(self._monitor_loop())
        self._add_log("Плагин AutoSMM запущен")
        await self.log("AutoSMM запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True
        self._persist_all()
        task = self._monitor_task
        self._monitor_task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._add_log("Плагин AutoSMM остановлен")
        await self.log("AutoSMM остановлен")

    async def _monitor_loop(self) -> None:
        await asyncio.sleep(15)
        while self.config.get("enabled"):
            try:
                await self.poll_active_orders()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка проверки статусов SMM: {exc}", "WARN")
            delay = max(20, min(300, int(self.config.get("poll_interval_sec") or 60)))
            await asyncio.sleep(delay)

    # --------------------------------------------------------------- state & config
    def _load_cached_lots(self) -> list[dict[str, Any]]:
        try:
            from app.routers.lots import load_cached_lots_snapshot  # noqa: PLC0415

            out: list[dict[str, Any]] = []
            for item in load_cached_lots_snapshot():
                title = str(item.get("title") or item.get("description") or "")
                slot, sid, mult = parse_smm_description_tags(title)
                out.append({
                    **item,
                    "title": title,
                    "detected_slot": slot or "api1",
                    "detected_service_id": sid,
                    "detected_multiplier": mult,
                })
            return out
        except Exception:
            return []

    def get_state(self) -> dict[str, Any]:
        k1 = str(self.config.get("api_key") or "").strip()
        k2 = str(self.config.get("api_key_2") or "").strip()

        safe_cfg = json.loads(json.dumps(self.config))
        safe_cfg["api_key"] = ""
        safe_cfg["has_api_key"] = bool(k1)
        safe_cfg["api_key_masked"] = _mask_token(k1) if k1 else ""
        safe_cfg["api_key_2"] = ""
        safe_cfg["has_api_key_2"] = bool(k2)
        safe_cfg["api_key_2_masked"] = _mask_token(k2) if k2 else ""
        safe_cfg.pop("processed_orders", None)
        safe_cfg.pop("_refill_v2_migrated", None)

        orders_list = sorted(self.orders.values(), key=lambda x: int(x.get("created_at") or 0), reverse=True)
        completed = [o for o in orders_list if o.get("status") == "completed"]
        active = [o for o in orders_list if o.get("status") in ("in_progress", "processing")]
        awaiting = [o for o in orders_list if o.get("status") in ("await_link", "await_confirm", "pending")]
        failed = [o for o in orders_list if o.get("status") in ("failed", "canceled", "partial")]

        stats = {
            "completed_orders": len(completed),
            "active_orders": len(active),
            "await_orders": len(awaiting),
            "failed_orders": len(failed),
            "total_units": sum(int(o.get("amount") or 0) for o in completed + active),
            "total_profit_rub": round(sum(float(o.get("profit_rub") or 0.0) for o in completed + active), 2),
        }

        return {
            "config": safe_cfg,
            "stats": stats,
            "orders": orders_list[:200],
            "logs": self.logs[:150],
            "available_lots": self._load_cached_lots(),
            "default_templates": dict(DEFAULT_TEMPLATES),
            "runtime": {
                "api1_configured": bool(self.config.get("api_url") and k1),
                "api2_configured": bool(self.config.get("api_url_2") and k2),
                "api1_balance": self._last_balances.get("api1"),
                "api2_balance": self._last_balances.get("api2"),
                "checked_at": self._last_balances.get("checked_at"),
            },
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_state()

        bool_keys = (
            "enabled",
            "require_confirmation",
            "auto_refund_on_error",
            "auto_recreate_partial",
            "auto_refill",
            "refill_command_enabled",
            "require_order_id_in_cmd",
            "notify_tg",
            "notify_new_order",
            "notify_error_order",
            "notify_balance_before",
            "notify_balance_after",
        )
        for k in bool_keys:
            if k in patch:
                self.config[k] = bool(patch[k])
        if "refill_command" in patch and patch["refill_command"] is not None:
            cmd_val = str(patch["refill_command"]).strip().split()[0] if str(patch["refill_command"]).strip() else "!рефилл"
            self.config["refill_command"] = cmd_val
            self.config["_refill_v2_migrated"] = True

        int_bounds = {
            "request_timeout": (5, 60),
            "poll_interval_sec": (20, 300),
            "max_recreate_attempts": (1, 10),
        }
        for k, (lo, hi) in int_bounds.items():
            if k in patch and patch[k] != "":
                try:
                    self.config[k] = max(lo, min(hi, int(patch[k])))
                except (TypeError, ValueError):
                    pass

        if patch.get("usd_rub_rate") not in (None, ""):
            try:
                val = float(str(patch["usd_rub_rate"]).replace(",", "."))
                self.config["usd_rub_rate"] = max(1.0, min(1000.0, val))
            except (TypeError, ValueError):
                pass

        for uk in ("api_url", "api_url_2"):
            if uk in patch and patch[uk] is not None:
                self.config[uk] = normalize_api_url(str(patch[uk]))

        if "lot_ids" in patch:
            self.config["lot_ids"] = _normalize_lot_ids(patch["lot_ids"])

        if "templates" in patch and isinstance(patch["templates"], dict):
            tpls = dict(self.config.get("templates") or DEFAULT_TEMPLATES)
            for tk, tv in patch["templates"].items():
                if tk in DEFAULT_TEMPLATES and isinstance(tv, str) and tv.strip():
                    tpls[tk] = tv
            self.config["templates"] = tpls

        for kk in ("api_key", "api_key_2"):
            if isinstance(patch.get(kk), str) and patch[kk].strip():
                self.config[kk] = patch[kk].strip()

        self._persist_all()
        self._add_log("Настройки AutoSMM обновлены")
        return self.get_state()

    def clear_secret(self, kind: str) -> dict[str, Any]:
        if kind == "api_key":
            self.config["api_key"] = ""
            self._last_balances.pop("api1", None)
        elif kind == "api_key_2":
            self.config["api_key_2"] = ""
            self._last_balances.pop("api2", None)
        else:
            raise ValueError("Неизвестный тип секрета")
        self._persist_all()
        self._add_log(f"Секрет {kind} очищен", "WARN")
        return self.get_state()

    # --------------------------------------------------------------- API helpers & FX
    def _resolve_active_slot(self, requested: str | None = None) -> str:
        req = "api2" if str(requested or "").lower() == "api2" else "api1"
        if self._client(req).configured:
            return req
        alt = "api1" if req == "api2" else "api2"
        if self._client(alt).configured:
            return alt
        return req

    def _client(self, slot: str = "api1") -> SmmApiClient:
        timeout = int(self.config.get("request_timeout") or 20)
        if slot == "api2":
            return SmmApiClient(str(self.config.get("api_url_2") or ""), str(self.config.get("api_key_2") or ""), timeout)
        return SmmApiClient(str(self.config.get("api_url") or ""), str(self.config.get("api_key") or ""), timeout)

    async def check_balances(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for slot in ("api1", "api2"):
            cli = self._client(slot)
            if not cli.configured:
                continue
            try:
                bal = await cli.get_balance()
                out[slot] = bal
                self._last_balances[slot] = bal
            except Exception as exc:
                out[slot] = {"error": str(exc)}
                self._last_balances[slot] = {"error": str(exc)}
        if not out:
            raise ValueError("Не настроен ни один SMM API (заполните API URL и API KEY)")
        self._last_balances["checked_at"] = datetime.now().strftime("%d.%m %H:%M:%S")
        return {"ok": True, "balances": out, "state": self.get_state()}

    async def fetch_services(self, slot: str = "api1") -> list[dict[str, Any]]:
        cli = self._client(slot)
        if not cli.configured:
            raise ValueError(f"Сначала укажите API URL и API KEY для {'API 2' if slot == 'api2' else 'API 1'}")
        return await cli.get_services()

    async def _get_usd_rub_rate(self) -> float:
        now = time.monotonic()
        cached_rate, cached_at = self._cached_fx_rate
        if cached_rate > 0 and (now - cached_at) < 21600:
            return cached_rate
        fallback = float(self.config.get("usd_rub_rate") or 95.0)
        try:
            def _fetch() -> float:
                r = requests.get("https://www.cbr-xml-daily.ru/daily_json.js", timeout=6)
                r.raise_for_status()
                return float(r.json()["Valute"]["USD"]["Value"])

            rate = await asyncio.to_thread(_fetch)
            if rate > 1:
                self._cached_fx_rate = (round(rate, 2), now)
                return round(rate, 2)
        except Exception:
            pass
        return fallback

    async def _calc_profit_rub(self, order_price_rub: float, charge: float, currency: str) -> float:
        cur = str(currency or "USD").upper()
        cost_rub = float(charge or 0.0)
        if cur in ("USD", "$"):
            rate = await self._get_usd_rub_rate()
            cost_rub = float(charge or 0.0) * rate
        return round(float(order_price_rub or 0.0) - cost_rub, 2)

    # --------------------------------------------------------------- FunPay auth & lots
    async def _get_fp_auth(self) -> tuple[str, str]:
        gk = str(self._account_auth.get("golden_key") or "").strip()
        ua = str(self._account_auth.get("user_agent") or "").strip()
        if gk:
            return gk, ua
        try:
            from sqlalchemy import select  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import FunPayAccount  # noqa: PLC0415

            async with async_session_factory() as db:
                acc = (await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))).scalar_one_or_none()
            if acc and acc.golden_key:
                self._account_auth = {
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent or "",
                    "username": acc.funpay_username or "",
                }
                return acc.golden_key, acc.user_agent or ""
        except Exception:
            pass
        return "", ""

    async def refresh_and_inspect_lots(self) -> dict[str, Any]:
        gk, ua = await self._get_fp_auth()
        if not gk:
            raise ValueError("Нет подключённого аккаунта FunPay для загрузки лотов")
        from app.cache import set_cache  # noqa: PLC0415
        from app.funpay_session import format_fp_error_msg  # noqa: PLC0415
        from app.routers.funpay import fetch_funpay_profile_sync  # noqa: PLC0415

        try:
            profile = await asyncio.to_thread(fetch_funpay_profile_sync, gk, ua, False, True, True)
        except Exception as exc:
            raise ValueError(format_fp_error_msg(exc)) from exc
        set_cache("lots", {
            "total_lots_count": profile.get("total_lots_count", 0),
            "active_lots_count": profile.get("active_lots_count", 0),
            "global_hidden": bool(profile.get("global_hidden", False)),
            "lots": profile.get("lots") or [],
        })
        res = await self.inspect_bound_lots()
        return {"ok": True, **res, "state": self.get_state()}

    async def inspect_bound_lots(self) -> dict[str, Any]:
        bound = self.config.get("lot_ids") or []
        if not bound:
            return {"checked": 0, "updated": 0}
        gk, ua = await self._get_fp_auth()
        if not gk:
            return {"checked": 0, "updated": 0}
        from bs4 import BeautifulSoup  # noqa: PLC0415
        from app.funpay_session import get_fp_http_session  # noqa: PLC0415

        def _fetch_one(lid: int) -> tuple[str | None, int | None, int]:
            sess, *_ = get_fp_http_session(gk, ua)
            resp = sess.get(f"https://funpay.com/lots/offerEdit?offer={int(lid)}", timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            texts = [ta.get_text() or "" for ta in soup.find_all("textarea") if "desc" in str(ta.get("name") or "").lower() or not ta.get("name")]
            return parse_smm_description_tags("\n".join(texts))

        checked = 0
        updated = 0
        for item in bound:
            try:
                lid_int = int(str(item.get("id") or "").strip())
            except ValueError:
                continue
            checked += 1
            try:
                slot, sid, mult = await asyncio.to_thread(_fetch_one, lid_int)
                if sid and (item.get("service_id") != sid or item.get("api_slot") != (slot or "api1") or item.get("multiplier") != mult):
                    item["api_slot"] = slot or "api1"
                    item["service_id"] = sid
                    item["multiplier"] = mult
                    updated += 1
            except Exception:
                pass
        if updated:
            self._persist_all()
            self._add_log(f"Считаны теги ID:/ID2:/#Quan для {updated} привязанных лотов")
        return {"checked": checked, "updated": updated}

    async def _send_fp_chat(self, chat_id: int, text: str, account: dict[str, Any] | None = None) -> bool:
        clean = str(text or "").strip()
        if not clean or not chat_id:
            return False
        gk = str((account or {}).get("golden_key") or "").strip()
        ua = str((account or {}).get("user_agent") or "").strip()
        if not gk:
            gk, ua = await self._get_fp_auth()
        if not gk:
            return False
        try:
            from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

            await asyncio.to_thread(_send_chat_message_sync, gk, ua, int(chat_id), clean)
            return True
        except Exception as exc:
            self._add_log(f"Не удалось отправить сообщение в чат #{chat_id}: {exc}", "WARN")
            return False

    async def _resolve_chat_id(self, buyer_username: str, account: dict[str, Any] | None = None) -> int:
        if not buyer_username:
            return 0
        gk = str((account or {}).get("golden_key") or "").strip()
        ua = str((account or {}).get("user_agent") or "").strip()
        if not gk:
            gk, ua = await self._get_fp_auth()
        if not gk:
            return 0
        try:
            from app.routers.chats import _find_chat_by_username_sync  # noqa: PLC0415

            cid = await asyncio.to_thread(_find_chat_by_username_sync, gk, ua, buyer_username)
            return int(cid or 0)
        except Exception:
            return 0

    async def _refund_fp_order(self, oid: str, account: dict[str, Any] | None = None) -> bool:
        if not oid or oid.startswith("MANUAL"):
            return False
        gk = str((account or {}).get("golden_key") or "").strip()
        ua = str((account or {}).get("user_agent") or "").strip()
        if not gk:
            gk, ua = await self._get_fp_auth()
        if not gk:
            return False
        try:
            from app.routers.orders import _change_order_status_sync  # noqa: PLC0415

            await asyncio.to_thread(_change_order_status_sync, gk, ua, oid, "refund")
            return True
        except Exception as exc:
            self._add_log(f"Заказ #{oid}: не удалось сделать возврат на FunPay — {exc}", "ERROR")
            return False

    def _render_tpl(self, key: str, rec: dict[str, Any], **extra: Any) -> str:
        tpls = self.config.get("templates") or DEFAULT_TEMPLATES
        tpl = str(tpls.get(key) or DEFAULT_TEMPLATES.get(key) or "")
        link_disp = str(extra.get("link") or rec.get("link") or "").replace("https://", "")
        slot = str(rec.get("api_slot") or "api1")
        status_cmd = "статус" if slot == "api1" else "инфо"
        refill_cmd = str(self.config.get("refill_command") or "!рефилл").strip() or "!рефилл"
        refill_enabled = bool(self.config.get("refill_command_enabled", True))
        oid_disp = str(rec.get("order_id") or "").lstrip("#").strip()
        oid_suffix = f" {oid_disp}" if oid_disp else ""
        refill_hint_block = (
            f"\n\n📌 Команды в этом чате (после запуска):\n"
            f"• {refill_cmd}{oid_suffix} — запросить докрутку (рефилл), если будут списания\n"
            f"• !{status_cmd}{oid_suffix} — проверить статус и остаток"
            if refill_enabled
            else f"\n\n📌 Статус выполнения: !{status_cmd}{oid_suffix}"
        )
        refill_after_block = (
            f"\n\n♻️ Если появятся списания и по услуге действует гарантия — напишите в этот чат:\n"
            f"• {refill_cmd}{oid_suffix} — запросить докрутку (рефилл)\n"
            f"• !{status_cmd}{oid_suffix} — проверить статус"
            if refill_enabled
            else ""
        )
        mapping = {
            "order_id": rec.get("order_id") or "",
            "order_title": rec.get("description") or "",
            "amount": rec.get("amount") or 0,
            "price": rec.get("price") or 0,
            "currency": rec.get("currency") or "₽",
            "link": link_disp,
            "smm_order_id": extra.get("smm_order_id") or rec.get("smm_order_id") or "",
            "new_smm_order_id": extra.get("new_smm_order_id") or "",
            "remains": extra.get("remains") if extra.get("remains") is not None else rec.get("remains", 0),
            "status_cmd": status_cmd,
            "refill_cmd": refill_cmd,
            "refill_hint_block": refill_hint_block,
            "refill_after_block": refill_after_block,
            "buyer": rec.get("buyer_username") or "",
        }
        for k, v in mapping.items():
            tpl = tpl.replace("{" + k + "}", str(v))
        return tpl

    # --------------------------------------------------------------- Matching & Delivery
    @staticmethod
    def _is_placeholder_lot_title(title: str) -> bool:
        t = str(title or "").strip()
        return not t or bool(re.fullmatch(r"лот\s*#?\d+", t, re.IGNORECASE))

    @staticmethod
    def _norm_lot_text(text: str) -> str:
        s, _ = clean_order_desc(str(text or ""))
        return re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip().lower()

    def _match_bound_lot(
        self,
        order: dict[str, Any],
        extra_descriptions: list[str] | None = None,
        extra_lot_id: str | None = None,
    ) -> tuple[dict[str, Any] | None, int]:
        desc_candidates = [str(order.get("description") or "").strip()]
        for extra in extra_descriptions or []:
            ex_s = str(extra or "").strip()
            if ex_s and ex_s not in desc_candidates:
                desc_candidates.append(ex_s)

        _, parsed_amt = clean_order_desc(desc_candidates[0])
        count = max(1, int(order.get("amount") or parsed_amt or 1))
        order_lot_id = str(extra_lot_id or order.get("lot_id") or "").strip()

        cached_titles: dict[str, str] = {}
        try:
            cached_titles = {
                str(x.get("id")): str(x.get("title") or x.get("description") or "")
                for x in self._load_cached_lots()
                if x.get("id")
            }
        except Exception:
            cached_titles = {}

        best_score = 0
        best_lot: dict[str, Any] | None = None
        for item in self.config.get("lot_ids") or []:
            if not isinstance(item, dict):
                continue
            lid = str(item.get("id") or "").strip()
            candidate_titles: list[str] = []
            raw_t = str(item.get("title") or "").strip()
            if raw_t and not self._is_placeholder_lot_title(raw_t):
                candidate_titles.append(raw_t)
            cached_t = str(cached_titles.get(lid) or "").strip()
            if cached_t and not self._is_placeholder_lot_title(cached_t) and cached_t not in candidate_titles:
                candidate_titles.append(cached_t)

            score = 0
            if order_lot_id and lid and order_lot_id == lid:
                score = 1000
            else:
                for ltitle in candidate_titles:
                    cl = self._norm_lot_text(ltitle)
                    if not cl:
                        continue
                    cl_main = cl.split(",")[0].strip()
                    cl_clean_dots = re.sub(r"[.…]+$", "", cl).strip()
                    for od in desc_candidates:
                        low_desc = self._norm_lot_text(od)
                        if not low_desc:
                            continue
                        od_main = low_desc.split(",")[0].strip()
                        od_clean_dots = re.sub(r"[.…]+$", "", low_desc).strip()
                        if cl == low_desc:
                            score = max(score, 500 + len(cl))
                        elif len(cl_main) >= 6 and cl_main == od_main:
                            score = max(score, 400 + len(cl_main))
                        elif len(cl_main) >= 6 and (cl_main in od_main or od_main in cl_main):
                            score = max(score, 320 + min(len(cl_main), len(od_main)))
                        elif len(od_clean_dots) >= 8 and cl.startswith(od_clean_dots):
                            score = max(score, 280 + len(od_clean_dots))
                        elif len(cl_clean_dots) >= 8 and low_desc.startswith(cl_clean_dots):
                            score = max(score, 280 + len(cl_clean_dots))
                        elif len(cl) >= 3 and (cl in low_desc or low_desc in cl):
                            score = max(score, 200 + min(len(cl), len(low_desc)))
            if score > best_score:
                best_score = score
                best_lot = item
        return best_lot, count

    async def _resolve_placeholder_lot_titles(self, gk: str, ua: str) -> bool:
        """Подтягивает настоящие названия привязанных лотов, если в конфиге временно сохранено 'Лот #ID'."""
        lots = self.config.get("lot_ids") or []
        need = [x for x in lots if isinstance(x, dict) and x.get("id") and self._is_placeholder_lot_title(x.get("title") or "")]
        if not need:
            return False
        changed = False
        try:
            snap = {str(x["id"]): str(x.get("title") or x.get("description") or "") for x in self._load_cached_lots()}
        except Exception:
            snap = {}
        for item in need:
            lid = str(item["id"]).strip()
            t_snap = str(snap.get(lid) or "").strip()
            if t_snap and not self._is_placeholder_lot_title(t_snap):
                item["title"] = t_snap
                changed = True
                continue
            if not gk or not lid.isdigit():
                continue
            try:
                from bs4 import BeautifulSoup  # noqa: PLC0415
                from app.funpay_session import get_fp_direct_session  # noqa: PLC0415

                def _fetch_title() -> str:
                    sess, _ = get_fp_direct_session(gk, ua)
                    r = sess.get(f"https://funpay.com/lots/offerEdit?offer={int(lid)}", timeout=15)
                    if r.status_code == 200 and r.text:
                        sp = BeautifulSoup(r.text, "html.parser")
                        inp = sp.find("input", {"name": "fields[summary][ru]"}) or sp.find("input", {"name": "fields[summary]"})
                        if inp and inp.get("value"):
                            return str(inp["value"]).strip()
                    r2 = sess.get(f"https://funpay.com/lots/offer?id={int(lid)}", timeout=15)
                    if r2.status_code == 200 and r2.text:
                        sp2 = BeautifulSoup(r2.text, "html.parser")
                        h1 = sp2.find("h1")
                        if h1:
                            return h1.get_text(" ", strip=True)
                    return ""

                resolved = await asyncio.to_thread(_fetch_title)
                if resolved and not self._is_placeholder_lot_title(resolved):
                    item["title"] = resolved
                    changed = True
            except Exception:
                pass
        if changed:
            self._persist_all()
        return changed

    async def _fetch_order_details_safe(self, oid: str, gk: str, ua: str) -> dict[str, Any]:
        """Получает полную страницу заказа через Account.get_order или прямую сессию (даже при паузе funpay.com/)."""
        if not gk or not oid:
            return {}
        from app.core.template_vars import parse_order_html_details  # noqa: PLC0415
        from app.funpay_session import get_cached_fp_account, get_fp_account, get_fp_direct_session  # noqa: PLC0415

        order_html = ""
        short_desc = ""
        full_desc = ""
        amount_val = None
        fp_acc = get_cached_fp_account(gk, ua)

        try:
            if fp_acc is None:
                fp_acc = await asyncio.to_thread(get_fp_account, gk, ua)
            full = await asyncio.to_thread(fp_acc.get_order, oid)
            order_html = getattr(full, "html", "") or ""
            short_desc = str(getattr(full, "short_description", "") or "")
            full_desc = str(getattr(full, "full_description", "") or "")
            amount_val = getattr(full, "amount", None)
        except Exception:
            try:
                def _direct_get() -> str:
                    sess, _ = get_fp_direct_session(gk, ua)
                    r = sess.get(f"https://funpay.com/orders/{oid}/", timeout=15)
                    return r.text if r.status_code == 200 else ""

                order_html = await asyncio.to_thread(_direct_get)
            except Exception:
                order_html = ""

        parsed = parse_order_html_details(order_html, account_obj=fp_acc) if order_html else {}
        short_final = short_desc or str(parsed.get("order_title") or "")
        full_final = full_desc or str(parsed.get("order_full_desc") or "")
        extra_txt = "\n".join(filter(None, [short_final, full_final, parsed.get("order_params")]))

        page_chat_id = 0
        m_chat = re.search(r'(?:data-node|chat/\?node|name=["\']node["\'][^>]*value)=["\']?(\d+)', order_html)
        if m_chat:
            try:
                page_chat_id = int(m_chat.group(1))
            except ValueError:
                page_chat_id = 0

        page_lot_id = ""
        m_lot = re.search(r"/lots/(?:offer\?id=|offerEdit\?[^\"'>]*offer=)(\d+)", order_html)
        if m_lot:
            page_lot_id = str(m_lot.group(1))

        return {
            "short_description": short_final,
            "full_description": full_final,
            "order_title": str(parsed.get("order_title") or ""),
            "extra_txt": extra_txt,
            "amount": amount_val,
            "chat_id": page_chat_id,
            "lot_id": page_lot_id,
        }

    def _is_order_processed(self, oid: str) -> bool:
        return oid in self.orders or oid in set(self.config.get("processed_orders") or [])

    def _mark_order_processed(self, oid: str) -> None:
        processed = list(self.config.get("processed_orders") or [])
        if oid not in processed:
            processed.append(oid)
        self.config["processed_orders"] = processed[-2000:]

    async def _submit_to_smm(self, oid: str, account: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._order_lock:
            rec = self.orders.get(oid)
            if not rec:
                raise ValueError("Заказ не найден")
            if rec.get("status") in ("in_progress", "completed", "processing"):
                return rec

            slot = self._resolve_active_slot(rec.get("api_slot"))
            rec["api_slot"] = slot
            service_id = int(rec.get("service_id") or 0)
            link = str(rec.get("link") or "").strip()
            amount = max(1, int(rec.get("amount") or 1))
            if not service_id or not link:
                rec["status"] = "failed"
                rec["error"] = "Не указан Service ID или ссылка."
                rec["updated_at"] = int(time.time())
                self._persist_all()
                return rec

            cli = self._client(slot)
            if not cli.configured:
                rec["status"] = "failed"
                rec["error"] = f"Не настроен {'API 2' if slot == 'api2' else 'API 1'}."
                rec["updated_at"] = int(time.time())
                self._persist_all()
                self._add_log(f"Заказ #{oid}: ошибка — {rec['error']}", "ERROR")
                return rec

            notify_bal_before = bool(self.config.get("notify_balance_before"))
            bal_before_task: asyncio.Task | None = None
            if notify_bal_before:
                async def _notify_bal_before_bg() -> None:
                    try:
                        b = await cli.get_balance()
                        await self._notify_tg(f"💰 <b>AutoSMM ({slot.upper()})</b> баланс до заказа #{html.escape(oid)}: <code>{b['balance']} {html.escape(b['currency'])}</code>")
                    except Exception:
                        pass

                bal_before_task = asyncio.create_task(_notify_bal_before_bg())

            rec["status"] = "processing"
            rec["error"] = ""
            rec["updated_at"] = int(time.time())
            self._persist_all()

            cid = int(rec.get("buyer_chat_id") or 0)
            try:
                smm_id = await cli.create_order(service_id, link, amount)
            except Exception as exc:
                err_str = str(exc)
                rec["status"] = "failed"
                rec["error"] = err_str
                rec["updated_at"] = int(time.time())
                self._persist_all()
                self._add_log(f"Заказ #{oid}: ошибка SMM — {err_str}", "ERROR")
                if cid and not oid.startswith("MANUAL"):
                    await self._send_fp_chat(cid, f"❌ Ошибка при создании заказа накрутки: {err_str}", account)
                if self.config.get("notify_error_order", True):
                    asyncio.create_task(
                        self._notify_tg(
                            f"❌ <b>AutoSMM: ошибка создания #{html.escape(oid)}</b>\n"
                            f"Сервис: <code>{slot.upper()} / {service_id}</code>\n"
                            f"Причина: <code>{html.escape(err_str)}</code>"
                        )
                    )
                if self.config.get("auto_refund_on_error") and not oid.startswith("MANUAL"):
                    if await self._refund_fp_order(oid, account):
                        rec["refunded"] = True
                        self._persist_all()
                        self._add_log(f"Заказ #{oid}: выполнен автовозврат средств")
                return rec

            # Успешное создание заказа на SMM-панели — сразу отвечаем покупателю, не задерживаясь на статистике и Telegram
            rec["smm_order_id"] = smm_id
            rec["status"] = "in_progress"
            rec["remains"] = amount
            rec["updated_at"] = int(time.time())
            self._persist_all()
            self._add_log(f"Заказ #{oid}: запущена накрутка SMM #{smm_id} (сервис {service_id}, кол-во {amount})")

            if cid and not oid.startswith("MANUAL") and not rec.get("created_sent"):
                if await self._send_fp_chat(cid, self._render_tpl("created", rec), account):
                    rec["created_sent"] = True
                    self._persist_all()

            async def _fetch_bal_and_status() -> None:
                if bal_before_task is not None:
                    try:
                        await bal_before_task
                    except Exception:
                        pass
                try:
                    st, bal = await asyncio.gather(
                        cli.get_order_status(smm_id),
                        cli.get_balance(),
                    )
                    rec["charge"] = float(st.get("charge") or 0.0)
                    rec["start_count"] = int(st.get("start_count") or 0)
                    rec["remains"] = int(st.get("remains") or amount)
                    rec["smm_status"] = str(st.get("status") or "Pending")
                    self._last_balances[slot] = bal
                    rec["smm_currency"] = bal.get("currency") or st.get("currency") or "USD"
                    rec["profit_rub"] = await self._calc_profit_rub(
                        float(rec.get("price") or 0.0),
                        float(rec["charge"]),
                        str(rec["smm_currency"]),
                    )
                    self._persist_all()
                except Exception:
                    pass

            await _fetch_bal_and_status()

            if self.config.get("notify_new_order", True):
                bal_txt = ""
                if self.config.get("notify_balance_after", True) and isinstance(self._last_balances.get(slot), dict):
                    b_info = self._last_balances[slot]
                    if "balance" in b_info:
                        bal_txt = f"\n💰 Остаток {slot.upper()}: <code>{b_info['balance']} {html.escape(str(b_info.get('currency') or ''))}</code>"
                tg_coro = self._notify_tg(
                    f"✅ <b>AutoSMM: создан заказ</b>\n\n"
                    f"🆔 FunPay: <code>#{html.escape(oid)}</code> | SMM: <code>{html.escape(smm_id)}</code>\n"
                    f"👤 Покупатель: <code>{html.escape(str(rec.get('buyer_username') or '—'))}</code>\n"
                    f"🎯 Сервис: <code>{slot.upper()} #{service_id}</code> × <code>{amount}</code>\n"
                    f"💵 Сумма: <code>{rec.get('price') or 0} ₽</code> | Прибыль: <code>{rec.get('profit_rub') or 0} ₽</code>\n"
                    f"🔗 Ссылка: <code>{html.escape(link)}</code>{bal_txt}"
                )
                bg_set = getattr(self, "_bg_tasks", None)
                if bg_set is None:
                    bg_set = set()
                    self._bg_tasks = bg_set
                t_bg = asyncio.create_task(tg_coro)
                bg_set.add(t_bg)
                t_bg.add_done_callback(bg_set.discard)
            return rec

    async def manual_create_order(self, service_id: int, link: str, quantity: int, api_slot: str = "api1") -> dict[str, Any]:
        slot = self._resolve_active_slot(api_slot)
        links = extract_links(link)
        if not links:
            raise ValueError("Укажите корректную http/https ссылку")
        qty = int(quantity)
        if qty <= 0 or int(service_id) <= 0:
            raise ValueError("Service ID и количество должны быть больше 0")
        oid = f"MANUAL-{int(time.time())}"
        now = int(time.time())
        self.orders[oid] = {
            "order_id": oid,
            "buyer_username": "Ручной запуск",
            "buyer_chat_id": 0,
            "description": f"Ручная накрутка #{service_id}",
            "price": 0.0,
            "currency": "₽",
            "api_slot": slot,
            "service_id": int(service_id),
            "amount": qty,
            "link": links[0],
            "status": "pending",
            "smm_order_id": "",
            "smm_status": "",
            "remains": qty,
            "start_count": 0,
            "charge": 0.0,
            "smm_currency": "",
            "profit_rub": 0.0,
            "recreate_count": 0,
            "error": "",
            "created_at": now,
            "updated_at": now,
        }
        self._persist_all()
        return await self._submit_to_smm(oid)

    async def submit_order_link(self, oid: str, link: str, auto_start: bool = True) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            raise ValueError("Заказ не найден")
        if rec.get("status") in ("in_progress", "completed", "processing"):
            raise ValueError(f"Заказ #{oid} уже в статусе {rec.get('status')}")
        links = extract_links(link)
        if not links:
            raise ValueError("Некорректная http/https ссылка")
        rec["link"] = links[0]
        rec["status"] = "pending"
        rec["error"] = ""
        rec["updated_at"] = int(time.time())
        self._persist_all()
        return await self._submit_to_smm(oid) if auto_start else rec

    async def check_order_now(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec or not rec.get("smm_order_id"):
            raise ValueError("У заказа нет ID в SMM-панели")
        await self._poll_single_order(rec)
        return rec

    async def refill_order_now(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec or not rec.get("smm_order_id"):
            raise ValueError("У заказа нет ID в SMM-панели")
        slot = str(rec.get("api_slot") or "api1")
        cli = self._client(slot)
        res = await cli.refill_order(rec["smm_order_id"])
        rec["refill_requested_at"] = int(time.time())
        self._persist_all()
        self._add_log(f"Заказ #{oid} (SMM #{rec['smm_order_id']}): отправлен запрос на рефилл ({res})")
        return {"ok": True, "refill": res, "state": self.get_state()}

    async def cancel_order_now(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec or not rec.get("smm_order_id"):
            raise ValueError("У заказа нет ID в SMM-панели")
        slot = str(rec.get("api_slot") or "api1")
        cli = self._client(slot)
        res = await cli.cancel_order(rec["smm_order_id"])
        self._add_log(f"Заказ #{oid} (SMM #{rec['smm_order_id']}): отправлен запрос на отмену ({res})")
        return {"ok": True, "cancel": res, "state": self.get_state()}

    def clear_orders(self, mode: str = "done") -> int:
        if mode == "all":
            keep = {k: v for k, v in self.orders.items() if v.get("status") in ("in_progress", "processing")}
        else:
            keep = {
                k: v
                for k, v in self.orders.items()
                if v.get("status") not in ("completed", "failed", "canceled", "refunded")
            }
        removed = len(self.orders) - len(keep)
        self.orders = keep
        self._persist_all()
        return removed

    # --------------------------------------------------------------- Active Monitor
    async def _poll_single_order(self, rec: dict[str, Any]) -> None:
        smm_id = str(rec.get("smm_order_id") or "").strip()
        oid = str(rec.get("order_id") or "")
        if not smm_id:
            return
        slot = str(rec.get("api_slot") or "api1")
        cli = self._client(slot)
        if not cli.configured:
            return

        st = await cli.get_order_status(smm_id)
        raw_status = str(st.get("status") or "").strip()
        low_status = raw_status.lower()
        remains = int(st.get("remains") or 0)
        rec["smm_status"] = raw_status
        rec["remains"] = remains
        rec["start_count"] = int(st.get("start_count") or rec.get("start_count") or 0)
        if st.get("charge"):
            rec["charge"] = float(st["charge"])
            rec["profit_rub"] = await self._calc_profit_rub(
                float(rec.get("price") or 0.0),
                float(rec["charge"]),
                str(rec.get("smm_currency") or st.get("currency") or "USD"),
            )
        rec["updated_at"] = int(time.time())
        cid = int(rec.get("buyer_chat_id") or 0)

        if low_status == "completed":
            rec["status"] = "completed"
            rec["remains"] = 0
            self._persist_all()
            self._add_log(f"Заказ #{oid} (SMM #{smm_id}): выполнен")
            if cid and not oid.startswith("MANUAL") and not rec.get("completion_sent"):
                if await self._send_fp_chat(cid, self._render_tpl("completed", rec)):
                    rec["completion_sent"] = True
                    self._persist_all()
            return

        if low_status in ("canceled", "cancelled", "refunded"):
            rec["status"] = "canceled"
            self._persist_all()
            self._add_log(f"Заказ #{oid} (SMM #{smm_id}): отменён панелью ({raw_status})", "WARN")
            if cid and not oid.startswith("MANUAL") and not rec.get("cancel_sent"):
                if await self._send_fp_chat(cid, self._render_tpl("canceled", rec)):
                    rec["cancel_sent"] = True
            if self.config.get("auto_refund_on_error") and not rec.get("refunded") and not oid.startswith("MANUAL"):
                if await self._refund_fp_order(oid):
                    rec["refunded"] = True
            self._persist_all()
            return

        if low_status == "partial":
            recreates = int(rec.get("recreate_count") or 0)
            max_recreates = max(1, int(self.config.get("max_recreate_attempts") or 3))
            if self.config.get("auto_recreate_partial") and remains > 0 and recreates < max_recreates:
                try:
                    new_smm_id = await cli.create_order(int(rec["service_id"]), str(rec["link"]), remains)
                    rec["recreate_count"] = recreates + 1
                    rec["smm_order_id"] = new_smm_id
                    rec["status"] = "in_progress"
                    rec["smm_status"] = "Pending (recreated)"
                    self._persist_all()
                    self._add_log(f"Заказ #{oid}: Partial остаток {remains} пересоздан -> SMM #{new_smm_id}")
                    if cid and not oid.startswith("MANUAL"):
                        await self._send_fp_chat(cid, self._render_tpl("partial", rec, new_smm_order_id=new_smm_id, remains=remains))
                    return
                except Exception as r_exc:
                    self._add_log(f"Заказ #{oid}: не удалось пересоздать Partial ({r_exc})", "ERROR")

            rec["status"] = "partial"
            self._persist_all()
            self._add_log(f"Заказ #{oid} (SMM #{smm_id}): Partial (остаток {remains})", "WARN")
            return

        self._persist_all()

    async def poll_active_orders(self) -> None:
        now = int(time.time())
        gk, ua = await self._get_fp_auth()
        acc_stub = {"golden_key": gk, "user_agent": ua}

        # Повторная отправка welcome / confirm для заказов, у которых чат ещё не был доставлен (например при 429 или поиске chat_id)
        for rec in list(self.orders.values()):
            age = now - int(rec.get("created_at") or 0)
            if age > 86400:
                continue
            st = rec.get("status")
            need_welcome = st == "await_link" and not rec.get("welcome_sent")
            need_confirm = st == "await_confirm" and not rec.get("confirm_sent")
            if not need_welcome and not need_confirm:
                continue
            cid = int(rec.get("buyer_chat_id") or 0)
            if not cid and rec.get("buyer_username"):
                cid = await self._resolve_chat_id(str(rec["buyer_username"]), acc_stub)
                if cid:
                    rec["buyer_chat_id"] = cid
                    self._persist_all()
            if cid:
                tpl_key = "welcome" if need_welcome else "confirm"
                if await self._send_fp_chat(cid, self._render_tpl(tpl_key, rec), acc_stub):
                    if need_welcome:
                        rec["welcome_sent"] = True
                    else:
                        rec["confirm_sent"] = True
                    rec["updated_at"] = now
                    self._persist_all()
                    self._add_log(f"Заказ #{rec.get('order_id')}: повторная отправка {tpl_key} покупателю {rec.get('buyer_username')} выполнена")

        active = [rec for rec in list(self.orders.values()) if rec.get("status") == "in_progress" and rec.get("smm_order_id")]
        for rec in active:
            try:
                await self._poll_single_order(rec)
            except Exception as exc:
                self._add_log(f"Ошибка опроса SMM #{rec.get('smm_order_id')}: {exc}", "WARN")

        # Опциональный авто-рефилл для завершённых за последние 48ч (раз в 6 часов)
        if self.config.get("auto_refill"):
            for rec in list(self.orders.values()):
                if rec.get("status") != "completed" or not rec.get("smm_order_id"):
                    continue
                age = now - int(rec.get("created_at") or 0)
                since_refill = now - int(rec.get("refill_requested_at") or 0)
                if age <= 172800 and age >= 3600 and since_refill >= 21600:
                    try:
                        await self._client(str(rec.get("api_slot") or "api1")).refill_order(rec["smm_order_id"])
                        rec["refill_requested_at"] = now
                        self._persist_all()
                    except Exception:
                        pass

    # --------------------------------------------------------------- Events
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
            await self._handle_order_event(data.get("order") or {}, acc, notify_buyer=True)
        elif etype == "sync_paid_orders":
            orders = data.get("orders") or []
            if not self._initial_sync_done:
                self._initial_sync_done = True
                now_utc_ts = time.time()
                processed_set = set(self.config.get("processed_orders") or [])
                for o in orders:
                    oid = str(o.get("order_id") or "").lstrip("#").strip()
                    if not oid:
                        continue
                    self._seeded_orders.add(oid)
                    st_up = str(o.get("status") or "").upper()
                    # Если заказ оплачен в последние 15 минут (например, во время обновления/перезапуска) и не обработан — подхватываем (как RentSteam)
                    if "PAID" in st_up and oid not in processed_set and oid not in self.orders:
                        is_fresh = False
                        if o.get("date_iso"):
                            try:
                                odt = datetime.fromisoformat(str(o["date_iso"]))
                                is_fresh = (now_utc_ts - odt.timestamp()) <= 900
                            except Exception:
                                is_fresh = False
                        if is_fresh:
                            await self._handle_order_event(o, acc, notify_buyer=True)
                return
            for o in orders:
                oid = str(o.get("order_id") or "").lstrip("#").strip()
                st_up = str(o.get("status") or "").upper()
                if "REFUND" in st_up and oid:
                    await self._handle_refund_order(oid)
                    continue
                if not oid or oid in self._seeded_orders:
                    continue
                self._seeded_orders.add(oid)
                if "PAID" in st_up:
                    await self._handle_order_event(o, acc, notify_buyer=True)
        elif etype == "order_refunded":
            order = data.get("order") or data
            oid = str(order.get("order_id") or "").lstrip("#").strip()
            if oid:
                await self._handle_refund_order(oid)
        elif etype == "new_message":
            await self._handle_chat_message(data, acc)

    async def _handle_refund_order(self, oid: str) -> None:
        rec = self.orders.get(oid)
        if not rec or rec.get("status") in ("completed", "in_progress", "refunded"):
            return
        rec["status"] = "refunded"
        rec["refunded"] = True
        rec["error"] = "Заказ возвращён на FunPay"
        rec["updated_at"] = int(time.time())
        self._persist_all()
        self._add_log(f"Заказ #{oid}: возврат на FunPay (отмена ожидания ссылки)")

    async def _handle_order_event(self, o: dict[str, Any], acc: dict[str, Any], *, notify_buyer: bool = True) -> None:
        oid = str(o.get("order_id") or "").lstrip("#").strip()
        if not oid or self._is_order_processed(oid):
            return
        st = str(o.get("status") or "").upper()
        if "PAID" not in st or "REFUND" in st or "CLOSED" in st:
            return

        matched_lot, count = self._match_bound_lot(o)
        desc = str(o.get("description") or "").strip()
        full_desc_hint = str(o.get("full_description") or "")

        api_slot: str | None = (matched_lot or {}).get("api_slot")
        service_id: int | None = (matched_lot or {}).get("service_id")
        multiplier: int = max(1, int((matched_lot or {}).get("multiplier") or 1))
        found_links = [u for u in extract_links(f"{desc}\n{full_desc_hint}") if not is_funpay_link(u)]

        if not service_id or not found_links:
            t_slot, t_sid, t_mult = parse_smm_description_tags(f"{desc}\n{full_desc_hint}")
            if not service_id and t_sid:
                api_slot, service_id, multiplier = t_slot or "api1", t_sid, t_mult

        gk_ord = str(acc.get("golden_key") or "").strip()
        ua_ord = str(acc.get("user_agent") or "").strip()
        if not gk_ord:
            gk_ord, ua_ord = await self._get_fp_auth()

        # Если лоты были привязаны только по ID ("Лот #56436116") — сначала догружаем их настоящие названия
        if not service_id and (self.config.get("lot_ids") or []) and gk_ord:
            if await self._resolve_placeholder_lot_titles(gk_ord, ua_ord):
                matched_lot, count = self._match_bound_lot(o)
                if matched_lot and matched_lot.get("service_id"):
                    api_slot = matched_lot.get("api_slot")
                    service_id = matched_lot.get("service_id")
                    multiplier = max(1, int(matched_lot.get("multiplier") or 1))

        details: dict[str, Any] = {}
        # Добираем подробности заказа с FunPay (ID:/ID2:/#Quan:, несокращённое название лота, chat_id, ссылка из формы заказа)
        if (not service_id or (not found_links and matched_lot is not None) or not o.get("buyer_chat_id")) and gk_ord:
            details = await self._fetch_order_details_safe(oid, gk_ord, ua_ord)
            if details:
                if details.get("amount"):
                    count = max(1, int(details["amount"]))
                if not service_id:
                    re_lot, re_cnt = self._match_bound_lot(
                        o,
                        extra_descriptions=[details.get("short_description") or "", details.get("order_title") or ""],
                        extra_lot_id=details.get("lot_id") or None,
                    )
                    if re_lot and re_lot.get("service_id"):
                        matched_lot = re_lot
                        count = max(count, re_cnt)
                        api_slot = matched_lot.get("api_slot")
                        service_id = matched_lot.get("service_id")
                        multiplier = max(1, int(matched_lot.get("multiplier") or 1))
                if not service_id and details.get("extra_txt"):
                    t_slot, t_sid, t_mult = parse_smm_description_tags(details["extra_txt"])
                    if t_sid:
                        api_slot, service_id, multiplier = t_slot or "api1", t_sid, t_mult
                if not found_links and details.get("extra_txt"):
                    found_links = [u for u in extract_links(details["extra_txt"]) if not is_funpay_link(u)]

        # Если лот не привязан и нигде не найдены теги ID:/ID2: -> молча игнорируем посторонний заказ (с логом при наличии привязок)
        if not service_id:
            if self.config.get("lot_ids"):
                self._add_log(
                    f"Заказ #{oid} («{desc[:65]}»): пропущен — не совпал с привязанными лотами ({len(self.config['lot_ids'])} шт.) и без тега ID:",
                    "INFO",
                )
            return

        total_amount = max(1, int(count)) * max(1, int(multiplier))
        buyer = str(o.get("buyer") or "").strip()
        cid = int(o.get("buyer_chat_id") or details.get("chat_id") or 0)
        if not cid and buyer:
            cid = await self._resolve_chat_id(buyer, acc)

        now = int(time.time())
        self._mark_order_processed(oid)

        link = found_links[0] if found_links else ""

        require_conf = bool(self.config.get("require_confirmation", True))
        if not link:
            status_init = "await_link"
        elif require_conf:
            status_init = "await_confirm"
        else:
            status_init = "pending"

        self.orders[oid] = {
            "order_id": oid,
            "buyer_username": buyer,
            "buyer_chat_id": cid,
            "description": desc,
            "price": float(o.get("price") or 0.0),
            "currency": str(o.get("currency") or "₽"),
            "api_slot": api_slot or "api1",
            "service_id": int(service_id),
            "service_name": str((matched_lot or {}).get("service_name") or ""),
            "refill_supported": (matched_lot or {}).get("refill_supported"),
            "amount": total_amount,
            "link": link,
            "status": status_init,
            "smm_order_id": "",
            "smm_status": "",
            "remains": total_amount,
            "start_count": 0,
            "charge": 0.0,
            "smm_currency": "",
            "profit_rub": 0.0,
            "recreate_count": 0,
            "error": "",
            "welcome_sent": False,
            "confirm_sent": False,
            "created_sent": False,
            "completion_sent": False,
            "cancel_sent": False,
            "created_at": now,
            "updated_at": now,
        }
        self._persist_all()

        if status_init == "pending":
            await self._submit_to_smm(oid, acc)
            return

        if status_init == "await_confirm":
            if cid and notify_buyer and await self._send_fp_chat(cid, self._render_tpl("confirm", self.orders[oid]), acc):
                self.orders[oid]["confirm_sent"] = True
                self._persist_all()
                self._add_log(f"Заказ #{oid}: ссылка найдена, запрошено подтверждение (+/-)")
            else:
                self._add_log(f"Заказ #{oid}: не удалось сразу отправить запрос подтверждения (cid={cid}), повторим автоматически", "WARN")
            return

        if status_init == "await_link":
            if cid and notify_buyer and await self._send_fp_chat(cid, self._render_tpl("welcome", self.orders[oid]), acc):
                self.orders[oid]["welcome_sent"] = True
                self._persist_all()
                self._add_log(f"Заказ #{oid} ({total_amount} шт., {api_slot or 'api1'} #{service_id}): запрошена ссылка у {buyer}")
            else:
                self._add_log(f"Заказ #{oid}: чат покупателя {buyer} пока не найден/ошибка отправки (cid={cid}), повторим автоматически", "WARN")

    @staticmethod
    def _cmd_status_label(rec: dict[str, Any]) -> str:
        st = str(rec.get("status") or "").lower()
        mapping = {
            "await_link": "Ждёт ссылку",
            "await_confirm": "Ждёт +",
            "pending": "В очереди",
            "processing": "Запускается",
            "in_progress": "В работе",
            "completed": "Выполнен",
            "partial": "Частично",
            "canceled": "Отменён",
            "refunded": "Возврат",
            "failed": "Ошибка",
        }
        return mapping.get(st, st or "—")

    @staticmethod
    def _format_cmd_order_line(idx: int, rec: dict[str, Any], cmd_prefix: str) -> str:
        oid = str(rec.get("order_id") or "").lstrip("#").strip()
        title = str(rec.get("service_name") or rec.get("description") or "Услуга").strip()[:36]
        amt = rec.get("amount") or 0
        link_short = str(rec.get("link") or "").replace("https://", "").replace("http://", "").strip()
        if len(link_short) > 32:
            link_short = link_short[:30] + "…"
        link_part = f" · {link_short}" if link_short else ""
        smm_part = f" (SMM #{rec['smm_order_id']})" if rec.get("smm_order_id") else ""
        st_ru = AutoSmmPlugin._cmd_status_label(rec)
        return f"{idx}) {cmd_prefix} {oid} — {title} · {amt} шт.{link_part} · {st_ru}{smm_part}"

    @staticmethod
    def _resolve_buyer_order(
        my_orders: list[dict[str, Any]],
        raw_arg: str,
        *,
        require_order_id: bool = False,
        last_choices: list[str] | None = None,
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """Подбирает конкретный заказ покупателя по FunPay ID, SMM ID, индексу, услуге, ссылке или названию."""
        if not my_orders:
            return None, "none", []
        arg = str(raw_arg or "").strip()
        # Снимаем лишние слова "заказ #..." / "order ..." в начале аргумента
        arg = re.sub(r"^(?:заказ|order|id|№)\s*[:#-]?\s*", "", arg, flags=re.IGNORECASE).strip()
        if not arg:
            if require_order_id:
                return None, "need_order_id", my_orders
            return (my_orders[0], "exact", [my_orders[0]]) if len(my_orders) == 1 else (None, "ambiguous", my_orders)

        clean = arg.lstrip("#№").strip()
        low = clean.lower()

        # 1. Точное совпадение по FunPay Order ID (#TWYXFXJQ / TWYXFXJQ)
        for r in my_orders:
            if str(r.get("order_id") or "").lstrip("#").strip().lower() == low:
                return r, "exact", [r]
        # 2. Точное совпадение по SMM ID
        for r in my_orders:
            if str(r.get("smm_order_id") or "").lstrip("#").strip() == clean:
                return r, "exact", [r]
        # 3. Совпадение по ID услуги (Service ID на сайте)
        if clean.isdigit():
            by_svc = [r for r in my_orders if int(r.get("service_id") or 0) == int(clean)]
            if len(by_svc) == 1:
                return by_svc[0], "exact", by_svc
            if len(by_svc) > 1:
                return None, "ambiguous", by_svc
            # 3б. Если передан номер из последнего списка (1..len(last_choices))
            num = int(clean)
            if last_choices and 1 <= num <= len(last_choices):
                picked_oid = str(last_choices[num - 1]).lstrip("#").strip().lower()
                for r in my_orders:
                    if str(r.get("order_id") or "").lstrip("#").strip().lower() == picked_oid:
                        return r, "exact", [r]
        # 4. Совпадение по ссылке или названию услуги / лота
        matched = [
            r for r in my_orders
            if low in f"{r.get('link') or ''} {r.get('service_name') or ''} {r.get('description') or ''}".lower()
        ]
        if len(matched) == 1:
            return matched[0], "exact", matched
        if len(matched) > 1:
            return None, "ambiguous", matched
        return None, "not_found", []

    async def _handle_buyer_command(self, cid: int, author: str, text: str, acc: dict[str, Any]) -> bool:
        norm_text = re.sub(r"^\s*([!/#]+)\s+", r"\1", str(text or "").strip())
        parts = norm_text.split(maxsplit=1)
        if not parts:
            return False
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        custom_refill = str(self.config.get("refill_command") or "!рефилл").strip().lower()
        refill_cmds = {"!рефилл", "#рефилл", "!refill", "#refill", custom_refill}
        status_cmds = {"!статус", "#статус", "!инфо", "#инфо", "!status", "#status"}
        list_cmds = {"!заказы", "#заказы", "!моизаказы", "#моизаказы", "!orders", "#orders"}
        is_refill = cmd in refill_cmds
        is_status = cmd in status_cmds
        is_list = cmd in list_cmds
        if not is_refill and not is_status and not is_list:
            return False
        if is_refill and not self.config.get("refill_command_enabled", True):
            return False

        now_ts = time.time()
        cmd_kind = "refill" if is_refill else ("list" if is_list else "status")
        cd_key = (cid, cmd_kind)
        if not is_refill and now_ts - self._cmd_cooldowns.get(cd_key, 0.0) < 2.0:
            return True
        if is_refill and not arg and now_ts - self._cmd_cooldowns.get((cid, "refill_empty"), 0.0) < 2.0:
            return True

        # Ищем все заказы строго ЭТОГО чата/покупателя (защита от просмотра и рефилла чужих заказов!)
        my_all_orders = sorted(
            [
                r for r in self.orders.values()
                if (
                    (r.get("buyer_chat_id") and int(r["buyer_chat_id"]) == cid)
                    or (author and str(r.get("buyer_username") or "").lower() == author.lower())
                )
            ],
            key=lambda x: (int(x.get("created_at") or 0), int(x.get("updated_at") or 0)),
            reverse=True,
        )

        refill_cmd_disp = str(self.config.get("refill_command") or "!рефилл").strip() or "!рефилл"

        if is_list:
            self._cmd_cooldowns[cd_key] = now_ts
            if not my_all_orders:
                await self._send_fp_chat(cid, "⚠️ В этом чате пока нет ваших заказов накрутки.", acc)
                return True
            shown = my_all_orders[:8]
            self._last_cmd_choices[cid] = (now_ts, [str(r.get("order_id") or "") for r in shown])
            lines = [self._format_cmd_order_line(idx, r, "!статус") for idx, r in enumerate(shown, 1)]
            extra_note = f"\nПоказаны последние {len(shown)} из {len(my_all_orders)} заказов." if len(my_all_orders) > len(shown) else ""
            first_oid = str(shown[0].get("order_id") or "").lstrip("#").strip()
            await self._send_fp_chat(
                cid,
                f"📋 Ваши заказы ({len(my_all_orders)} шт.):\n\n"
                + "\n".join(lines)
                + extra_note
                + f"\n\n💡 Проверка статуса: !статус {first_oid}"
                + (f"\n♻️ Рефилл (если есть списания): {refill_cmd_disp} {first_oid}" if self.config.get("refill_command_enabled", True) else ""),
                acc,
            )
            return True

        # Без аргумента для !рефилл сначала рассматриваем заказы, уже запущенные в SMM
        smm_orders = [r for r in my_all_orders if r.get("smm_order_id")]
        search_pool = my_all_orders if arg else (smm_orders if (is_refill and smm_orders) else my_all_orders)

        saved_ts, saved_list = self._last_cmd_choices.get(cid, (0.0, []))
        active_choices = saved_list if (now_ts - saved_ts) < 600.0 else []
        strict_order_id = bool(self.config.get("require_order_id_in_cmd", False))

        target, reason, candidates = self._resolve_buyer_order(
            search_pool,
            arg,
            require_order_id=strict_order_id,
            last_choices=active_choices,
        )
        if is_refill and reason == "ambiguous" and candidates:
            refillable = [r for r in candidates if r.get("smm_order_id")]
            if len(refillable) == 1 and not strict_order_id:
                target, reason, candidates = refillable[0], "exact", refillable
            elif refillable:
                candidates = refillable
        if reason in ("ambiguous", "need_order_id"):
            if is_refill and not arg:
                self._cmd_cooldowns[(cid, "refill_empty")] = now_ts
            cmd_ex = refill_cmd_disp if is_refill else "!статус"
            shown = (candidates or search_pool)[:8]
            self._last_cmd_choices[cid] = (now_ts, [str(r.get("order_id") or "") for r in shown])
            lines = [self._format_cmd_order_line(idx, r, cmd_ex) for idx, r in enumerate(shown, 1)]
            first_oid = str(shown[0].get("order_id") or "").lstrip("#").strip()
            first_smm = str(shown[0].get("smm_order_id") or "").strip()
            smm_hint = f" или SMM ID ({cmd_ex} {first_smm})" if first_smm else ""
            header = (
                "📌 Укажите номер заказа после команды:"
                if reason == "need_order_id" and len(shown) == 1
                else f"📋 Найдено заказов: {len(candidates or search_pool)} — уточните, какой именно:"
            )
            await self._send_fp_chat(
                cid,
                f"{header}\n\n"
                + "\n".join(lines)
                + f"\n\n💡 Напишите: {cmd_ex} {first_oid}, номер из списка ({cmd_ex} 1){smm_hint}.",
                acc,
            )
            return True
        if not target:
            if not my_all_orders:
                await self._send_fp_chat(cid, "⚠️ В этом чате пока нет ваших заказов накрутки.", acc)
            else:
                cmd_ex = refill_cmd_disp if is_refill else "!статус"
                sample_oid = str(my_all_orders[0].get("order_id") or "").lstrip("#").strip()
                await self._send_fp_chat(
                    cid,
                    f"⚠️ Заказ по «{arg}» не найден среди ваших покупок в этом чате.\n"
                    f"Проверьте список ваших заказов командой !заказы или укажите номер заказа (напр. {cmd_ex} {sample_oid}).",
                    acc,
                )
            return True

        fp_oid = str(target.get("order_id") or "").lstrip("#").strip()
        smm_id = str(target.get("smm_order_id") or "").strip()

        # Если заказ есть на FunPay, но ещё не запущен на SMM-панели — даём точный ответ именно по этому заказу!
        if not smm_id:
            st_cur = str(target.get("status") or "").lower()
            if st_cur == "await_link":
                await self._send_fp_chat(cid, f"⏳ Заказ #{fp_oid} оплачен и ждёт вашу ссылку — отправьте её одним сообщением.", acc)
            elif st_cur == "await_confirm":
                await self._send_fp_chat(cid, f"⏳ Заказ #{fp_oid}: ссылка получена ({target.get('link') or ''}) — отправьте + для старта или - для отмены.", acc)
            elif st_cur == "refunded":
                await self._send_fp_chat(cid, f"↩️ По заказу #{fp_oid} уже выполнен возврат средств.", acc)
            elif st_cur == "canceled":
                await self._send_fp_chat(cid, f"❌ Заказ #{fp_oid} отменён.", acc)
            elif st_cur == "failed":
                err_note = str(target.get("error") or "ошибка запуска на панели")
                await self._send_fp_chat(cid, f"❌ Заказ #{fp_oid} не удалось запустить: {err_note}", acc)
            else:
                await self._send_fp_chat(cid, f"🔄 Заказ #{fp_oid} сейчас передаётся в работу, повторите через пару секунд.", acc)
            return True

        slot = self._resolve_active_slot(target.get("api_slot"))
        cli = self._client(slot)
        svc_id = target.get("service_id")
        svc_name = str(target.get("service_name") or "").strip()
        svc_label = f"#{svc_id} ({svc_name})" if svc_name else f"#{svc_id}"

        if is_refill:
            order_cd_key = (cid, "refill_order", fp_oid)
            if now_ts - self._cmd_cooldowns.get(order_cd_key, 0.0) < 10.0:
                await self._send_fp_chat(cid, f"⏳ Рефилл по заказу #{fp_oid} уже только что запрошен — подождите несколько секунд.", acc)
                return True
            self._cmd_cooldowns[order_cd_key] = now_ts
            if target.get("refill_supported") is False:
                await self._send_fp_chat(cid, f"⚠️ Для заказа #{fp_oid} (услуга {svc_label}) рефилл не поддерживается SMM-панелью.", acc)
                return True
            try:
                await cli.refill_order(smm_id)
                target["refill_requested_at"] = int(now_ts)
                self._persist_all()
                self._add_log(f"Покупатель {author} запросил рефилл заказа #{fp_oid} (SMM #{smm_id}, услуга {svc_label})")
                await self._send_fp_chat(
                    cid,
                    f"✅ Запрос на рефилл отправлен!\n"
                    f"📦 Заказ #{fp_oid} · SMM #{smm_id}\n"
                    f"🎯 Услуга: {svc_label}\n"
                    f"🔗 {target.get('link') or ''}",
                    acc,
                )
                asyncio.create_task(
                    self._notify_tg(
                        f"♻️ <b>AutoSMM: запрос рефилла от покупателя</b>\n"
                        f"Заказ: <code>#{html.escape(fp_oid)}</code> | SMM: <code>{html.escape(smm_id)}</code>\n"
                        f"Услуга: <code>{html.escape(svc_label)}</code> ({html.escape(slot.upper())})\n"
                        f"Покупатель: <code>{html.escape(author or '—')}</code>"
                    )
                )
            except Exception as exc:
                await self._send_fp_chat(cid, f"🔴 Не удалось выполнить рефилл для заказа #{fp_oid} (SMM #{smm_id}): {exc}", acc)
            return True

        try:
            self._cmd_cooldowns[cd_key] = now_ts
            st = await cli.get_order_status(smm_id)
            start_disp = "*" if int(st.get("start_count") or 0) == 0 else str(st["start_count"])
            link_line = f"🔗 {target['link']}\n" if target.get("link") else ""
            msg = (
                f"📈 Статус заказа #{fp_oid} (SMM #{smm_id})\n"
                f"🎯 Услуга: {svc_label}\n"
                f"{link_line}"
                f"• Статус: {st['status']}\n"
                f"• Было: {start_disp}\n"
                f"• Осталось выполнить: {st['remains']}"
            )
            await self._send_fp_chat(cid, msg, acc)
        except Exception:
            await self._send_fp_chat(cid, f"🔴 Не удалось получить статус заказа #{fp_oid} (SMM #{smm_id}).", acc)
        return True

    async def _handle_chat_message(self, data: dict[str, Any], acc: dict[str, Any]) -> None:
        if data.get("is_my_purchase_chat"):
            return
        ch = data.get("chat") or {}
        cid = int(ch.get("chat_id") or 0)
        text = str(ch.get("last_message") or "").strip()
        author = str(ch.get("author") or ch.get("name") or "").strip()
        bot_name = str(acc.get("username") or "").strip()
        if not cid or not text:
            return
        if bot_name and author.lower() == bot_name.lower():
            return
        if "funpay" in author.lower() or author.lower() in ("система", "support"):
            return
        if is_noise_message(text, bot_name):
            return

        now_ts = time.time()
        msg_key = f"{cid}:{text[:120]}"
        if now_ts - self._recent_chat_msgs.get(msg_key, 0.0) < 15.0:
            return
        self._recent_chat_msgs[msg_key] = now_ts
        if len(self._recent_chat_msgs) > 500:
            cutoff = now_ts - 60.0
            self._recent_chat_msgs = {k: v for k, v in self._recent_chat_msgs.items() if v >= cutoff}

        if await self._handle_buyer_command(cid, author, text, acc):
            return

        submit_oid: str | None = None
        async with self._chat_lock:
            waiting = sorted(
                [
                    rec for rec in self.orders.values()
                    if rec.get("status") in ("await_link", "await_confirm")
                    and (
                        (rec.get("buyer_chat_id") and int(rec["buyer_chat_id"]) == cid)
                        or (author and str(rec.get("buyer_username") or "").lower() == author.lower())
                    )
                ],
                key=lambda r: int(r.get("created_at") or 0),
            )
            if not waiting:
                return
            rec = waiting[0]
            rec["buyer_chat_id"] = cid
            links = [u for u in extract_links(text) if not is_funpay_link(u)]

            if rec["status"] == "await_confirm":
                if text == "+":
                    rec["status"] = "pending"
                    rec["updated_at"] = int(now_ts)
                    self._persist_all()
                    submit_oid = str(rec["order_id"])
                elif text == "-":
                    rec["status"] = "canceled"
                    rec["error"] = "Отменён покупателем (-)"
                    rec["updated_at"] = int(now_ts)
                    self._persist_all()
                    await self._send_fp_chat(cid, "❌ Заказ отменён.", acc)
                    if self.config.get("auto_refund_on_error") and await self._refund_fp_order(str(rec["order_id"]), acc):
                        rec["refunded"] = True
                        self._persist_all()
                    return
                elif links:
                    cand = links[0]
                    rec["link"] = cand
                    rec["updated_at"] = int(now_ts)
                    self._persist_all()
                    if await self._send_fp_chat(cid, self._render_tpl("confirm", rec), acc):
                        rec["confirm_sent"] = True
                        self._persist_all()
                    return
                else:
                    # Не отвечаем на случайный текст чаще раза в 45 секунд
                    if now_ts - float(rec.get("last_hint_at") or 0.0) >= 45.0:
                        rec["last_hint_at"] = now_ts
                        self._persist_all()
                        await self._send_fp_chat(cid, "⚪️ Отправьте + для запуска, - для возврата, или пришлите новую ссылку.", acc)
                    return
            else:
                if not links:
                    return
                cand = links[0]
                rec["link"] = cand
                rec["welcome_sent"] = True
                rec["updated_at"] = int(now_ts)
                if self.config.get("require_confirmation", True):
                    rec["status"] = "await_confirm"
                    self._persist_all()
                    if await self._send_fp_chat(cid, self._render_tpl("confirm", rec), acc):
                        rec["confirm_sent"] = True
                        self._persist_all()
                    return
                rec["status"] = "pending"
                self._persist_all()
                submit_oid = str(rec["order_id"])

        if submit_oid:
            await self._submit_to_smm(submit_oid, acc)

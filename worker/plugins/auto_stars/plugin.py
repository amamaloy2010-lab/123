"""AutoStars plugin — автоматическая выдача Telegram Stars через Fragment и TON Wallet V4R2."""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import importlib.util
import sys

from app.core.plugin_base import BasePlugin

try:
    from .fragment_engine import (
        DEFAULT_DEVICE,
        REQUIRED_COOKIE_KEYS,
        FragmentStarsProcessor,
        canonical_ton_address,
        normalize_mnemonic,
        parse_fragment_cookies,
        tonutils_status,
    )
except ImportError:
    _eng_path = Path(__file__).resolve().parent / "fragment_engine.py"
    _eng_mod = sys.modules.get("auto_stars_fragment_engine")
    if _eng_mod is None:
        _eng_spec = importlib.util.spec_from_file_location("auto_stars_fragment_engine", _eng_path)
        if _eng_spec is None or _eng_spec.loader is None:
            raise ImportError(f"Cannot load {_eng_path}")
        _eng_mod = importlib.util.module_from_spec(_eng_spec)
        sys.modules["auto_stars_fragment_engine"] = _eng_mod
        _eng_spec.loader.exec_module(_eng_mod)
    DEFAULT_DEVICE = _eng_mod.DEFAULT_DEVICE
    REQUIRED_COOKIE_KEYS = _eng_mod.REQUIRED_COOKIE_KEYS
    FragmentStarsProcessor = _eng_mod.FragmentStarsProcessor
    canonical_ton_address = _eng_mod.canonical_ton_address
    normalize_mnemonic = _eng_mod.normalize_mnemonic
    parse_fragment_cookies = _eng_mod.parse_fragment_cookies
    tonutils_status = _eng_mod.tonutils_status

DATA_DIR = Path(__file__).resolve().parent / "data"
CONFIG_PATH = DATA_DIR / "autostars_config.json"
ORDERS_PATH = DATA_DIR / "autostars_orders.json"
LOGS_PATH = DATA_DIR / "autostars_logs.json"

DEFAULT_ALLOWED_QUANTITIES = [10, 15, 25, 50, 75, 100, 150, 200, 250, 350, 500, 1000, 2500]

DEFAULT_TEMPLATES: dict[str, str] = {
    "delivered": (
        "🌟 Ваш заказ #{order_id} выполнен!\n\n"
        "✔ Получатель: @{login}\n"
        "✔ Количество звёзд: {stars} шт.\n"
        "✔ Транзакция TON: {tx_hash}\n\n"
        "Звёзды зачислены на ваш Telegram-аккаунт.\n"
        "Пожалуйста, подтвердите выполнение заказа #{order_id} и оставьте отзыв — спасибо за покупку!"
    ),
    "ask_username": (
        "🌟 Спасибо за заказ #{order_id} ({stars} ⭐)!\n\n"
        "Чтобы отправить звёзды, напишите в этот чат ваш Telegram @username "
        "(например: @durov)."
    ),
    "invalid_username": (
        "⚠️ Не удалось найти пользователя @{login} на Fragment ({error}).\n\n"
        "Проверьте, что @username указан верно, не скрыт и привязан к аккаунту Telegram, "
        "и отправьте правильный @username в этот чат."
    ),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "user_stopped": False,
    # Fragment
    "fragment_cookie": "",
    "fragment_hash": "",
    "stars_page": "https://fragment.com/stars/buy",
    "test_username": "",
    "min_stars": 50,
    "max_stars": 10000000,
    "rate_limit_delay": 1.0,
    "retry_attempts": 3,
    "hash_cache_ttl": 300,
    # TON Payment (Wallet V4R2)
    "api_key": "",
    "mnemonic": [],
    "is_testnet": False,
    "toncenter_url": "https://toncenter.com/api/v3/traces",
    "wallet_address": "",
    "destination_address": "",
    "min_balance_reserve": 0.05,
    "show_sender": False,
    "device": DEFAULT_DEVICE,
    "confirmation_attempts": 25,
    "confirmation_delay": 5.0,
    "delivery_retry_attempts": 3,
    "delivery_retry_delay": 5.0,
    "auto_refund": False,
    "request_timeout": 12,
    # Фильтрация лотов и диалог в FunPay
    "only_stars_lots": True,
    "stars_keywords": "зв,звезд,звёзд,stars,telegram stars",
    "allowed_quantities": list(DEFAULT_ALLOWED_QUANTITIES),
    "ask_username_in_chat": True,
    "notify_tg": True,
    "templates": dict(DEFAULT_TEMPLATES),
}

_INSTANCE: AutoStarsPlugin | None = None


def get_autostars_plugin() -> AutoStarsPlugin | None:
    return _INSTANCE


def _mask_token(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) >= 8:
        return f"{s[:4]}...{s[-4:]}"
    return "****" if s else ""


class AutoStarsPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        self._order_lock = asyncio.Lock()
        self._recheck_task: asyncio.Task[None] | None = None
        self._seeded_orders: set[str] = set()
        self._initial_sync_done: bool = False
        self._last_wallet_info: dict[str, Any] = {}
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
            print(f"[AutoStars] Не удалось сохранить {path.name}: {exc}")

    def _load_all(self) -> None:
        raw_cfg = self._read_json(CONFIG_PATH, {})
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        if isinstance(raw_cfg, dict):
            for k, v in raw_cfg.items():
                if k == "templates" and isinstance(v, dict):
                    cfg["templates"].update({str(a): str(b) for a, b in v.items() if isinstance(b, str) and b.strip()})
                elif k in DEFAULT_CONFIG:
                    cfg[k] = v
        # Нормализуем allowed_quantities и mnemonic
        qty_raw = cfg.get("allowed_quantities")
        if isinstance(qty_raw, list) and qty_raw:
            clean_q = sorted({int(x) for x in qty_raw if str(x).strip().isdigit() and int(x) > 0})
            cfg["allowed_quantities"] = clean_q or list(DEFAULT_ALLOWED_QUANTITIES)
        else:
            cfg["allowed_quantities"] = list(DEFAULT_ALLOWED_QUANTITIES)
        cfg["mnemonic"] = normalize_mnemonic(cfg.get("mnemonic"))
        self.config = cfg

        raw_orders = self._read_json(ORDERS_PATH, {})
        self.orders = raw_orders if isinstance(raw_orders, dict) else {}
        # Консервативное восстановление как в AutoStars: незавершённый processing после рестарта -> unknown
        recovered = False
        for rec in self.orders.values():
            if isinstance(rec, dict) and rec.get("status") == "processing":
                rec["status"] = "unknown"
                rec["error"] = "Воркер был перезапущен во время оплаты — перепроверьте транзакцию в TON."
                rec["updated_at"] = int(time.time())
                recovered = True
        if recovered:
            self._save_json(ORDERS_PATH, self.orders)

        raw_logs = self._read_json(LOGS_PATH, [])
        self.logs = raw_logs[:200] if isinstance(raw_logs, list) else []

    def _persist_all(self) -> None:
        # Оставляем до 500 последних заказов, приоритетно сохраняя незавершённые/недавние
        if len(self.orders) > 500:
            items = sorted(self.orders.items(), key=lambda kv: int(kv[1].get("updated_at") or 0), reverse=True)
            self.orders = dict(items[:500])
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(ORDERS_PATH, self.orders)
        self._save_json(LOGS_PATH, self.logs[:200])

    def _add_log(self, message: str, level: str = "INFO") -> None:
        lvl = str(level or "INFO").upper()
        self.logs.insert(
            0,
            {
                "ts": datetime.now().strftime("%d.%m %H:%M:%S"),
                "level": lvl,
                "message": str(message),
            },
        )
        self.logs = self.logs[:200]
        self._save_json(LOGS_PATH, self.logs)
        if message in ("Плагин AutoStars запущен", "Плагин AutoStars остановлен"):
            return
        try:
            from app.sockets import emit_log  # noqa: PLC0415

            loop = asyncio.get_running_loop()
            emit_lvl = "error" if lvl == "ERROR" else ("warn" if lvl == "WARN" else "info")
            loop.create_task(emit_log(emit_lvl, message, plugin="AutoStars", category="plugins", dedupe_sec=3.0))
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

    def _processor(self) -> FragmentStarsProcessor:
        return FragmentStarsProcessor(self.config)

    # --------------------------------------------------------------- lifecycle
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False
        self._initial_sync_done = False
        self._persist_all()
        if self._recheck_task is None or self._recheck_task.done():
            self._recheck_task = asyncio.create_task(self._recheck_loop())
        self._add_log("Плагин AutoStars запущен")
        await self.log("AutoStars запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True
        self._persist_all()
        task = self._recheck_task
        self._recheck_task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._add_log("Плагин AutoStars остановлен")
        await self.log("AutoStars остановлен")

    async def _recheck_loop(self) -> None:
        """Периодически перепроверяет unknown-заказы с tx_hash через TON Center."""
        await asyncio.sleep(10)
        while self.config.get("enabled"):
            try:
                unknowns = [
                    rec
                    for rec in list(self.orders.values())
                    if rec.get("status") == "unknown" and str(rec.get("tx_hash") or "").strip()
                ]
                for rec in unknowns:
                    if not self.config.get("enabled"):
                        break
                    await self.recheck_unknown_order(str(rec["order_id"]))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка фоновой проверки unknown-транзакций: {exc}", "WARN")
            await asyncio.sleep(30)

    # --------------------------------------------------------------- state & config
    def get_state(self) -> dict[str, Any]:
        ok_ton, err_ton = tonutils_status()
        cookies = parse_fragment_cookies(self.config.get("fragment_cookie") or "")
        missing_cookie_keys = [k for k in REQUIRED_COOKIE_KEYS if k not in cookies]
        words = normalize_mnemonic(self.config.get("mnemonic"))
        has_mnemonic = len(words) in (12, 24) and not any(w.startswith("word") for w in words)
        raw_api_key = str(self.config.get("api_key") or "").strip()
        has_api_key = bool(raw_api_key) and not raw_api_key.startswith("YOUR_")

        safe_cfg = json.loads(json.dumps(self.config))
        safe_cfg["api_key"] = ""
        safe_cfg["has_api_key"] = has_api_key
        safe_cfg["api_key_masked"] = _mask_token(raw_api_key) if has_api_key else ""
        safe_cfg["mnemonic"] = []
        safe_cfg["has_mnemonic"] = has_mnemonic
        safe_cfg["mnemonic_words_count"] = len(words) if has_mnemonic else 0
        safe_cfg["fragment_cookie"] = ""
        safe_cfg["has_cookie"] = bool(cookies)
        safe_cfg["cookie_valid"] = bool(cookies) and not missing_cookie_keys
        safe_cfg["cookie_keys_present"] = sorted(cookies.keys())
        safe_cfg["missing_cookie_keys"] = missing_cookie_keys

        orders_list = sorted(self.orders.values(), key=lambda x: int(x.get("created_at") or 0), reverse=True)
        completed = [o for o in orders_list if o.get("status") == "completed"]
        stats = {
            "completed_orders": len(completed),
            "stars_delivered": sum(int(o.get("total_stars") or 0) for o in completed),
            "ton_spent": round(sum(float(o.get("ton_amount") or 0.0) for o in completed), 4),
            "unknown_orders": sum(1 for o in orders_list if o.get("status") == "unknown"),
            "failed_orders": sum(1 for o in orders_list if o.get("status") in ("failed", "invalid")),
            "await_orders": sum(1 for o in orders_list if o.get("status") in ("await_username", "processing")),
        }

        return {
            "config": safe_cfg,
            "stats": stats,
            "orders": orders_list[:200],
            "logs": self.logs[:150],
            "default_templates": dict(DEFAULT_TEMPLATES),
            "runtime": {
                "tonutils_installed": ok_ton,
                "tonutils_error": err_ton,
                "wallet_address": self._last_wallet_info.get("address") or str(self.config.get("wallet_address") or ""),
                "wallet_balance_ton": self._last_wallet_info.get("balance_ton"),
                "wallet_checked_at": self._last_wallet_info.get("checked_at"),
            },
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_state()

        bool_keys = (
            "enabled",
            "is_testnet",
            "show_sender",
            "auto_refund",
            "only_stars_lots",
            "ask_username_in_chat",
            "notify_tg",
        )
        for k in bool_keys:
            if k in patch:
                self.config[k] = bool(patch[k])

        if "is_testnet" in patch and "toncenter_url" not in patch:
            self.config["toncenter_url"] = (
                "https://testnet.toncenter.com/api/v3/traces"
                if self.config["is_testnet"]
                else "https://toncenter.com/api/v3/traces"
            )

        int_bounds = {
            "min_stars": (50, 10000000),
            "max_stars": (50, 10000000),
            "retry_attempts": (1, 10),
            "hash_cache_ttl": (30, 3600),
            "confirmation_attempts": (1, 100),
            "delivery_retry_attempts": (1, 10),
            "request_timeout": (5, 60),
        }
        for k, (lo, hi) in int_bounds.items():
            if k in patch and patch[k] != "":
                try:
                    self.config[k] = max(lo, min(hi, int(patch[k])))
                except (TypeError, ValueError):
                    pass
        if self.config["max_stars"] < self.config["min_stars"]:
            self.config["max_stars"] = self.config["min_stars"]

        float_bounds = {
            "rate_limit_delay": (0.2, 30.0),
            "min_balance_reserve": (0.0, 100.0),
            "confirmation_delay": (0.5, 60.0),
            "delivery_retry_delay": (1.0, 60.0),
        }
        for k, (lo, hi) in float_bounds.items():
            if k in patch and patch[k] != "":
                try:
                    val = float(str(patch[k]).replace(",", "."))
                    self.config[k] = max(lo, min(hi, val))
                except (TypeError, ValueError):
                    pass

        str_keys = (
            "fragment_hash",
            "stars_page",
            "test_username",
            "toncenter_url",
            "wallet_address",
            "destination_address",
            "device",
            "stars_keywords",
        )
        for k in str_keys:
            if k in patch and patch[k] is not None:
                self.config[k] = str(patch[k]).strip()

        if "allowed_quantities" in patch and isinstance(patch["allowed_quantities"], list):
            cleaned = sorted({int(x) for x in patch["allowed_quantities"] if str(x).strip().isdigit() and int(x) > 0})
            if cleaned:
                self.config["allowed_quantities"] = cleaned

        if "templates" in patch and isinstance(patch["templates"], dict):
            tpls = dict(self.config.get("templates") or DEFAULT_TEMPLATES)
            for tk, tv in patch["templates"].items():
                if tk in DEFAULT_TEMPLATES and isinstance(tv, str) and tv.strip():
                    tpls[tk] = tv
            self.config["templates"] = tpls

        # Секреты сохраняем, только если реально переданы непустые значения
        if isinstance(patch.get("api_key"), str) and patch["api_key"].strip():
            self.config["api_key"] = patch["api_key"].strip()
        if isinstance(patch.get("fragment_cookie"), str) and patch["fragment_cookie"].strip():
            # Проверяем корректность JSON при вставке
            parse_fragment_cookies(patch["fragment_cookie"].strip())
            self.config["fragment_cookie"] = patch["fragment_cookie"].strip()
        if patch.get("mnemonic") not in (None, "", []):
            words = normalize_mnemonic(patch["mnemonic"])
            if len(words) not in (12, 24):
                raise ValueError("Мнемоническая фраза должна содержать ровно 12 или 24 слова.")
            self.config["mnemonic"] = words

        self._persist_all()
        self._add_log("Настройки AutoStars обновлены")
        return self.get_state()

    def clear_secret(self, kind: str) -> dict[str, Any]:
        if kind == "api_key":
            self.config["api_key"] = ""
        elif kind == "mnemonic":
            self.config["mnemonic"] = []
            self._last_wallet_info = {}
        elif kind == "fragment_cookie":
            self.config["fragment_cookie"] = ""
        else:
            raise ValueError("Неизвестный тип секрета")
        self._persist_all()
        self._add_log(f"Секрет {kind} очищен", "WARN")
        return self.get_state()

    # --------------------------------------------------------------- Preflight & TON tools
    async def run_preflight(self, test_username: str | None = None) -> dict[str, Any]:
        proc = self._processor()
        res = await proc.preflight(test_username)
        self._last_wallet_info = {
            "address": res.get("wallet_address") or "",
            "balance_ton": res.get("balance_ton"),
            "checked_at": datetime.now().strftime("%d.%m %H:%M:%S"),
        }
        self._add_log(
            f"Проверка пройдена: кошелёк {res.get('wallet_address')}, баланс {res.get('balance_ton')} TON, Fragment hash {str(res.get('fragment_hash') or '')[:8]}…"
        )
        return {"ok": True, "preflight": res, "state": self.get_state()}

    # --------------------------------------------------------------- Order Parsing & Helpers
    @staticmethod
    def extract_order_info(description: str, order_html: str = "") -> tuple[str | None, int | None, int]:
        desc = description if isinstance(description, str) else ""
        ohtml = order_html if isinstance(order_html, str) else ""
        login: str | None = None
        m_login = re.search(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{4,31})\b", desc)
        if m_login:
            login = m_login.group(1)
        else:
            parts = [p.strip().lstrip("@") for p in desc.split(",") if p.strip()]
            for cand in reversed(parts):
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", cand):
                    login = cand
                    break

        m_stars = re.search(r"(?<!\d)(\d+)\s*(?:зв(?:ёзд|езд|езды|ёзды)?|stars?|⭐|🌟)\b", desc, re.IGNORECASE)
        if not m_stars:
            m_stars = re.search(r"(\d+)\s*(?:зв|stars?|⭐)", desc, re.IGNORECASE)
        stars = int(m_stars.group(1)) if m_stars else None

        qty_patterns = (
            r"(?:количеств(?:о|а)|quantity|qty)\s*[:=]?\s*(\d+)",
            r"(?<!\d)(\d+)\s*шт\.?\b",
            r"(?:x|×)\s*(\d+)(?!\d)",
        )
        qty = 1
        plain_html = re.sub(r"<[^>]+>", " ", ohtml)
        for src in (desc, plain_html):
            for pat in qty_patterns:
                m_qty = re.search(pat, src, re.IGNORECASE)
                if m_qty:
                    qty = int(m_qty.group(1))
                    break
            if qty > 1:
                break
        return login, stars, max(1, qty)

    def _matches_stars_lot(self, description: str, unit_stars: int | None) -> bool:
        if not self.config.get("only_stars_lots", True):
            return unit_stars is not None
        low = str(description or "").lower()
        raw_kw = str(self.config.get("stars_keywords") or "зв,звезд,звёзд,stars,telegram stars")
        kws = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
        if not kws:
            return unit_stars is not None
        return any(k in low for k in kws)

    def _render_tpl(self, key: str, rec: dict[str, Any], **extra: Any) -> str:
        tpls = self.config.get("templates") or DEFAULT_TEMPLATES
        tpl = str(tpls.get(key) or DEFAULT_TEMPLATES.get(key) or "")
        mapping = {
            "order_id": rec.get("order_id") or "",
            "login": rec.get("login") or "",
            "stars": rec.get("total_stars") or rec.get("stars") or 0,
            "tx_hash": rec.get("tx_hash") or "N/A",
            "ton_amount": rec.get("ton_amount") or 0,
            "buyer": rec.get("buyer_username") or "",
            "error": extra.get("error") or rec.get("error") or "",
        }
        for k, v in mapping.items():
            tpl = tpl.replace("{" + k + "}", str(v))
        return tpl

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
                acc = (
                    await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
                ).scalar_one_or_none()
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

    # --------------------------------------------------------------- Delivery Pipeline
    async def _deliver_order_record(self, oid: str, account: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._order_lock:
            rec = self.orders.get(oid)
            if not rec:
                raise ValueError("Заказ не найден")
            if rec.get("status") in ("completed", "unknown", "processing"):
                return rec

            login = str(rec.get("login") or "").strip().lstrip("@")
            total_stars = int(rec.get("total_stars") or 0)
            if not login or total_stars <= 0:
                rec["status"] = "invalid"
                rec["error"] = "Не указан @username или количество Stars."
                rec["updated_at"] = int(time.time())
                self._persist_all()
                return rec

            rec["status"] = "processing"
            rec["error"] = ""
            rec["updated_at"] = int(time.time())
            self._persist_all()

            proc = self._processor()
            result = "retryable"
            tx_hash: str | None = None
            err: str | None = None
            ton_amount: float | None = None
            attempts = max(1, int(self.config.get("delivery_retry_attempts") or 3))
            delay = max(1.0, float(self.config.get("delivery_retry_delay") or 5.0))

            for attempt in range(attempts):
                result, tx_hash, err, total_stars, ton_amount = await proc.deliver(login, total_stars)
                if result != "retryable":
                    break
                if attempt + 1 < attempts:
                    await asyncio.sleep(delay * (attempt + 1))

            if ton_amount is not None:
                rec["ton_amount"] = round(float(ton_amount), 6)
            if proc._last_payment_destination:
                rec["ton_destination"] = proc._last_payment_destination
            if tx_hash:
                rec["tx_hash"] = str(tx_hash)
            rec["updated_at"] = int(time.time())

            buyer = str(rec.get("buyer_username") or "")
            cid = int(rec.get("buyer_chat_id") or 0)

            if result == "success":
                rec["status"] = "completed"
                rec["error"] = ""
                self._persist_all()
                self._add_log(f"Заказ #{oid}: выдано {total_stars} ⭐ для @{login} (TX {rec.get('tx_hash')})")
                if buyer and not cid:
                    cid = await self._resolve_chat_id(buyer, account)
                    rec["buyer_chat_id"] = cid
                    self._persist_all()
                if cid and not oid.startswith("MANUAL"):
                    await self._send_fp_chat(cid, self._render_tpl("delivered", rec), account)
                await self._notify_tg(
                    f"🌟 <b>AutoStars: успешная выдача</b>\n\n"
                    f"🆔 Заказ: <code>#{html.escape(oid)}</code>\n"
                    f"👤 Получатель: <code>@{html.escape(login)}</code>\n"
                    f"⭐ Звёзд: <code>{total_stars}</code>\n"
                    f"💎 TON: <code>{rec.get('ton_amount') or 0}</code>\n"
                    f"📜 TX: <code>{html.escape(str(rec.get('tx_hash') or 'N/A'))}</code>"
                )
                return rec

            if result in ("unknown", "retryable"):
                rec["status"] = "unknown"
                rec["error"] = str(err or "Статус транзакции не подтверждён (защита от повторной оплаты).")
                self._persist_all()
                self._add_log(f"Заказ #{oid}: статус unknown — {rec['error']}", "WARN")
                await self._notify_tg(
                    f"⚠️ <b>AutoStars: неизвестный статус транзакции</b>\n"
                    f"Заказ: <code>#{html.escape(oid)}</code> (@{html.escape(login)}, {total_stars} ⭐)\n"
                    f"Причина: <code>{html.escape(rec['error'])}</code>\n"
                    f"Повторная оплата заблокирована во избежание дубля."
                )
                return rec

            # failed (детерминированная ошибка)
            rec["status"] = "failed"
            rec["error"] = str(err or "Ошибка выдачи Stars")
            self._persist_all()
            self._add_log(f"Заказ #{oid} (@{login}, {total_stars} ⭐): ошибка — {rec['error']}", "ERROR")
            await self._notify_tg(
                f"❌ <b>AutoStars: ошибка выдачи</b>\n"
                f"Заказ: <code>#{html.escape(oid)}</code> (@{html.escape(login)}, {total_stars} ⭐)\n"
                f"Ошибка: <code>{html.escape(rec['error'])}</code>"
            )
            if self.config.get("auto_refund") and not oid.startswith("MANUAL"):
                try:
                    gk, ua = await self._get_fp_auth()
                    if gk:
                        from app.routers.orders import _change_order_status_sync  # noqa: PLC0415

                        await asyncio.to_thread(_change_order_status_sync, gk, ua, oid, "refund")
                        rec["refunded"] = True
                        self._persist_all()
                        self._add_log(f"Заказ #{oid}: выполнен авто-возврат средств")
                except Exception as r_exc:
                    self._add_log(f"Заказ #{oid}: ошибка авто-возврата — {r_exc}", "ERROR")
            return rec

    async def recheck_unknown_order(self, oid: str) -> dict[str, Any]:
        rec = self.orders.get(oid)
        if not rec:
            raise ValueError("Заказ не найден")
        tx_hash = str(rec.get("tx_hash") or "").strip()
        if not tx_hash:
            raise ValueError("У заказа нет TX hash для перепроверки в TON Center")
        ton_amt = rec.get("ton_amount")
        ton_dest = rec.get("ton_destination") or self.config.get("destination_address") or None
        proc = self._processor()
        st, err = await proc.confirm_transaction(
            tx_hash,
            float(ton_amt) if ton_amt is not None else None,
            ton_dest,
            attempts_override=2,
        )
        if st == "success":
            rec["status"] = "completed"
            rec["error"] = ""
            rec["updated_at"] = int(time.time())
            self._persist_all()
            self._add_log(f"Заказ #{oid}: транзакция подтверждена через TON Center (TX {tx_hash})")
            cid = int(rec.get("buyer_chat_id") or 0) or await self._resolve_chat_id(str(rec.get("buyer_username") or ""))
            if cid and not oid.startswith("MANUAL"):
                rec["buyer_chat_id"] = cid
                await self._send_fp_chat(cid, self._render_tpl("delivered", rec))
        elif st == "failed":
            rec["status"] = "failed"
            rec["error"] = str(err or "Транзакция отклонена в сети TON")
            rec["updated_at"] = int(time.time())
            self._persist_all()
            self._add_log(f"Заказ #{oid}: транзакция отклонена в TON — {rec['error']}", "ERROR")
        else:
            rec["error"] = str(err or rec.get("error") or "Пока не финализирована")
            rec["updated_at"] = int(time.time())
            self._persist_all()
        return rec

    async def manual_deliver(self, username: str, quantity: int, order_id: str = "") -> dict[str, Any]:
        clean = str(username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", clean):
            raise ValueError("Некорректный Telegram @username")
        qty = int(quantity)
        if qty < int(self.config.get("min_stars") or 50) or qty > int(self.config.get("max_stars") or 10000000):
            raise ValueError(f"Количество Stars должно быть от {self.config.get('min_stars', 50)} до {self.config.get('max_stars', 10000000)}")
        oid = str(order_id or "").lstrip("#").strip() or f"MANUAL-{int(time.time())}"
        if oid in self.orders and self.orders[oid].get("status") in ("completed", "unknown", "processing"):
            raise ValueError(f"Заказ #{oid} уже в статусе {self.orders[oid]['status']}")
        now = int(time.time())
        self.orders[oid] = {
            "order_id": oid,
            "buyer_username": "Ручная выдача",
            "buyer_chat_id": 0,
            "description": f"Ручная выдача {qty} Stars -> @{clean}",
            "login": clean,
            "stars": qty,
            "amount": 1,
            "total_stars": qty,
            "status": "pending",
            "tx_hash": "",
            "ton_amount": None,
            "ton_destination": "",
            "error": "",
            "created_at": now,
            "updated_at": now,
        }
        self._persist_all()
        return await self._deliver_order_record(oid)

    async def resolve_order_username(self, oid: str, username: str) -> dict[str, Any]:
        clean = str(username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", clean):
            raise ValueError("Некорректный Telegram @username")
        rec = self.orders.get(oid)
        if not rec:
            raise ValueError("Заказ не найден")
        if rec.get("status") in ("completed", "unknown", "processing"):
            raise ValueError(f"Заказ #{oid} уже в статусе {rec.get('status')}")
        rec["login"] = clean
        rec["status"] = "pending"
        rec["error"] = ""
        self._persist_all()
        return await self._deliver_order_record(oid)

    def clear_orders(self, mode: str = "done") -> int:
        if mode == "all":
            # Сохраняем in-flight unknown/processing заказы, чтобы не потерять защиту от двойной оплаты!
            keep = {k: v for k, v in self.orders.items() if v.get("status") in ("unknown", "processing")}
            removed = len(self.orders) - len(keep)
            self.orders = keep
        else:
            keep = {k: v for k, v in self.orders.items() if v.get("status") not in ("completed", "failed", "invalid")}
            removed = len(self.orders) - len(keep)
            self.orders = keep
        self._persist_all()
        return removed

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
                for o in orders:
                    oid = str(o.get("order_id") or "").lstrip("#").strip()
                    if oid:
                        self._seeded_orders.add(oid)
                return
            for o in orders:
                oid = str(o.get("order_id") or "").lstrip("#").strip()
                if not oid or oid in self._seeded_orders:
                    continue
                self._seeded_orders.add(oid)
                if "PAID" in str(o.get("status") or "").upper():
                    await self._handle_order_event(o, acc, notify_buyer=True)
        elif etype == "new_message":
            await self._handle_chat_message(data, acc)

    async def _handle_order_event(self, o: dict[str, Any], acc: dict[str, Any], *, notify_buyer: bool = True) -> None:
        oid = str(o.get("order_id") or "").lstrip("#").strip()
        if not oid or oid in self.orders:
            return
        st = str(o.get("status") or "").upper()
        if "PAID" not in st or "REFUND" in st or "CLOSED" in st:
            return

        desc = str(o.get("description") or "").strip()
        login, unit_stars, count = self.extract_order_info(desc)
        if not self._matches_stars_lot(desc, unit_stars):
            return

        # Если нужно — добираем полные детали заказа (HTML/параметры) для точного @username/шт.
        if (not login or not unit_stars) and acc.get("golden_key"):
            try:
                from app.funpay_session import get_fp_account  # noqa: PLC0415

                fp_acc = await asyncio.to_thread(get_fp_account, str(acc["golden_key"]), str(acc.get("user_agent") or ""))
                full = await asyncio.to_thread(fp_acc.get_order, oid)
                full_desc = " ".join(filter(None, [getattr(full, "short_description", None), getattr(full, "full_description", None)]))
                l2, s2, c2 = self.extract_order_info(full_desc, getattr(full, "html", "") or "")
                login = login or l2
                unit_stars = unit_stars or s2
                if getattr(full, "amount", None):
                    count = int(full.amount)
                elif c2 > 1:
                    count = c2
            except Exception:
                pass

        if not unit_stars:
            return

        allowed = {int(x) for x in (self.config.get("allowed_quantities") or DEFAULT_ALLOWED_QUANTITIES)}
        total_stars = int(unit_stars) * max(1, int(count))
        buyer = str(o.get("buyer") or "").strip()
        cid = int(o.get("buyer_chat_id") or 0)
        now = int(time.time())

        if int(unit_stars) not in allowed:
            self.orders[oid] = {
                "order_id": oid,
                "buyer_username": buyer,
                "buyer_chat_id": cid,
                "description": desc,
                "login": login or "",
                "stars": unit_stars,
                "amount": count,
                "total_stars": total_stars,
                "status": "invalid",
                "tx_hash": "",
                "ton_amount": None,
                "ton_destination": "",
                "error": f"Лот {unit_stars} Stars отсутствует в allowed_quantities.",
                "created_at": now,
                "updated_at": now,
            }
            self._persist_all()
            self._add_log(f"Заказ #{oid}: размер лота {unit_stars} Stars не входит в разрешённые", "WARN")
            return

        self.orders[oid] = {
            "order_id": oid,
            "buyer_username": buyer,
            "buyer_chat_id": cid,
            "description": desc,
            "login": login or "",
            "stars": unit_stars,
            "amount": count,
            "total_stars": total_stars,
            "status": "await_username" if not login else "pending",
            "tx_hash": "",
            "ton_amount": None,
            "ton_destination": "",
            "error": "",
            "created_at": now,
            "updated_at": now,
        }
        self._persist_all()

        if not login:
            if self.config.get("ask_username_in_chat", True) and notify_buyer:
                if not cid and buyer:
                    cid = await self._resolve_chat_id(buyer, acc)
                    self.orders[oid]["buyer_chat_id"] = cid
                    self._persist_all()
                if cid:
                    await self._send_fp_chat(cid, self._render_tpl("ask_username", self.orders[oid]), acc)
                self._add_log(f"Заказ #{oid} ({total_stars} ⭐): запрошен @username у {buyer}")
            else:
                self.orders[oid]["status"] = "invalid"
                self.orders[oid]["error"] = "В заказе не указан Telegram @username."
                self._persist_all()
                self._add_log(f"Заказ #{oid}: не найден Telegram @username", "WARN")
            return

        await self._deliver_order_record(oid, acc)

    async def _handle_chat_message(self, data: dict[str, Any], acc: dict[str, Any]) -> None:
        if data.get("is_my_purchase_chat"):
            return
        ch = data.get("chat") or {}
        cid = int(ch.get("chat_id") or 0)
        text = str(ch.get("last_message") or "").strip()
        author = str(ch.get("author") or ch.get("name") or "").strip()
        bot_name = str(acc.get("username") or "").strip().lower()
        if not cid or not text:
            return
        if bot_name and author.lower() == bot_name:
            return
        if "funpay" in author.lower() or author.lower() in ("система", "support"):
            return

        waiting = [
            rec
            for rec in self.orders.values()
            if rec.get("status") == "await_username"
            and (
                (rec.get("buyer_chat_id") and int(rec["buyer_chat_id"]) == cid)
                or (author and str(rec.get("buyer_username") or "").lower() == author.lower())
            )
        ]
        if not waiting:
            return

        m_user = re.search(r"@([A-Za-z][A-Za-z0-9_]{4,31})", text) or re.fullmatch(
            r"\s*([A-Za-z][A-Za-z0-9_]{4,31})\s*", text
        )
        if not m_user:
            return
        cand = m_user.group(1)

        proc = self._processor()
        try:
            ok_rec, _recipient, rec_err = await proc.search_recipient(cand)
        except Exception:
            ok_rec, rec_err = True, ""

        rec = waiting[0]
        rec["login"] = cand
        rec["buyer_chat_id"] = cid
        if not ok_rec:
            self._persist_all()
            await self._send_fp_chat(cid, self._render_tpl("invalid_username", rec, error=rec_err), acc)
            return

        rec["status"] = "pending"
        self._persist_all()
        self._add_log(f"Заказ #{rec['order_id']}: получен @{cand} из чата, запускаю выдачу")
        await self._deliver_order_record(str(rec["order_id"]), acc)

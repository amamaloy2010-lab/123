"""FunPay Target Worker Plugin: RentSteam v2.1.0.

Полноценная автоматизация сдачи собственных Steam-аккаунтов в аренду:
- группы лотов (срок аренды, лимит кодов, бонус за отзыв, макс. на покупателя, привязка лотов, авто-скрытие)
- база Steam-аккаунтов: импорт одиночных/множественных .maFile, пакетный импорт строками, живые коды Steam Guard (HMAC-SHA1)
- автовыдача после оплаты, масштабирование на кол-во шт., продление повторным заказом
- бонус времени за отзыв (+N мин при 4★–5★), follow-up напоминание подтвердить заказ/оставить отзыв
- чёрный список покупателей, команды покупателя в чате (!код, !время, !аккаунты, !бонус, !правила, !позвать)
- контроль истечения срока, возврат в продажу после проверки доступа, обработка возвратов.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import string
import struct
import time
from typing import Any

from app.core.plugin_base import BasePlugin
from app.core.template_vars import build_template_context, render_template, send_chat_sequence
from plugins.steam_rental.steam_changer import (
    SteamPasswordChangeError,
    change_steam_password,
    generate_strong_steam_password,
)

STEAM_GUARD_ALPHABET = "23456789BCDFGHJKMNPQRTVWXY"

DATA_DIR = Path(
    os.environ.get("RENTSTEAM_DATA_DIR")
    or (Path(__file__).resolve().parent.parent.parent / "data" / "rentsteam")
)
CONFIG_PATH = DATA_DIR / "config.json"
GROUPS_PATH = DATA_DIR / "groups.json"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
RENTALS_PATH = DATA_DIR / "rentals.json"
BLACKLIST_PATH = DATA_DIR / "blacklist.json"
LOGS_PATH = DATA_DIR / "logs.json"

DEFAULT_TEMPLATES: dict[str, str] = {
    "delivered": (
        "✅ Заказ #{order_id} оплачен — данные для входа готовы!\n\n"
        "🎮 Группа: {group_name}\n"
        "👤 Логин: {login}\n"
        "🔑 Пароль: {password}\n"
        "⏳ Аренда до: {expires_at} (осталось {remaining})\n\n"
        "📌 Команды:\n"
        "• !код {login} — получить код Steam Guard\n"
        "• !время — остаток  • !данные — логин и пароль\n"
        "• !правила — памятка  • !аккаунты — наличие"
        "{review_bonus_block}"
        "{group_notes_block}"
    ),
    "extended": (
        "⏳ Аренда {login} продлена (заказ #{order_id})!\n"
        "➕ Добавлено: {added_time}\n"
        "🕒 До: {expires_at} (осталось {remaining})\n\n"
        "🔐 Код Steam Guard: !код {login}"
    ),
    "multi_extend_prompt": (
        "⏳ Заказ #{order_id} оплачен (+{added_time} продления в «{group_name}»).\n\n"
        "У вас сейчас несколько активных аккаунтов ({active_count}):\n"
        "{accounts_numbered}\n\n"
        "Напишите в ответ номер или логин аккаунта, который продлить на +{added_time} (например: 1 или !продлить 1),\n"
        "либо напишите «!продлить все» — тогда +{added_time} распределятся поровну (+{even_added_time} каждому)."
    ),
    "guard_code": (
        "🔐 Код Steam Guard для {login}: {guard_code}\n"
        "⏱ Действует ~{code_ttl} сек. • До конца аренды: {remaining}"
    ),
    "multi_guard_prompt": (
        "📋 Ваши активные аккаунты ({active_count}):\n"
        "{accounts_numbered}\n\n"
        "Напишите: !код <логин> (напр.: !код {example_login})"
    ),
    "status_info": (
        "📊 Ваши активные аренды ({active_count}):\n"
        "{accounts_numbered}\n\n"
        "Код входа: !код <логин>"
    ),
    "catalog_info": (
        "🎮 Наличие аккаунтов:\n\n"
        "{games_availability}"
    ),
    "account_info": (
        "🔑 Ваши активные аренды ({active_count}):\n"
        "{accounts_credentials}\n\n"
        "Код входа: !код <логин>"
    ),
    "review_bonus": (
        "⭐ Спасибо за отзыв ({rating}★) по заказу #{order_id}!\n"
        "🎁 Вам начислен бонус: +{added_time} к аренде аккаунта {login}.\n"
        "🕒 Новый срок окончания: {expires_at} (осталось {remaining})"
    ),
    "followup": (
        "👋 {username}, всё ли получилось со входом на {login}?\n"
        "Если зашли в игру — подтвердите заказ #{order_id} и оставьте отзыв{review_bonus_hint}.\n"
        "Код Steam Guard: !код {login}"
    ),
    "expiring_soon": (
        "⚠️ Напоминание: до конца аренды аккаунта {login} осталось {remaining} (до {expires_at}).\n"
        "Чтобы не потерять доступ — вы можете заранее !продлить аренду, оплатив нужное время в том же лоте."
    ),
    "expired": (
        "⌛ Аренда аккаунта {login} по заказу #{order_id} завершена.\n"
        "Выдача кодов Steam Guard по этой аренде закрыта.\n\n"
        "✅ Пожалуйста, подтвердите выполнение заказа #{order_id} на FunPay и оставьте отзыв — спасибо за покупку!"
    ),
    "no_free_accounts": (
        "⏳ Заказ #{order_id} ({group_name}) принят!\n"
        "Сейчас все аккаунты этой группы в аренде — продавец получил уведомление и выдаст доступ в ближайшее время."
    ),
    "blacklisted": (
        "⛔ Автоматическая выдача по заказу #{order_id} приостановлена.\n"
        "Обратитесь к продавцу в этом чате для уточнения деталей."
    ),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "user_stopped": False,
    "command_prefix": "!",
    "auto_issue": True,
    "scale_by_amount": True,
    "extension_mode": "extend_active",  # extend_active | new_account
    "multi_extend_mode": "ask_buyer",  # ask_buyer | split_evenly | earliest_expiring
    "allow_multiple_accounts": True,
    "warn_reminders_enabled": True,
    "warn_minutes_list": [15, 10, 5],
    "warn_before_minutes": 15,
    "auto_return_to_sale": True,
    "auto_change_password": True,
    "auto_password_length": 16,
    "auto_hide_v1": True,
    "logic_v2": True,
    "guard_cooldown_sec": 180,
    "guard_cooldown_v2": True,
    "templates_v2": True,
    "templates_v3": True,
    "templates_v4": True,
    "templates_v5": True,
    # --- Бонус времени за отзыв ---
    "review_bonus_enabled": True,
    "review_bonus_minutes": 60,
    "review_bonus_min_stars": 5,
    "review_bonus_once_per_order": True,
    # --- Follow-up напоминание ---
    "followup_enabled": False,
    "followup_delay_minutes": 10,
    # --- Безопасность / ЧС ---
    "blacklist_silent": False,
    "templates": dict(DEFAULT_TEMPLATES),
    "processed_orders": [],
    "pending_extensions": [],
}


def generate_steam_guard_code(shared_secret: str, timestamp: float | None = None) -> tuple[str, int]:
    """Generates a 5-char Steam Guard TOTP code and remaining validity seconds (1..30)."""
    raw_secret = (shared_secret or "").strip().replace(" ", "")
    if not raw_secret:
        raise ValueError("Не указан shared_secret")
    pad = (-len(raw_secret)) % 4
    try:
        key = base64.b64decode(raw_secret + ("=" * pad), validate=True)
    except Exception as exc:
        raise ValueError(f"Некорректный shared_secret (ожидается base64 из maFile): {exc}") from exc
    if not key:
        raise ValueError("Пустой shared_secret")

    now_ts = int(timestamp if timestamp is not None else time.time())
    time_chunk = now_ts // 30
    ttl = 30 - (now_ts % 30)

    hmac_digest = hmac.new(key, struct.pack(">Q", time_chunk), hashlib.sha1).digest()
    start = hmac_digest[19] & 0x0F
    code_int = struct.unpack(">I", hmac_digest[start : start + 4])[0] & 0x7FFFFFFF

    chars: list[str] = []
    for _ in range(5):
        chars.append(STEAM_GUARD_ALPHABET[code_int % len(STEAM_GUARD_ALPHABET)])
        code_int //= len(STEAM_GUARD_ALPHABET)
    return "".join(chars), ttl


def parse_mafile_payload(raw: str | dict[str, Any]) -> dict[str, str]:
    """Extracts Steam login, shared_secret, identity_secret, steam_id from a .maFile payload."""
    data: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError("Пустой .maFile")
        if not text.startswith("{"):
            generate_steam_guard_code(text)
            return {"login": "", "shared_secret": text, "identity_secret": "", "steam_id": "", "device_id": ""}
        try:
            data = json.loads(text)
        except Exception as exc:
            raise ValueError(f"Невалидный JSON в .maFile: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Неверный формат .maFile")

    shared = str(data.get("shared_secret") or "").strip()
    if not shared:
        raise ValueError("В .maFile отсутствует поле shared_secret")
    generate_steam_guard_code(shared)

    login = str(data.get("account_name") or data.get("login") or "").strip()
    identity = str(data.get("identity_secret") or "").strip()
    sess = data.get("Session") if isinstance(data.get("Session"), dict) else {}
    steam_id = str(data.get("steam_id") or data.get("steamid") or sess.get("SteamID") or "").strip()
    device_id = str(data.get("device_id") or "").strip()
    return {
        "login": login,
        "shared_secret": shared,
        "identity_secret": identity,
        "steam_id": steam_id,
        "device_id": device_id,
    }


def format_duration_ru(seconds: float) -> str:
    """Formats seconds into a readable Russian duration string."""
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}д")
    if hours:
        parts.append(f"{hours}ч")
    if mins:
        parts.append(f"{mins}м")
    if not parts:
        parts.append(f"{secs}с")
    return " ".join(parts)


def generate_random_password(length: int = 16) -> str:
    return generate_strong_steam_password(length)


def parse_lot_description_tags(text: str) -> dict[str, Any]:
    """Извлекает #Hours:<N> и #Review:<N> из подробного описания лота/заказа FunPay."""
    raw = str(text or "")
    out: dict[str, Any] = {"hours": None, "review_hours": None}
    m_h = re.search(r"#hours\s*[:=]\s*(\d+(?:[.,]\d+)?)", raw, re.IGNORECASE)
    if m_h:
        try:
            val = float(m_h.group(1).replace(",", "."))
            if val > 0:
                out["hours"] = val
        except ValueError:
            pass
    m_r = re.search(r"#review\s*[:=]\s*(\d+(?:[.,]\d+)?)", raw, re.IGNORECASE)
    if m_r:
        try:
            val = float(m_r.group(1).replace(",", "."))
            if val >= 0:
                out["review_hours"] = val
        except ValueError:
            pass
    return out


def _fetch_lot_description_sync(golden_key: str, user_agent: str, lot_id: int) -> str:
    """Читает подробное описание лота (fields[desc][ru] / desc) со страницы редактирования лота."""
    from bs4 import BeautifulSoup  # noqa: PLC0415
    from app.funpay_session import get_fp_http_session  # noqa: PLC0415

    sess, *_ = get_fp_http_session(golden_key, user_agent)
    resp = sess.get(f"https://funpay.com/lots/offerEdit?offer={int(lot_id)}", timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    texts: list[str] = []
    for ta in soup.find_all("textarea"):
        name = str(ta.get("name") or "").lower()
        val = ta.get_text() or ""
        if val and ("desc" in name or not name):
            texts.append(val)
    return "\n".join(texts)


def _uid(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


_INSTANCE: SteamRentalPlugin | None = None


def get_rentsteam_plugin() -> SteamRentalPlugin | None:
    return _INSTANCE


class SteamRentalPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.groups: list[dict[str, Any]] = []
        self.accounts: list[dict[str, Any]] = []
        self.rentals: list[dict[str, Any]] = []
        self.blacklist: list[dict[str, Any]] = []
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        self._guard_cooldowns: dict[str, float] = {}
        self._call_cooldowns: dict[str, float] = {}
        self._lock = asyncio.Lock()
        self._pwd_locks: dict[str, asyncio.Lock] = {}
        self._lots_sync_lock = asyncio.Lock()
        self._last_lot_active: dict[int, bool] = {}
        self._bg_tasks: set[asyncio.Task] = set()
        self._watcher_task: asyncio.Task | None = None
        self._seeded_paid_orders: set[str] = set()
        self._initial_sync_done: bool = False
        self._load_all()

    # ------------------------------------------------------------------ I/O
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
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            print(f"[RentSteam] Не удалось сохранить {path.name}: {exc}")

    def _load_all(self) -> None:
        raw_cfg = self._read_json(CONFIG_PATH, {})
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(raw_cfg, dict):
            cfg.update(raw_cfg)
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("guard_cooldown_v2")):
            if int(cfg.get("guard_cooldown_sec") or 0) == 8:
                cfg["guard_cooldown_sec"] = 180
            cfg["guard_cooldown_v2"] = True
            self._save_json(CONFIG_PATH, cfg)
        tpls = dict(DEFAULT_TEMPLATES)
        if isinstance(cfg.get("templates"), dict):
            tpls.update({str(k): str(v) for k, v in cfg["templates"].items() if isinstance(v, str)})
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("templates_v2")):
            pref_val = str(cfg.get("command_prefix") or "!").strip() or "!"
            for k, v in list(tpls.items()):
                nv = v.replace("$cmd_prefix", pref_val)
                nv = re.sub(
                    r"\$(order_id|group_name|login|password|expires_at|remaining|added_time|even_added_time|rating|username|guard_code|code_ttl|active_count|accounts_numbered|accounts_credentials|example_login|review_bonus_hint|review_bonus_block|group_notes_block)\b",
                    r"{\1}",
                    nv,
                )
                tpls[k] = nv
            cfg["templates"] = tpls
            cfg["templates_v2"] = True
            self._save_json(CONFIG_PATH, cfg)
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("templates_v3")):
            if "!продлить" not in str(tpls.get("expiring_soon") or ""):
                tpls["expiring_soon"] = DEFAULT_TEMPLATES["expiring_soon"]
            if "подтвердите" not in str(tpls.get("expired") or "").lower():
                tpls["expired"] = DEFAULT_TEMPLATES["expired"]
            cfg["templates"] = tpls
            cfg["templates_v3"] = True
            self._save_json(CONFIG_PATH, cfg)
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("logic_v2")):
            cfg["auto_issue"] = True
            cfg["scale_by_amount"] = True
            cfg["extension_mode"] = "extend_active"
            cfg["auto_return_to_sale"] = True
            cfg["logic_v2"] = True
            self._save_json(CONFIG_PATH, cfg)
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("templates_v4")):
            if "по отдельности" not in str(tpls.get("delivered") or "").lower():
                tpls["delivered"] = DEFAULT_TEMPLATES["delivered"]
            cfg["templates"] = tpls
            cfg["templates_v4"] = True
            self._save_json(CONFIG_PATH, cfg)
        if not (isinstance(raw_cfg, dict) and raw_cfg.get("templates_v5")):
            if "управление арендой в этом чате" in str(tpls.get("delivered") or "").lower() or "1 заказ = 1 аккаунт" in str(tpls.get("delivered") or "").lower():
                tpls["delivered"] = DEFAULT_TEMPLATES["delivered"]
            if "!код {login}" not in str(tpls.get("extended") or ""):
                tpls["extended"] = DEFAULT_TEMPLATES["extended"]
            if "укажите номер или логин" in str(tpls.get("multi_guard_prompt") or "").lower():
                tpls["multi_guard_prompt"] = DEFAULT_TEMPLATES["multi_guard_prompt"]
            if "!код <номер>" in str(tpls.get("status_info") or "").lower():
                tpls["status_info"] = DEFAULT_TEMPLATES["status_info"]
            if "!код <номер>" in str(tpls.get("account_info") or "").lower():
                tpls["account_info"] = DEFAULT_TEMPLATES["account_info"]
            if "по отдельности" in str(tpls.get("catalog_info") or "").lower():
                tpls["catalog_info"] = DEFAULT_TEMPLATES["catalog_info"]
            if "!код {login}" not in str(tpls.get("followup") or ""):
                tpls["followup"] = DEFAULT_TEMPLATES["followup"]
            cfg["templates"] = tpls
            cfg["templates_v5"] = True
            self._save_json(CONFIG_PATH, cfg)
        cfg["templates"] = tpls
        if not isinstance(cfg.get("processed_orders"), list):
            cfg["processed_orders"] = []
        if not isinstance(cfg.get("pending_extensions"), list):
            cfg["pending_extensions"] = []
        self.config = cfg

        groups = self._read_json(GROUPS_PATH, [])
        self.groups = groups if isinstance(groups, list) else []

        accounts = self._read_json(ACCOUNTS_PATH, [])
        self.accounts = accounts if isinstance(accounts, list) else []
        for a in self.accounts:
            if isinstance(a, dict) and a.get("password_changing"):
                a["password_changing"] = False
                if a.get("status") == "rented":
                    a["status"] = "check_needed"

        if not (isinstance(raw_cfg, dict) and raw_cfg.get("auto_hide_v1")):
            groups_changed = False
            for g in self.groups:
                if isinstance(g, dict) and not g.get("auto_hide_empty"):
                    g["auto_hide_empty"] = True
                    groups_changed = True
            if groups_changed:
                self._save_json(GROUPS_PATH, self.groups)
            cfg["auto_hide_v1"] = True
            self._save_json(CONFIG_PATH, cfg)

        rentals = self._read_json(RENTALS_PATH, [])
        self.rentals = rentals if isinstance(rentals, list) else []

        bl = self._read_json(BLACKLIST_PATH, [])
        self.blacklist = bl if isinstance(bl, list) else []

        logs = self._read_json(LOGS_PATH, [])
        self.logs = logs if isinstance(logs, list) else []

    def _persist_all(self) -> None:
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(GROUPS_PATH, self.groups)
        self._save_json(ACCOUNTS_PATH, self.accounts)
        self._save_json(RENTALS_PATH, self.rentals[-1000:])
        self._save_json(BLACKLIST_PATH, self.blacklist)

    def _add_log(self, message: str, level: str = "INFO") -> None:
        self.logs.insert(
            0,
            {
                "ts": datetime.now().strftime("%d.%m. %H:%M:%S"),
                "level": level.upper(),
                "message": message,
            },
        )
        self.logs = self.logs[:300]
        self._save_json(LOGS_PATH, self.logs)
        try:
            from app.sockets import emit_log  # noqa: PLC0415

            loop = asyncio.get_running_loop()
            lvl = "error" if level.upper() == "ERROR" else ("warn" if level.upper() == "WARN" else "info")
            loop.create_task(
                emit_log(lvl, message, plugin="RentSteam", category="plugins", dedupe_sec=2.0)
            )
        except Exception:
            pass

    # --------------------------------------------------------------- lifecycle
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False
        self._initial_sync_done = False
        self._save_json(CONFIG_PATH, self.config)
        if self._watcher_task is None or self._watcher_task.done():
            self._watcher_task = asyncio.create_task(self._watcher_loop())
        self._add_log("Плагин RentSteam запущен")
        await self.log("RentSteam запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True
        self._save_json(CONFIG_PATH, self.config)
        task = self._watcher_task
        self._watcher_task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._add_log("Плагин RentSteam остановлен")
        await self.log("RentSteam остановлен")

    # --------------------------------------------------------------- FunPay helpers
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

    async def _send_fp_chat_detailed(self, chat_id: int | str, text: str) -> tuple[bool, str]:
        if not chat_id:
            return False, "Не указан chat_id покупателя"
        if not str(text or "").strip():
            return False, "Пустой текст сообщения"
        clean_cid = str(chat_id).lstrip("#").strip()
        if not clean_cid.isdigit():
            return False, f"Некорректный chat_id: {chat_id}"
        gk, ua = await self._get_fp_auth()
        if not gk:
            self._add_log(f"Нет авторизации FunPay — сообщение в чат #{clean_cid} не отправлено", "WARN")
            return False, "Нет активной авторизации FunPay"
        try:
            sent = await send_chat_sequence(gk, ua, int(clean_cid), str(text))
            if not sent:
                return False, "Сообщение не было отправлено в FunPay"
            return True, ""
        except Exception as exc:
            err = str(exc) or exc.__class__.__name__
            self._add_log(f"Ошибка отправки в чат #{clean_cid}: {err}", "ERROR")
            return False, err

    async def _send_fp_chat(self, chat_id: int | str, text: str) -> bool:
        ok, _ = await self._send_fp_chat_detailed(chat_id, text)
        return ok

    async def _resolve_buyer_chat_id(
        self,
        buyer: str = "",
        seed_chat_id: int | str = "",
    ) -> str:
        raw_cid = str(seed_chat_id or "").lstrip("#").strip()
        if raw_cid.isdigit() and int(raw_cid) > 0:
            return raw_cid
        b_name = str(buyer or "").strip()
        if not b_name:
            return ""
        b_low = b_name.lower()
        for existing in reversed(self.rentals):
            if str(existing.get("buyer") or "").strip().lower() == b_low:
                ex_cid = str(existing.get("chat_id") or "").lstrip("#").strip()
                if ex_cid.isdigit() and int(ex_cid) > 0:
                    return ex_cid
        try:
            from app.cache import get_cache  # noqa: PLC0415

            cached_chats = get_cache("chats") or []
            for c in cached_chats:
                if str(c.get("name") or "").strip().lower() == b_low and c.get("chat_id"):
                    c_cid = str(c["chat_id"]).lstrip("#").strip()
                    if c_cid.isdigit() and int(c_cid) > 0:
                        return c_cid
        except Exception:
            pass
        try:
            from app.routers.chats import _find_chat_by_username_sync  # noqa: PLC0415

            gk, ua = await self._get_fp_auth()
            if gk:
                found = await asyncio.to_thread(_find_chat_by_username_sync, gk, ua, b_name)
                if found:
                    return str(found)
        except Exception:
            pass
        return ""

    @staticmethod
    def _collect_lot_int_ids(*objs: dict[str, Any] | None) -> set[int]:
        ids: set[int] = set()
        for obj in objs:
            if not isinstance(obj, dict):
                continue
            for item in obj.get("lot_ids") or []:
                lid_str = str(item.get("id") if isinstance(item, dict) else item or "").strip()
                if lid_str.isdigit():
                    ids.add(int(lid_str))
        return ids

    def _compute_lot_visibility_map(self, filter_lot_ids: set[int] | None = None) -> dict[int, bool]:
        """Рассчитывает целевую активность (True/False) каждого привязанного лота FunPay.

        Лот считается связанным со всеми аккаунтами из всех подгрупп с включённым auto_hide_empty,
        включающих этот лот (если у аккаунта не сужены собственные lot_ids), ПЛЮС со всеми
        аккаунтами, к которым этот лот привязан напрямую (acc.lot_ids).
        Если хотя бы 1 связанный аккаунт свободен (status == 'free') -> лот активен (True),
        если все заняты / на проверке / выключены -> скрывается (False).
        """
        lot_accounts: dict[int, dict[str, dict[str, Any]]] = {}

        for g in self.groups:
            if not g.get("auto_hide_empty", True):
                continue
            gid = str(g.get("id") or "")
            grp_accs = [a for a in self.accounts if str(a.get("group_id") or "") == gid]
            for item in g.get("lot_ids") or []:
                if not isinstance(item, dict):
                    continue
                lid_str = str(item.get("id") or "").strip()
                if not lid_str.isdigit():
                    continue
                lid = int(lid_str)
                if filter_lot_ids is not None and lid not in filter_lot_ids:
                    continue
                bucket = lot_accounts.setdefault(lid, {})
                for a in grp_accs:
                    a_lots = [
                        str(x.get("id") or "").strip()
                        for x in (a.get("lot_ids") or [])
                        if isinstance(x, dict) and str(x.get("id") or "").strip()
                    ]
                    if not a_lots or lid_str in a_lots:
                        bucket[str(a.get("id"))] = a

        for a in self.accounts:
            if not a.get("auto_hide_empty", True):
                continue
            for item in a.get("lot_ids") or []:
                if not isinstance(item, dict):
                    continue
                lid_str = str(item.get("id") or "").strip()
                if not lid_str.isdigit():
                    continue
                lid = int(lid_str)
                if filter_lot_ids is not None and lid not in filter_lot_ids:
                    continue
                bucket = lot_accounts.setdefault(lid, {})
                bucket[str(a.get("id"))] = a

        return {
            lid: any(acc.get("status") == "free" for acc in acc_map.values())
            for lid, acc_map in lot_accounts.items()
        }

    def _schedule_lots_sync(self, lot_ids: set[int] | None = None, force: bool = False) -> None:
        """Планирует асинхронную синхронизацию видимости лотов FunPay в фоне."""
        try:
            self._spawn_bg_task(self.sync_lots_visibility(lot_ids=lot_ids, force=force))
        except RuntimeError:
            pass

    async def sync_lots_visibility(
        self,
        *,
        lot_ids: set[int] | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Синхронизирует активность лотов на FunPay по наличию свободных аккаунтов."""
        async with self._lots_sync_lock:
            targets = self._compute_lot_visibility_map(lot_ids)
            if not targets:
                return {"checked": 0, "updated": 0, "errors": 0, "activated": [], "hidden": []}
            gk, ua = await self._get_fp_auth()
            if not gk:
                return {"checked": len(targets), "updated": 0, "errors": 0, "activated": [], "hidden": []}

            try:
                from app.cache import get_cache, set_cache  # noqa: PLC0415
                from app.routers.lots import _patch_lots_cache, _update_lot_sync, fetch_funpay_profile_sync  # noqa: PLC0415
            except Exception as exc:
                self._add_log(f"Ошибка импорта модуля лотов: {exc}", "WARN")
                return {"checked": len(targets), "updated": 0, "errors": len(targets), "activated": [], "hidden": []}

            cached = None if force else get_cache("lots", max_age_seconds=180.0)
            if cached is None:
                try:
                    profile = await asyncio.to_thread(fetch_funpay_profile_sync, gk, ua)
                    cached = {
                        "total_lots_count": profile["total_lots_count"],
                        "active_lots_count": profile["active_lots_count"],
                        "global_hidden": profile["global_hidden"],
                        "lots": profile["lots"],
                    }
                    set_cache("lots", cached)
                except Exception:
                    cached = get_cache("lots") or {}

            cached_active_by_id: dict[int, bool] = {}
            for l_item in (cached or {}).get("lots") or []:
                lid_s = str(l_item.get("id") or "").strip()
                if lid_s.isdigit():
                    cached_active_by_id[int(lid_s)] = bool(l_item.get("active"))

            updates: list[dict[str, Any]] = []
            activated: list[str] = []
            hidden: list[str] = []
            errors = 0

            for lid, target_active in targets.items():
                known_fp = cached_active_by_id.get(lid)
                if force:
                    # При ручной/начальной проверке пропускаем только если реальный кэш профиля подтвердил совпадение
                    if known_fp is not None and known_fp == target_active:
                        self._last_lot_active[lid] = target_active
                        continue
                else:
                    if (
                        known_fp is not None
                        and known_fp == target_active
                        and self._last_lot_active.get(lid) == target_active
                    ):
                        continue
                try:
                    res = await asyncio.to_thread(_update_lot_sync, gk, ua, lid, target_active, None)
                    updates.append(res)
                    self._last_lot_active[lid] = target_active
                    if target_active:
                        activated.append(f"#{lid}")
                    else:
                        hidden.append(f"#{lid}")
                except Exception as exc:
                    errors += 1
                    self._add_log(
                        f"Не удалось {'включить' if target_active else 'скрыть'} лот #{lid}: {exc}",
                        "WARN",
                    )

            if updates:
                _patch_lots_cache(updates)
                try:
                    from app.sockets import sio  # noqa: PLC0415

                    for upd in updates:
                        await sio.emit("lots_update", {"action": "toggle", **upd})
                except Exception:
                    pass
                parts: list[str] = []
                if activated:
                    parts.append(f"активированы {', '.join(activated)} (есть свободные акк.)")
                if hidden:
                    parts.append(f"скрыты {', '.join(hidden)} (все акк. заняты)")
                if parts:
                    self._add_log("Лоты FunPay синхронизированы: " + "; ".join(parts))

            return {
                "checked": len(targets),
                "updated": len(updates),
                "errors": errors,
                "activated": activated,
                "hidden": hidden,
            }

    async def _sync_group_lots_visibility(self, group: dict[str, Any] | None = None) -> None:
        """Синхронизирует видимость лотов конкретной подгруппы (учитывая общие лоты и аккаунты)."""
        lot_ids = self._collect_lot_int_ids(group)
        if group is not None:
            gid = str(group.get("id") or "")
            for a in self.accounts:
                if str(a.get("group_id") or "") == gid:
                    lot_ids.update(self._collect_lot_int_ids(a))
            if not lot_ids:
                return
            await self.sync_lots_visibility(lot_ids=lot_ids, force=False)
        else:
            await self.sync_lots_visibility(lot_ids=None, force=False)

    async def _notify_tg(self, text: str) -> None:
        try:
            from app.routers.extras import send_tg_event  # noqa: PLC0415

            await send_tg_event("order", text)
        except Exception:
            pass

    # --------------------------------------------------------------- state & stats
    def get_state(self) -> dict[str, Any]:
        now = time.time()
        groups_out = []
        for g in self.groups:
            gid = g.get("id")
            grp_accs = [a for a in self.accounts if a.get("group_id") == gid]
            groups_out.append({
                **g,
                "stats": {
                    "total": len(grp_accs),
                    "free": sum(1 for a in grp_accs if a.get("status") == "free"),
                    "rented": sum(1 for a in grp_accs if a.get("status") == "rented"),
                    "check_needed": sum(1 for a in grp_accs if a.get("status") == "check_needed"),
                    "disabled": sum(1 for a in grp_accs if a.get("status") == "disabled"),
                },
            })

        accounts_out = []
        for a in self.accounts:
            code_preview = ""
            code_ttl = 0
            code_err = ""
            if a.get("shared_secret"):
                try:
                    code_preview, code_ttl = generate_steam_guard_code(str(a["shared_secret"]), now)
                except Exception as exc:
                    code_err = str(exc)
            active_rental = next(
                (r for r in self.rentals if r.get("id") == a.get("current_rent_id") and r.get("status") == "active"),
                None,
            )
            accounts_out.append({
                **a,
                "guard_code": code_preview,
                "guard_ttl": code_ttl,
                "guard_error": code_err,
                "has_mafile_secrets": bool(str(a.get("shared_secret") or "").strip() and str(a.get("identity_secret") or "").strip()),
                "active_buyer": active_rental.get("buyer") if active_rental else "",
                "active_expires_at": active_rental.get("expires_at") if active_rental else 0,
            })

        rentals_sorted = sorted(self.rentals, key=lambda r: float(r.get("started_at") or 0), reverse=True)
        active_rentals = [r for r in rentals_sorted if r.get("status") == "active" and float(r.get("expires_at") or 0) > now]

        available_lots: list[dict[str, Any]] = []
        try:
            from app.cache import get_cache  # noqa: PLC0415

            cached_lots = get_cache("lots") or {}
            raw_list = cached_lots.get("lots") if isinstance(cached_lots.get("lots"), list) else []
            if not raw_list:
                # Fallback: читаем сохранённый профиль лотов с диска (lots_store_*.json)
                worker_data_dir = DATA_DIR.parent
                for store_file in sorted(worker_data_dir.glob("lots_store_*.json")):
                    try:
                        store_data = json.loads(store_file.read_text(encoding="utf-8"))
                        lbs = store_data.get("lots_by_subcat") or {}
                        for cat_lots in lbs.values():
                            if isinstance(cat_lots, list):
                                raw_list.extend(cat_lots)
                        if raw_list:
                            break
                    except Exception:
                        pass
            available_lots = [
                {
                    "id": str(l.get("id") or ""),
                    "title": str(l.get("title") or l.get("description") or ""),
                    "subcategory": str(l.get("subcategory") or ""),
                    "price": float(l.get("price") or 0.0),
                    "active": bool(l.get("active")),
                }
                for l in raw_list
                if isinstance(l, dict) and l.get("id")
            ]
        except Exception:
            pass

        stats = {
            "groups_count": len(self.groups),
            "accounts_total": len(self.accounts),
            "accounts_free": sum(1 for a in self.accounts if a.get("status") == "free"),
            "accounts_rented": sum(1 for a in self.accounts if a.get("status") == "rented"),
            "accounts_check": sum(1 for a in self.accounts if a.get("status") == "check_needed"),
            "rentals_active": len(active_rentals),
            "rentals_total": len(self.rentals),
            "codes_issued_total": sum(int(r.get("codes_issued") or 0) for r in self.rentals),
            "review_bonuses_total": sum(1 for r in self.rentals if r.get("review_bonus_granted")),
            "blacklist_count": len(self.blacklist),
        }

        return {
            "config": dict(self.config),
            "groups": groups_out,
            "accounts": accounts_out,
            "rentals": rentals_sorted[:300],
            "pending_extensions": list(self.config.get("pending_extensions") or []),
            "blacklist": list(self.blacklist),
            "logs": self.logs[:200],
            "stats": stats,
            "available_lots": available_lots,
            "default_templates": DEFAULT_TEMPLATES,
            "server_now": now,
            "build": {
                "plugin_version": self.version,
                "enabled": bool(self.config.get("enabled")),
                "data_dir": str(DATA_DIR),
                "has_account_auth": bool(self._account_auth.get("golden_key")),
            },
        }

    # --------------------------------------------------------------- CRUD
    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k == "templates" and isinstance(v, dict):
                self.config["templates"].update({str(a): str(b) for a, b in v.items() if isinstance(b, str)})
            elif k in DEFAULT_CONFIG:
                self.config[k] = v
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Настройки RentSteam обновлены")
        return self.get_state()

    def reset_templates(self) -> dict[str, Any]:
        self.config["templates"] = dict(DEFAULT_TEMPLATES)
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Шаблоны RentSteam сброшены к стандартным")
        return self.get_state()

    def create_group(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("Укажите название группы лотов")
        grp = {
            "id": _uid("grp"),
            "name": name,
            "game_name": str(payload.get("game_name") or "").strip(),
            "rent_minutes": max(1, int(payload.get("rent_minutes") or 60)),
            "review_bonus_minutes": int(payload.get("review_bonus_minutes") or 0),  # 0=глобально, -1=выкл, >0=свой
            "max_codes_per_rent": max(0, int(payload.get("max_codes_per_rent") or 0)),
            "max_active_per_buyer": max(0, int(payload.get("max_active_per_buyer") or 0)),
            "lot_ids": self._normalize_lot_items(payload.get("lot_ids") or []),
            "lot_keywords": str(payload.get("lot_keywords") or "").strip(),
            "auto_hide_empty": bool(payload.get("auto_hide_empty", True)),
            "notes": str(payload.get("notes") or "").strip(),
            "created_at": time.time(),
        }
        self.groups.append(grp)
        if payload.get("account_ids") is not None:
            self._sync_group_accounts(grp["id"], payload.get("account_ids"))
        self._persist_all()
        self._add_log(f"Создана группа лотов «{name}» ({grp['rent_minutes']} мин.)")
        affected_lots = self._collect_lot_int_ids(grp)
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)
        return grp

    def _sync_group_accounts(self, group_id: str, account_ids: list[str] | None) -> None:
        if account_ids is None:
            return
        selected = {str(x).strip() for x in account_ids if str(x).strip()}
        now = time.time()
        for acc in self.accounts:
            aid = str(acc.get("id") or "")
            if aid in selected:
                if acc.get("group_id") != group_id:
                    if acc.get("status") == "rented":
                        raise ValueError(f"Аккаунт {acc.get('login')} сейчас в аренде — нельзя перенести")
                    acc["group_id"] = group_id
                    acc["updated_at"] = now
            elif acc.get("group_id") == group_id:
                if acc.get("status") != "rented":
                    acc["group_id"] = ""
                    acc["updated_at"] = now

    def update_group(self, group_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        grp = next((g for g in self.groups if g.get("id") == group_id), None)
        if not grp:
            raise ValueError("Группа лотов не найдена")
        affected_lots = self._collect_lot_int_ids(grp)
        if "name" in payload and str(payload["name"]).strip():
            grp["name"] = str(payload["name"]).strip()
        if "game_name" in payload:
            grp["game_name"] = str(payload["game_name"] or "").strip()
        if "rent_minutes" in payload:
            grp["rent_minutes"] = max(1, int(payload["rent_minutes"] or 60))
        if "review_bonus_minutes" in payload:
            grp["review_bonus_minutes"] = int(payload["review_bonus_minutes"] or 0)
        if "max_codes_per_rent" in payload:
            grp["max_codes_per_rent"] = max(0, int(payload["max_codes_per_rent"] or 0))
        if "max_active_per_buyer" in payload:
            grp["max_active_per_buyer"] = max(0, int(payload["max_active_per_buyer"] or 0))
        if "lot_ids" in payload:
            grp["lot_ids"] = self._normalize_lot_items(payload["lot_ids"] or [])
            affected_lots.update(self._collect_lot_int_ids(grp))
        if "lot_keywords" in payload:
            grp["lot_keywords"] = str(payload["lot_keywords"] or "").strip()
        if "auto_hide_empty" in payload:
            grp["auto_hide_empty"] = bool(payload["auto_hide_empty"])
        if "notes" in payload:
            grp["notes"] = str(payload["notes"] or "").strip()
        if "account_ids" in payload and payload.get("account_ids") is not None:
            self._sync_group_accounts(group_id, payload.get("account_ids"))
        for a in self.accounts:
            if a.get("group_id") == group_id:
                affected_lots.update(self._collect_lot_int_ids(a))
        self._persist_all()
        self._add_log(f"Обновлена группа лотов «{grp['name']}»")
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)
        return grp

    def delete_group(self, group_id: str) -> None:
        grp = next((g for g in self.groups if g.get("id") == group_id), None)
        if not grp:
            raise ValueError("Группа не найдена")
        if any(a.get("group_id") == group_id and a.get("status") == "rented" for a in self.accounts):
            raise ValueError("Нельзя удалить группу, пока в ней есть аккаунт в активной аренде")
        affected_lots = self._collect_lot_int_ids(grp)
        self.groups = [g for g in self.groups if g.get("id") != group_id]
        for acc in self.accounts:
            if acc.get("group_id") == group_id:
                acc["group_id"] = ""
        self._persist_all()
        self._add_log(f"Удалена группа лотов «{grp.get('name')}»")
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)

    @staticmethod
    def _normalize_lot_items(items: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for it in items:
            if isinstance(it, dict):
                lid = str(it.get("id") or "").strip()
                title = str(it.get("title") or "").strip()
                entry: dict[str, Any] = {"id": lid, "title": title}
                if it.get("hours") is not None:
                    entry["hours"] = float(it["hours"])
                if it.get("review_hours") is not None:
                    entry["review_hours"] = float(it["review_hours"])
                if it.get("tags_checked_at"):
                    entry["tags_checked_at"] = float(it["tags_checked_at"])
            else:
                lid = str(it or "").strip()
                title = ""
                entry = {"id": lid, "title": title}
            key = lid or title
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(entry)
        return out

    async def inspect_group_lots_tags(self, group_id: str) -> dict[str, Any]:
        """Проверяет теги #Hours и #Review в подробном описании привязанных лотов на FunPay."""
        grp = next((g for g in self.groups if g.get("id") == group_id), None)
        if not grp:
            raise ValueError("Подгруппа лотов не найдена")
        gk, ua = await self._get_fp_auth()
        if not gk:
            raise ValueError("Нет активной авторизации FunPay")
        checked = 0
        for item in grp.get("lot_ids") or []:
            if not isinstance(item, dict):
                continue
            lid = str(item.get("id") or "").strip()
            if not lid.isdigit():
                continue
            try:
                desc_txt = await asyncio.to_thread(_fetch_lot_description_sync, gk, ua, int(lid))
                tags = parse_lot_description_tags(desc_txt)
                item["hours"] = tags["hours"]
                item["review_hours"] = tags["review_hours"]
                item.pop("codes", None)
                item["tags_checked_at"] = time.time()
                checked += 1
            except Exception as exc:
                self._add_log(f"Лот #{lid}: не удалось проверить описание ({exc})", "WARN")
        self._persist_all()
        self._add_log(f"Проверены теги #Hours/#Review у {checked} лотов подгруппы «{grp.get('name')}»")
        return grp

    def create_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        ma_raw = str(payload.get("mafile_json") or "").strip()
        parsed = parse_mafile_payload(ma_raw) if ma_raw else {}

        login = str(payload.get("login") or parsed.get("login") or "").strip()
        password = str(payload.get("password") or "").strip()
        shared_secret = str(payload.get("shared_secret") or parsed.get("shared_secret") or "").strip()
        if not login:
            raise ValueError("Укажите логин Steam (или загрузите .maFile с account_name)")
        if not password:
            raise ValueError("Укажите пароль от аккаунта Steam")
        if shared_secret:
            generate_steam_guard_code(shared_secret)

        group_id = str(payload.get("group_id") or "").strip()
        if group_id and not any(g.get("id") == group_id for g in self.groups):
            raise ValueError("Выбранная группа лотов не найдена")

        acc = {
            "id": _uid("acc"),
            "group_id": group_id,
            "label": str(payload.get("label") or login).strip(),
            "login": login,
            "password": password,
            "shared_secret": shared_secret,
            "identity_secret": str(payload.get("identity_secret") or parsed.get("identity_secret") or "").strip(),
            "steam_id": str(payload.get("steam_id") or parsed.get("steam_id") or "").strip(),
            "device_id": str(payload.get("device_id") or parsed.get("device_id") or "").strip(),
            "lot_ids": self._normalize_lot_items(payload.get("lot_ids") or []),
            "auto_hide_empty": bool(payload.get("auto_hide_empty", True)),
            "status": str(payload.get("status") or "free") if str(payload.get("status") or "free") in ("free", "disabled") else "free",
            "current_rent_id": "",
            "last_buyer": "",
            "last_rent_at": 0,
            "total_rents": 0,
            "last_password_change_at": 0,
            "last_password_error": "",
            "password_changing": False,
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        self.accounts.append(acc)
        self._persist_all()
        self._add_log(f"Добавлен Steam-аккаунт {login}")
        grp = next((g for g in self.groups if g.get("id") == group_id), None)
        affected_lots = self._collect_lot_int_ids(grp, acc)
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)
        return acc

    def bulk_import_accounts(
        self,
        *,
        group_id: str = "",
        lines_text: str = "",
        mafiles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Массово добавляет аккаунты из строк (login:pass[:secret]) и/или списка .maFile."""
        if group_id and not any(g.get("id") == group_id for g in self.groups):
            raise ValueError("Выбранная группа лотов не найдена")
        added = 0
        errors: list[str] = []

        for mf in mafiles or []:
            try:
                raw = str(mf.get("raw") or "")
                pwd = str(mf.get("password") or "").strip() or "CHANGE_ME"
                parsed = parse_mafile_payload(raw)
                login = parsed.get("login") or str(mf.get("login") or "").strip()
                if not login:
                    errors.append("Пропущен .maFile без account_name")
                    continue
                self.create_account({
                    "group_id": group_id,
                    "label": login,
                    "login": login,
                    "password": pwd,
                    "mafile_json": raw,
                })
                added += 1
            except Exception as exc:
                errors.append(f".maFile: {exc}")

        for idx, line in enumerate((lines_text or "").splitlines(), 1):
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            parts = [p.strip() for p in clean.split(":")]
            if len(parts) < 2 or not parts[0] or not parts[1]:
                errors.append(f"Строка {idx}: ожидается login:password[:shared_secret]")
                continue
            try:
                self.create_account({
                    "group_id": group_id,
                    "label": parts[0],
                    "login": parts[0],
                    "password": parts[1],
                    "shared_secret": parts[2] if len(parts) >= 3 else "",
                })
                added += 1
            except Exception as exc:
                errors.append(f"Строка {idx} ({parts[0]}): {exc}")

        return {"added": added, "errors": errors}

    def update_account(self, account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        acc = next((a for a in self.accounts if a.get("id") == account_id), None)
        if not acc:
            raise ValueError("Аккаунт не найден")
        old_group_id = str(acc.get("group_id") or "")
        affected_lots = self._collect_lot_int_ids(
            next((g for g in self.groups if g.get("id") == old_group_id), None),
            acc,
        )
        if "mafile_json" in payload and str(payload["mafile_json"] or "").strip():
            parsed = parse_mafile_payload(str(payload["mafile_json"]))
            if parsed.get("shared_secret"):
                acc["shared_secret"] = parsed["shared_secret"]
            if parsed.get("identity_secret"):
                acc["identity_secret"] = parsed["identity_secret"]
            if parsed.get("steam_id"):
                acc["steam_id"] = parsed["steam_id"]
            if parsed.get("device_id"):
                acc["device_id"] = parsed["device_id"]
            if parsed.get("login") and not payload.get("login"):
                acc["login"] = parsed["login"]
        for field in ("label", "login", "password", "group_id", "shared_secret", "identity_secret", "steam_id", "device_id"):
            if field in payload:
                val = str(payload[field] or "").strip()
                if field == "shared_secret" and val:
                    generate_steam_guard_code(val)
                acc[field] = val
        if "lot_ids" in payload:
            acc["lot_ids"] = self._normalize_lot_items(payload.get("lot_ids") or [])
        if "auto_hide_empty" in payload:
            acc["auto_hide_empty"] = bool(payload.get("auto_hide_empty"))
        if "status" in payload and acc.get("status") != "rented":
            st = str(payload["status"] or "")
            if st in ("free", "check_needed", "disabled"):
                acc["status"] = st
        acc["updated_at"] = time.time()
        affected_lots.update(
            self._collect_lot_int_ids(
                next((g for g in self.groups if g.get("id") == acc.get("group_id")), None),
                acc,
            )
        )
        self._persist_all()
        self._add_log(f"Обновлён аккаунт {acc.get('login')}")
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)
        return acc

    def delete_account(self, account_id: str) -> None:
        acc = next((a for a in self.accounts if a.get("id") == account_id), None)
        if not acc:
            raise ValueError("Аккаунт не найден")
        if acc.get("status") == "rented":
            raise ValueError("Нельзя удалить аккаунт во время активной аренды — сначала завершите аренду")
        grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
        affected_lots = self._collect_lot_int_ids(grp, acc)
        self.accounts = [a for a in self.accounts if a.get("id") != account_id]
        self._persist_all()
        self._add_log(f"Удалён аккаунт {acc.get('login')}")
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=True)

    async def release_account_to_sale(
        self,
        account_id: str,
        new_password: str = "",
        change_on_steam: bool = False,
    ) -> dict[str, Any]:
        """Подтверждает проверку доступа (с опциональной сменой пароля в Steam) и возвращает аккаунт в продажу."""
        if change_on_steam:
            return await self.change_account_password_steam(
                account_id,
                new_password=new_password,
                target_status="free",
                reason="Ручной возврат в продажу",
                raise_on_error=True,
            )
        async with self._lock:
            acc = next((a for a in self.accounts if a.get("id") == account_id), None)
            if not acc:
                raise ValueError("Аккаунт не найден")
            if new_password.strip():
                acc["password"] = new_password.strip()
            acc["status"] = "free"
            acc["current_rent_id"] = ""
            acc["password_changing"] = False
            acc["last_password_error"] = ""
            acc["updated_at"] = time.time()
            for r in self.rentals:
                if r.get("account_id") == account_id and r.get("status") in ("active", "expired"):
                    r["status"] = "finished"
            self._persist_all()
            self._add_log(f"Аккаунт {acc.get('login')} проверен и возвращён в продажу")
            grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
            affected_lots = self._collect_lot_int_ids(grp, acc)
        if affected_lots:
            await self.sync_lots_visibility(lot_ids=affected_lots, force=False)
        return acc

    def _spawn_bg_task(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    async def change_account_password_steam(
        self,
        account_id: str,
        *,
        new_password: str = "",
        target_status: str | None = None,
        reason: str = "Вручную",
        raise_on_error: bool = True,
    ) -> dict[str, Any]:
        """Реально меняет пароль Steam-аккаунта через .maFile и сохраняет новый пароль в базу."""
        pwd_lock = self._pwd_locks.setdefault(account_id, asyncio.Lock())
        async with pwd_lock:
            async with self._lock:
                acc = next((a for a in self.accounts if a.get("id") == account_id), None)
                if not acc:
                    raise ValueError("Аккаунт не найден")
                if acc.get("status") == "rented":
                    raise ValueError("Нельзя менять пароль во время активной аренды — сначала завершите аренду")
                prev_status = str(acc.get("status") or "free")
                snap = {
                    "login": str(acc.get("login") or "").strip(),
                    "old_password": str(acc.get("password") or ""),
                    "shared_secret": str(acc.get("shared_secret") or "").strip(),
                    "identity_secret": str(acc.get("identity_secret") or "").strip(),
                    "steam_id": str(acc.get("steam_id") or "").strip(),
                    "device_id": str(acc.get("device_id") or "").strip(),
                }
                acc["password_changing"] = True
                acc["last_password_error"] = ""
                acc["updated_at"] = time.time()
                self._persist_all()

            pwd_len = max(12, min(28, int(self.config.get("auto_password_length") or 16)))
            applied_pwd = ""
            err_msg = ""
            try:
                applied_pwd = await change_steam_password(
                    login=snap["login"],
                    old_password=snap["old_password"],
                    shared_secret=snap["shared_secret"],
                    identity_secret=snap["identity_secret"],
                    steam_id=snap["steam_id"],
                    device_id=snap["device_id"],
                    new_password=str(new_password or "").strip(),
                    password_length=pwd_len,
                )
            except (SteamPasswordChangeError, Exception) as exc:
                err_msg = str(exc) or exc.__class__.__name__

            grp = None
            affected_lots: set[int] = set()
            async with self._lock:
                acc = next((a for a in self.accounts if a.get("id") == account_id), None)
                if not acc:
                    raise ValueError("Аккаунт был удалён во время смены пароля")
                acc["password_changing"] = False
                acc["updated_at"] = time.time()
                grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
                affected_lots = self._collect_lot_int_ids(grp, acc)
                if err_msg:
                    acc["last_password_error"] = err_msg
                    # Безопасность: не возвращаем старый пароль в продажу при автосмене после аренды
                    acc["status"] = "check_needed" if target_status is not None else prev_status
                    self._persist_all()
                    self._add_log(
                        f"Ошибка смены пароля Steam ({snap['login']}, {reason}): {err_msg}",
                        "ERROR",
                    )
                else:
                    acc["password"] = applied_pwd
                    acc["last_password_change_at"] = time.time()
                    acc["last_password_error"] = ""
                    if target_status is not None:
                        acc["status"] = target_status
                        acc["current_rent_id"] = ""
                        if target_status == "free":
                            for r in self.rentals:
                                if r.get("account_id") == account_id and r.get("status") in ("active", "expired"):
                                    r["status"] = "finished"
                    self._persist_all()
                    self._add_log(
                        f"🔐 Пароль Steam для {snap['login']} автоматически обновлён ({reason})"
                        + (" — аккаунт возвращён в продажу" if acc.get("status") == "free" else "")
                    )

            if affected_lots:
                await self.sync_lots_visibility(lot_ids=affected_lots, force=False)
            if err_msg:
                if not raise_on_error:
                    await self._notify_tg(
                        f"⚠️ RentSteam: не удалось автоматически сменить пароль Steam у аккаунта {snap['login']} ({reason}).\n"
                        f"Причина: {err_msg}\n"
                        "Аккаунт переведён в «Нужна проверка», чтобы предыдущий покупатель не сохранил доступ."
                    )
                else:
                    raise ValueError(err_msg)
            return acc

    def _prepare_account_end_of_rental(self, acc: dict[str, Any], now: float) -> bool:
        """Готовит аккаунт после конца аренды. Возвращает True, если нужна смена пароля в Steam."""
        acc["current_rent_id"] = ""
        acc["updated_at"] = now
        if self.config.get("auto_change_password", True):
            # Блокируем повторную выдачу старого пароля на время смены
            acc["status"] = "check_needed"
            acc["password_changing"] = True
            return True
        acc["status"] = "free" if self.config.get("auto_return_to_sale") else "check_needed"
        return False

    def _schedule_end_of_rental_password_rotation(self, account_id: str, reason: str) -> None:
        target_st = "free" if self.config.get("auto_return_to_sale") else "check_needed"
        self._spawn_bg_task(
            self.change_account_password_steam(
                account_id,
                target_status=target_st,
                reason=reason,
                raise_on_error=False,
            )
        )

    # --- Blacklist CRUD ---
    def add_blacklist_entry(self, buyer: str, chat_id: str = "", reason: str = "") -> dict[str, Any]:
        b = str(buyer or "").strip()
        c = str(chat_id or "").strip()
        if not b and not c:
            raise ValueError("Укажите ник покупателя или chat_id")
        for item in self.blacklist:
            if (b and str(item.get("buyer") or "").lower() == b.lower()) or (c and str(item.get("chat_id") or "") == c):
                item["reason"] = str(reason or item.get("reason") or "")
                self._persist_all()
                return item
        entry = {
            "id": _uid("bl"),
            "buyer": b,
            "chat_id": c,
            "reason": str(reason or "Заблокирован продавцом").strip(),
            "created_at": time.time(),
        }
        self.blacklist.insert(0, entry)
        self._persist_all()
        self._add_log(f"Покупатель {b or c} добавлен в чёрный список RentSteam", "WARN")
        return entry

    def remove_blacklist_entry(self, entry_id: str) -> None:
        self.blacklist = [x for x in self.blacklist if x.get("id") != entry_id]
        self._persist_all()
        self._add_log("Покупатель удалён из чёрного списка RentSteam")

    def _is_blacklisted(self, buyer: str, chat_id: int | str) -> dict[str, Any] | None:
        b_low = str(buyer or "").strip().lower()
        c_str = str(chat_id or "").strip()
        for item in self.blacklist:
            ib = str(item.get("buyer") or "").strip().lower()
            ic = str(item.get("chat_id") or "").strip()
            if (b_low and ib and b_low == ib) or (c_str and ic and c_str == ic):
                return item
        return None

    # --------------------------------------------------------------- formatting & matching
    def _prefix(self) -> str:
        return "!"

    def _warn_thresholds(self) -> list[int]:
        """Возвращает отсортированный по убыванию список минут до конца для напоминаний (напр. [15, 10, 5])."""
        if self.config.get("warn_reminders_enabled") is False:
            return []
        raw = self.config.get("warn_minutes_list")
        if isinstance(raw, list) and raw:
            nums = sorted({int(x) for x in raw if str(x).strip().isdigit() and int(x) > 0}, reverse=True)
            if nums:
                return nums
        single = max(0, int(self.config.get("warn_before_minutes") or 0))
        return [single] if single > 0 else []

    def _reset_warn_stages(self, rental: dict[str, Any], now: float | None = None) -> None:
        """Сбрасывает напоминания, сразу помечая пороги, которые уже не в будущем."""
        t = time.time() if now is None else now
        rem_sec = max(0.0, float(rental.get("expires_at") or t) - t)
        stages = self._warn_thresholds()
        rental["warned_expiring"] = False
        rental["warned_stages"] = [m for m in stages if rem_sec <= m * 60 + 5]

    def _get_review_bonus_minutes_for_group(self, group_id: str) -> int:
        if not self.config.get("review_bonus_enabled"):
            return 0
        grp = next((g for g in self.groups if g.get("id") == group_id), None)
        if grp:
            override = int(grp.get("review_bonus_minutes") or 0)
            if override < 0:
                return 0
            if override > 0:
                return override
        return max(0, int(self.config.get("review_bonus_minutes") or 0))

    def _review_bonus_blocks(
        self, group_id: str, review_override: int | None = None
    ) -> tuple[str, str]:
        """Возвращает (блок для delivered, подсказку для followup) если включён бонус за отзыв."""
        if not self.config.get("review_bonus_enabled"):
            return "", ""
        if review_override is not None:
            mins = max(0, int(review_override))
        else:
            mins = self._get_review_bonus_minutes_for_group(group_id)
        if mins <= 0:
            return "", ""
        min_stars = max(1, min(5, int(self.config.get("review_bonus_min_stars") or 5)))
        dur = format_duration_ru(mins * 60)
        stars_txt = "5★" if min_stars == 5 else f"{min_stars}–5★"
        block = f"\n\n🎁 Бонус: оставьте отзыв ({stars_txt}) и получите +{dur} аренды автоматически!"
        hint = f" (подарим +{dur} времени за отзыв {stars_txt})"
        return block, hint

    def _render_tpl(self, tpl_key: str, **fields: Any) -> str:
        tpl = str((self.config.get("templates") or {}).get(tpl_key) or DEFAULT_TEMPLATES.get(tpl_key) or "")
        extra_fields = {k: v for k, v in fields.items() if k not in ("buyer", "username", "chat_id", "order_id")}
        if "remaining" in extra_fields and "remaining_text" not in extra_fields:
            extra_fields["remaining_text"] = extra_fields["remaining"]
        ctx = build_template_context(
            username=str(fields.get("buyer") or fields.get("username") or "Покупатель"),
            chat_id=fields.get("chat_id", ""),
            chat_name=str(fields.get("buyer") or fields.get("username") or "Покупатель"),
            order_id=str(fields.get("order_id") or ""),
            order_title=str(fields.get("group_name") or ""),
            cmd_prefix=self._prefix(),
            **extra_fields,
        )
        return render_template(tpl, ctx)

    @staticmethod
    def _clean_order_desc(desc: str) -> tuple[str, int]:
        raw = str(desc or "").strip()
        amount = 1
        m = re.search(r",\s*(\d+)\s*шт\.?\s*$", raw, re.IGNORECASE)
        if m:
            amount = max(1, int(m.group(1)))
            raw = raw[: m.start()].strip()
        return raw, amount

    def _eligible_free_accounts(
        self, group_id: str, preferred_lot_id: str = ""
    ) -> list[dict[str, Any]]:
        """Возвращает свободные аккаунты, подходящие для выдачи по группе и (опционально) lot_id."""
        gid = str(group_id or "").strip()
        lot_id = str(preferred_lot_id or "").strip()
        primary: list[dict[str, Any]] = []
        secondary: list[dict[str, Any]] = []
        for a in self.accounts:
            if a.get("status") != "free":
                continue
            a_gid = str(a.get("group_id") or "").strip()
            a_lots = [
                str(x.get("id") or "").strip()
                for x in (a.get("lot_ids") or [])
                if isinstance(x, dict) and str(x.get("id") or "").strip()
            ]
            if gid and a_gid != gid:
                # Аккаунт без группы может быть привязан напрямую по lot_id
                if not (lot_id and lot_id in a_lots):
                    continue
            elif not gid and lot_id and lot_id not in a_lots:
                continue

            if lot_id:
                if lot_id in a_lots:
                    primary.append(a)
                elif not a_lots and a_gid == gid:
                    secondary.append(a)
            else:
                if not a_lots:
                    primary.append(a)
                else:
                    secondary.append(a)
        return primary + secondary

    def _match_group_for_order(
        self, order: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int]:
        desc_raw = str(order.get("description") or "")
        clean_desc, parsed_amount = self._clean_order_desc(desc_raw)
        amount = max(1, int(order.get("amount") or parsed_amount or 1))
        low_desc = clean_desc.lower()
        order_lot_id = str(order.get("lot_id") or "").strip()

        candidates: list[tuple[int, int, dict[str, Any], dict[str, Any] | None]] = []

        for grp in self.groups:
            score = 0
            grp_best_lot: dict[str, Any] | None = None
            for item in grp.get("lot_ids") or []:
                if not isinstance(item, dict):
                    continue
                lid = str(item.get("id") or "").strip()
                ltitle = str(item.get("title") or "").strip().lower()
                item_score = 0
                if order_lot_id and lid and order_lot_id == lid:
                    item_score = 1000
                elif ltitle:
                    clean_lot_title, _ = self._clean_order_desc(ltitle)
                    if clean_lot_title and clean_lot_title == low_desc:
                        item_score = 500 + len(clean_lot_title)
                    elif clean_lot_title and (clean_lot_title in low_desc or low_desc in clean_lot_title):
                        item_score = 200 + min(len(clean_lot_title), len(low_desc))
                if item_score > score:
                    score = item_score
                    grp_best_lot = item
            kw_raw = str(grp.get("lot_keywords") or "").strip()
            if kw_raw:
                for kw in [k.strip().lower() for k in kw_raw.split(",") if k.strip()]:
                    if kw in low_desc:
                        score = max(score, 100 + len(kw))
            if score > 0:
                matched_lid = str((grp_best_lot or {}).get("id") or order_lot_id or "").strip()
                free_bonus = 1 if self._eligible_free_accounts(str(grp.get("id") or ""), matched_lid) else 0
                candidates.append((score, free_bonus, grp, grp_best_lot))

        # Дополнительно проверяем лоты, привязанные напрямую к аккаунтам
        for acc in self.accounts:
            acc_lots = acc.get("lot_ids") or []
            if not acc_lots:
                continue
            score = 0
            acc_best_lot: dict[str, Any] | None = None
            for item in acc_lots:
                if not isinstance(item, dict):
                    continue
                lid = str(item.get("id") or "").strip()
                ltitle = str(item.get("title") or "").strip().lower()
                item_score = 0
                if order_lot_id and lid and order_lot_id == lid:
                    item_score = 1000
                elif ltitle:
                    clean_lot_title, _ = self._clean_order_desc(ltitle)
                    if clean_lot_title and clean_lot_title == low_desc:
                        item_score = 500 + len(clean_lot_title)
                    elif clean_lot_title and (clean_lot_title in low_desc or low_desc in clean_lot_title):
                        item_score = 200 + min(len(clean_lot_title), len(low_desc))
                if item_score > score:
                    score = item_score
                    acc_best_lot = item
            if score > 0:
                parent_grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
                if parent_grp is None:
                    parent_grp = {
                        "id": "",
                        "name": str(acc.get("label") or acc.get("login") or "Steam"),
                        "rent_minutes": 60,
                        "review_bonus_minutes": 0,
                        "max_codes_per_rent": 0,
                        "max_active_per_buyer": 0,
                        "lot_ids": acc_lots,
                        "auto_hide_empty": bool(acc.get("auto_hide_empty", True)),
                        "notes": "",
                    }
                free_bonus = 1 if acc.get("status") == "free" else 0
                candidates.append((score, free_bonus, parent_grp, acc_best_lot))

        if not candidates:
            return None, None, amount
        candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
        _, _, best_group, best_lot = candidates[0]
        return best_group, best_lot, amount

    def _find_active_rentals_for_buyer(self, chat_id: int | str, buyer: str = "") -> list[dict[str, Any]]:
        now = time.time()
        cid_str = str(chat_id or "").strip()
        b_low = str(buyer or "").strip().lower()
        matched: list[dict[str, Any]] = []
        for r in self.rentals:
            if r.get("status") != "active" or float(r.get("expires_at") or 0) <= now:
                continue
            r_cid = str(r.get("chat_id") or "").strip()
            r_buyer = str(r.get("buyer") or "").strip().lower()
            if cid_str and r_cid and cid_str == r_cid:
                matched.append(r)
            elif b_low and r_buyer and b_low == r_buyer:
                matched.append(r)
        return sorted(matched, key=lambda x: float(x.get("started_at") or 0))

    def _format_rentals_lines(self, rentals: list[dict[str, Any]], with_passwords: bool = False) -> str:
        now = time.time()
        lines: list[str] = []
        for idx, r in enumerate(rentals, 1):
            rem = format_duration_ru(float(r.get("expires_at") or 0) - now)
            exp_dt = datetime.fromtimestamp(float(r.get("expires_at") or 0)).strftime("%d.%m %H:%M")
            bonus_tag = " ⭐" if r.get("review_bonus_granted") else ""
            if with_passwords:
                acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                pwd = str((acc or {}).get("password") or "—")
                lines.append(
                    f"{idx}) Логин: {r.get('login')} | Пароль: {pwd} | до {exp_dt} (осталось {rem}){bonus_tag}"
                )
            else:
                lines.append(
                    f"{idx}) {r.get('login')} ({r.get('group_name')}) — осталось {rem} (до {exp_dt}){bonus_tag}"
                )
        return "\n".join(lines)

    def _format_games_availability(self) -> str:
        """Формирует список игр со статусом каждого аккаунта (эмодзи + текст, без логинов и паролей)."""
        blocks: list[str] = []
        for g in self.groups:
            gid = g.get("id")
            accs = [a for a in self.accounts if a.get("group_id") == gid and a.get("status") != "disabled"]
            if not accs:
                continue
            g_name = str(g.get("name") or "").strip()
            g_game = str(g.get("game_name") or "").strip()
            if g_game and re.sub(r"\s+", "", g_game.lower()) != re.sub(r"\s+", "", g_name.lower()):
                title = f"{g_game} ({g_name})"
            else:
                title = g_game or g_name
            free_cnt = sum(1 for a in accs if a.get("status") == "free")
            busy_cnt = len(accs) - free_cnt
            slot_lines: list[str] = []
            if len(accs) <= 12:
                for idx, a in enumerate(accs, 1):
                    st = a.get("status")
                    if st == "free":
                        slot_lines.append(f"  🟢 Аккаунт #{idx} — свободен")
                    elif st == "check_needed":
                        slot_lines.append(f"  🟡 Аккаунт #{idx} — занят (проверка доступа)")
                    else:
                        slot_lines.append(f"  🔴 Аккаунт #{idx} — занят")
            summary = f"🟢 свободно {free_cnt}" if busy_cnt == 0 else (
                f"🔴 все заняты ({busy_cnt})" if free_cnt == 0 else f"🟢 свободно {free_cnt} • 🔴 занято {busy_cnt}"
            )
            block = f"🎯 {title} ({summary})"
            if slot_lines:
                block += "\n" + "\n".join(slot_lines)
            blocks.append(block)
        if not blocks:
            return "📭 Пока нет доступных игровых аккаунтов."
        return "\n\n".join(blocks)

    # --------------------------------------------------------------- Order, Bonus & Rental Execution
    async def issue_rental_manual(
        self,
        *,
        group_id: str,
        buyer: str,
        chat_id: int | str,
        order_id: str = "",
        minutes: int | None = None,
        account_id: str = "",
        notify_chat: bool = True,
    ) -> dict[str, Any]:
        """Вручную выдаёт свободную аренду и при желании отправляет данные покупателю в чат."""
        async with self._lock:
            grp = next((g for g in self.groups if g.get("id") == group_id), None)
            if not grp:
                raise ValueError("Группа лотов не найдена")
            if account_id:
                acc = next((a for a in self.accounts if a.get("id") == account_id and a.get("status") == "free"), None)
                if not acc:
                    raise ValueError("Выбранный аккаунт не свободен")
            else:
                acc = next((a for a in self.accounts if a.get("group_id") == group_id and a.get("status") == "free"), None)
                if not acc:
                    raise ValueError("В группе нет свободных аккаунтов")

            dur_min = max(1, int(minutes or grp.get("rent_minutes") or 60))
            now = time.time()
            expires_at = now + dur_min * 60
            oid = (order_id or f"MAN-{secrets.token_hex(3).upper()}").lstrip("#")
            rental = {
                "id": _uid("rnt"),
                "order_id": oid,
                "chat_id": str(chat_id or ""),
                "buyer": str(buyer or "Покупатель"),
                "group_id": grp["id"],
                "group_name": grp["name"],
                "account_id": acc["id"],
                "account_label": acc.get("label") or acc["login"],
                "login": acc["login"],
                "amount": 1,
                "planned_minutes": dur_min,
                "started_at": now,
                "expires_at": expires_at,
                "codes_issued": 0,
                "max_codes": int(grp.get("max_codes_per_rent") or 0),
                "extended_count": 0,
                "review_bonus_granted": False,
                "review_bonus_minutes": 0,
                "review_bonus_stars": 0,
                "followup_sent": False,
                "status": "active",
                "warned_expiring": False,
                "delivered_at": now,
                "delivered_sent": False,
            }
            self._reset_warn_stages(rental, now)
            acc["status"] = "rented"
            acc["current_rent_id"] = rental["id"]
            acc["last_buyer"] = rental["buyer"]
            acc["last_rent_at"] = now
            acc["total_rents"] = int(acc.get("total_rents") or 0) + 1
            acc["updated_at"] = now
            acc.pop("last_guard_code_at", None)
            self._guard_cooldowns.pop(acc["id"], None)
            self.rentals.append(rental)
            self._persist_all()

        exp_str = datetime.fromtimestamp(rental["expires_at"]).strftime("%d.%m %H:%M")
        rem_str = format_duration_ru(rental["expires_at"] - time.time())
        notes = str(grp.get("notes") or "").strip()
        notes_block = f"\n\n📝 Примечание: {notes}" if notes else ""
        bonus_block, _ = self._review_bonus_blocks(grp["id"])
        if notify_chat and chat_id:
            msg = self._render_tpl(
                "delivered",
                buyer=rental["buyer"],
                chat_id=chat_id,
                order_id=oid,
                group_name=grp["name"],
                login=acc["login"],
                password=acc["password"],
                expires_at=exp_str,
                remaining=rem_str,
                review_bonus_block=bonus_block,
                group_notes_block=notes_block,
            )
            if await self._send_fp_chat(chat_id, msg):
                rental["delivered_sent"] = True
                self._persist_all()
        self._add_log(f"Выдан аккаунт {acc['login']} покупателю {rental['buyer']} по заказу #{oid} на {dur_min} мин.")
        affected_lots = self._collect_lot_int_ids(grp, acc)
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)
        return rental

    async def grant_review_bonus(
        self,
        *,
        order_id: str = "",
        chat_id: int | str = "",
        buyer: str = "",
        rating: int = 5,
        add_minutes: int | None = None,
        rental_id: str = "",
        notify_chat: bool = True,
    ) -> dict[str, Any] | None:
        """Начисляет бонусное время за отзыв к заказу / активной аренде."""
        oid = str(order_id or "").lstrip("#").strip()
        rental: dict[str, Any] | None = None
        added_min = 0

        async with self._lock:
            candidates = list(reversed(self.rentals))
            if rental_id:
                rental = next((r for r in candidates if r.get("id") == rental_id), None)
            elif oid:
                rental = next((r for r in candidates if r.get("order_id") == oid and r.get("status") == "active"), None)
                if rental is None:
                    rental = next((r for r in candidates if r.get("order_id") == oid), None)
            if rental is None and (chat_id or buyer):
                active = self._find_active_rentals_for_buyer(chat_id, buyer)
                if active:
                    rental = active[-1]
            if rental is None:
                return None

            if rental.get("review_bonus_granted") and not rental_id:
                return None

            if add_minutes is not None:
                added_min = int(add_minutes)
            elif rental.get("review_bonus_override") is not None:
                added_min = max(0, int(rental["review_bonus_override"]))
            else:
                added_min = self._get_review_bonus_minutes_for_group(str(rental.get("group_id") or ""))
            if added_min <= 0:
                return None

            now = time.time()
            base = max(now, float(rental.get("expires_at") or now))
            rental["expires_at"] = base + added_min * 60
            rental["status"] = "active"
            self._reset_warn_stages(rental, now)
            rental["review_bonus_granted"] = True
            rental["review_bonus_minutes"] = int(rental.get("review_bonus_minutes") or 0) + added_min
            rental["review_bonus_stars"] = int(rating or 5)
            acc = next((a for a in self.accounts if a.get("id") == rental.get("account_id")), None)
            reactivated_acc = False
            if acc and acc.get("status") != "disabled":
                reactivated_acc = acc.get("status") != "rented"
                acc["status"] = "rented"
                acc["current_rent_id"] = rental["id"]
                acc["updated_at"] = now
            self._persist_all()

        if reactivated_acc and acc is not None:
            grp_obj = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
            affected_lots = self._collect_lot_int_ids(grp_obj, acc)
            if affected_lots:
                self._schedule_lots_sync(affected_lots, force=False)

        target_cid = chat_id or rental.get("chat_id") or ""
        if notify_chat and target_cid:
            exp_str = datetime.fromtimestamp(float(rental["expires_at"])).strftime("%d.%m %H:%M")
            rem_str = format_duration_ru(float(rental["expires_at"]) - time.time())
            msg = self._render_tpl(
                "review_bonus",
                buyer=rental.get("buyer") or buyer,
                chat_id=target_cid,
                order_id=oid or rental.get("order_id"),
                group_name=rental.get("group_name"),
                login=rental.get("login"),
                rating=int(rating or 5),
                added_time=format_duration_ru(added_min * 60),
                expires_at=exp_str,
                remaining=rem_str,
            )
            await self._send_fp_chat(target_cid, msg)
        self._add_log(
            f"⭐ Начислен бонус за отзыв ({rating}★): +{added_min} мин. к {rental.get('login')} ({rental.get('buyer')})"
        )
        return rental

    async def _handle_paid_order(self, order: dict[str, Any]) -> None:
        if not self.config.get("auto_issue", True):
            return
        oid = str(order.get("order_id") or "").lstrip("#").strip()
        if not oid:
            return
        if oid in set(self.config.get("processed_orders") or []):
            return

        grp, matched_lot, amount = self._match_group_for_order(order)
        if not grp:
            return

        # Читаем #Hours:X, #Review:Y, #Codes:Z из подробного описания заказа FunPay (если доступно)
        order_tags: dict[str, Any] = {"hours": None, "review_hours": None, "codes": None}
        full_desc_override = str(order.get("full_description") or "")
        if full_desc_override:
            order_tags = parse_lot_description_tags(full_desc_override)
        else:
            try:
                from app.core.template_vars import fetch_order_template_info_sync  # noqa: PLC0415

                gk_ord, ua_ord = await self._get_fp_auth()
                if gk_ord:
                    ord_info = await asyncio.to_thread(fetch_order_template_info_sync, gk_ord, ua_ord, oid)
                    order_tags = parse_lot_description_tags(str(ord_info.get("order_full_desc") or ""))
            except Exception:
                pass

        buyer = str(order.get("buyer") or "Покупатель")
        chat_id = await self._resolve_buyer_chat_id(buyer, order.get("buyer_chat_id") or "")
        self._seeded_paid_orders.add(oid)

        # Проверка чёрного списка
        bl_hit = self._is_blacklisted(buyer, chat_id)
        if bl_hit is not None:
            async with self._lock:
                processed = set(self.config.get("processed_orders") or [])
                processed.add(oid)
                self.config["processed_orders"] = list(processed)[-2000:]
                self._persist_all()
            self._add_log(
                f"⛔ Заказ #{oid} от {buyer} заблокирован чёрным списком ({bl_hit.get('reason')})",
                "WARN",
            )
            await self._notify_tg(f"⛔ RentSteam: заказ #{oid} от {buyer} отклонён (покупатель в ЧС).")
            if not self.config.get("blacklist_silent") and chat_id:
                msg = self._render_tpl("blacklisted", buyer=buyer, chat_id=chat_id, order_id=oid, group_name=grp["name"])
                await self._send_fp_chat(chat_id, msg)
            return

        # Определяем срок аренды (#Hours:X на странице заказа -> кэш лота -> дефолт подгруппы)
        if order_tags.get("hours") is not None:
            dur_per_unit = max(1, round(float(order_tags["hours"]) * 60))
        elif matched_lot and matched_lot.get("hours") is not None:
            dur_per_unit = max(1, round(float(matched_lot["hours"]) * 60))
        else:
            dur_per_unit = max(1, int(grp.get("rent_minutes") or 60))
        add_minutes = dur_per_unit * amount if self.config.get("scale_by_amount", True) else dur_per_unit

        # Определяем бонус за отзыв (#Review:X из описания лота -> кэш лота -> None/группа)
        review_override: int | None = None
        if order_tags.get("review_hours") is not None:
            review_override = max(0, round(float(order_tags["review_hours"]) * 60))
        elif matched_lot and matched_lot.get("review_hours") is not None:
            review_override = max(0, round(float(matched_lot["review_hours"]) * 60))

        max_codes_val = 0
        matched_lot_id = str((matched_lot or {}).get("id") or order.get("lot_id") or "").strip()

        action_kind = ""
        rental: dict[str, Any] | None = None
        acc: dict[str, Any] | None = None

        async with self._lock:
            processed = set(self.config.get("processed_orders") or [])
            if oid in processed:
                return
            processed.add(oid)
            self.config["processed_orders"] = list(processed)[-2000:]

            now = time.time()
            active_in_group = [
                r
                for r in self._find_active_rentals_for_buyer(chat_id, buyer)
                if r.get("group_id") == grp.get("id")
            ]
            max_per_buyer = int(grp.get("max_active_per_buyer") or 0)
            eligible_free = self._eligible_free_accounts(str(grp.get("id") or ""), matched_lot_id)
            has_free = len(eligible_free) > 0
            can_add_more = (max_per_buyer == 0 or len(active_in_group) < max_per_buyer)
            should_extend = (
                (self.config.get("extension_mode", "extend_active") == "extend_active" and len(active_in_group) > 0)
                or (max_per_buyer > 0 and len(active_in_group) >= max_per_buyer and len(active_in_group) > 0)
            )

            split_summary_lines: list[str] = []
            pending_ext: dict[str, Any] | None = None
            if should_extend:
                if len(active_in_group) == 1 and has_free and can_add_more:
                    pending_ext = {
                        "id": _uid("ext"),
                        "order_id": oid,
                        "chat_id": str(chat_id or ""),
                        "buyer": buyer,
                        "group_id": grp["id"],
                        "group_name": grp["name"],
                        "preferred_lot_id": matched_lot_id,
                        "add_minutes": add_minutes,
                        "review_override": review_override,
                        "allow_new": True,
                        "created_at": now,
                    }
                    self.config.setdefault("pending_extensions", []).append(pending_ext)
                    action_kind = "pending_extension"
                elif len(active_in_group) == 1:
                    rental = active_in_group[0]
                    rental["expires_at"] = float(rental.get("expires_at") or now) + add_minutes * 60
                    rental["extended_count"] = int(rental.get("extended_count") or 0) + 1
                    self._reset_warn_stages(rental, now)
                    if review_override is not None:
                        rental["review_bonus_override"] = review_override
                    acc = next((a for a in self.accounts if a.get("id") == rental.get("account_id")), None)
                    action_kind = "extended"
                else:
                    multi_mode = str(self.config.get("multi_extend_mode") or "ask_buyer")
                    if multi_mode == "split_evenly":
                        cnt = len(active_in_group)
                        base_m, rem_m = divmod(add_minutes, cnt)
                        for idx_r, r_item in enumerate(active_in_group):
                            share_m = base_m + (1 if idx_r < rem_m else 0)
                            if share_m <= 0:
                                continue
                            r_item["expires_at"] = float(r_item.get("expires_at") or now) + share_m * 60
                            r_item["extended_count"] = int(r_item.get("extended_count") or 0) + 1
                            self._reset_warn_stages(r_item, now)
                            if review_override is not None:
                                r_item["review_bonus_override"] = review_override
                            exp_r = datetime.fromtimestamp(float(r_item["expires_at"])).strftime("%d.%m %H:%M")
                            split_summary_lines.append(
                                f"• {r_item.get('login')}: +{format_duration_ru(share_m * 60)} (до {exp_r})"
                            )
                        rental = active_in_group[0]
                        action_kind = "extended_split"
                    elif multi_mode == "earliest_expiring":
                        rental = min(active_in_group, key=lambda x: float(x.get("expires_at") or 0))
                        rental["expires_at"] = float(rental.get("expires_at") or now) + add_minutes * 60
                        rental["extended_count"] = int(rental.get("extended_count") or 0) + 1
                        self._reset_warn_stages(rental, now)
                        if review_override is not None:
                            rental["review_bonus_override"] = review_override
                        acc = next((a for a in self.accounts if a.get("id") == rental.get("account_id")), None)
                        action_kind = "extended"
                    else:
                        pending_ext = {
                            "id": _uid("ext"),
                            "order_id": oid,
                            "chat_id": str(chat_id or ""),
                            "buyer": buyer,
                            "group_id": grp["id"],
                            "group_name": grp["name"],
                            "preferred_lot_id": matched_lot_id,
                            "add_minutes": add_minutes,
                            "review_override": review_override,
                            "allow_new": bool(has_free and can_add_more),
                            "created_at": now,
                        }
                        self.config.setdefault("pending_extensions", []).append(pending_ext)
                        action_kind = "pending_extension"
            else:
                acc = eligible_free[0] if eligible_free else None
                if not acc:
                    rental = {
                        "id": _uid("rnt"),
                        "order_id": oid,
                        "chat_id": str(chat_id or ""),
                        "buyer": buyer,
                        "group_id": grp["id"],
                        "group_name": grp["name"],
                        "account_id": "",
                        "account_label": "Ожидает свободный аккаунт",
                        "login": "Ожидает",
                        "amount": amount,
                        "planned_minutes": add_minutes,
                        "started_at": now,
                        "expires_at": 0,
                        "codes_issued": 0,
                        "max_codes": max_codes_val,
                        "extended_count": 0,
                        "review_bonus_override": review_override,
                        "review_bonus_granted": False,
                        "review_bonus_minutes": 0,
                        "review_bonus_stars": 0,
                        "followup_sent": False,
                        "paused": False,
                        "paused_remaining_sec": 0.0,
                        "status": "waiting",
                        "warned_expiring": False,
                        "delivered_at": 0,
                        "delivered_sent": False,
                    }
                    self.rentals.append(rental)
                    action_kind = "no_free"
                else:
                    expires_at = now + add_minutes * 60
                    rental = {
                        "id": _uid("rnt"),
                        "order_id": oid,
                        "chat_id": str(chat_id or ""),
                        "buyer": buyer,
                        "group_id": grp["id"],
                        "group_name": grp["name"],
                        "account_id": acc["id"],
                        "account_label": acc.get("label") or acc["login"],
                        "login": acc["login"],
                        "amount": amount,
                        "planned_minutes": add_minutes,
                        "started_at": now,
                        "expires_at": expires_at,
                        "codes_issued": 0,
                        "max_codes": max_codes_val,
                        "extended_count": 0,
                        "review_bonus_override": review_override,
                        "review_bonus_granted": False,
                        "review_bonus_minutes": 0,
                        "review_bonus_stars": 0,
                        "followup_sent": False,
                        "status": "active",
                        "warned_expiring": False,
                        "delivered_at": now,
                        "delivered_sent": False,
                    }
                    self._reset_warn_stages(rental, now)
                    acc["status"] = "rented"
                    acc["current_rent_id"] = rental["id"]
                    acc["last_buyer"] = buyer
                    acc["last_rent_at"] = now
                    acc["total_rents"] = int(acc.get("total_rents") or 0) + 1
                    acc["updated_at"] = now
                    acc.pop("last_guard_code_at", None)
                    self._guard_cooldowns.pop(acc["id"], None)
                    self.rentals.append(rental)
                    action_kind = "delivered"

            self._persist_all()

        if action_kind == "no_free":
            self._add_log(f"Заказ #{oid}: нет свободных аккаунтов в группе «{grp['name']}»", "WARN")
            await self._notify_tg(f"⚠️ RentSteam: по заказу #{oid} ({buyer}) нет свободных аккаунтов в группе «{grp['name']}»!")
            if chat_id:
                msg = self._render_tpl("no_free_accounts", buyer=buyer, chat_id=chat_id, order_id=oid, group_name=grp["name"])
                await self._send_fp_chat(chat_id, msg)
            affected_lots = self._collect_lot_int_ids(grp)
            if matched_lot_id.isdigit():
                affected_lots.add(int(matched_lot_id))
            if affected_lots:
                self._schedule_lots_sync(affected_lots, force=False)
            return

        if action_kind == "pending_extension" and pending_ext is not None:
            even_min = max(1, add_minutes // max(1, len(active_in_group)))
            added_str = format_duration_ru(add_minutes * 60)
            if chat_id:
                if len(active_in_group) == 1 and pending_ext.get("allow_new"):
                    r0 = active_in_group[0]
                    exp0 = datetime.fromtimestamp(float(r0.get("expires_at") or time.time())).strftime("%d.%m %H:%M")
                    msg = (
                        f"⏳ Заказ #{oid} оплачен (+{added_str} в «{grp['name']}»).\n\n"
                        f"У вас уже есть активный аккаунт: {r0.get('login')} (до {exp0}).\n"
                        f"• Напишите «новый» — выдадим 2-й отдельный аккаунт на +{added_str}\n"
                        f"• Напишите «продлить» (или 1) — продлим текущий {r0.get('login')} на +{added_str}"
                    )
                else:
                    msg = self._render_tpl(
                        "multi_extend_prompt",
                        buyer=buyer,
                        chat_id=chat_id,
                        order_id=oid,
                        group_name=grp["name"],
                        added_time=added_str,
                        even_added_time=format_duration_ru(even_min * 60),
                        active_count=len(active_in_group),
                        accounts_numbered=self._format_rentals_lines(active_in_group, with_passwords=False),
                    )
                    if pending_ext.get("allow_new"):
                        msg += f"\n\n💡 Либо напишите «новый» — выдадим ещё один отдельный аккаунт на +{added_str}."
                await self._send_fp_chat(chat_id, msg)
            self._add_log(
                f"Заказ #{oid} (+{add_minutes} мин.): покупатель {buyer} выбирает ({len(active_in_group)} акт.)"
            )
            return

        if action_kind == "extended_split":
            if chat_id:
                summary_txt = "\n".join(split_summary_lines)
                msg = (
                    f"⏳ Заказ #{oid} (+{format_duration_ru(add_minutes * 60)}) распределён поровну между вашими аккаунтами:\n"
                    f"{summary_txt}"
                )
                await self._send_fp_chat(chat_id, msg)
            self._add_log(f"Заказ #{oid}: +{add_minutes} мин. распределены поровну для {buyer}")
            return

        assert rental is not None
        exp_str = datetime.fromtimestamp(float(rental["expires_at"])).strftime("%d.%m %H:%M")
        rem_str = format_duration_ru(float(rental["expires_at"]) - time.time())
        if action_kind == "extended":
            msg = self._render_tpl(
                "extended",
                buyer=buyer,
                chat_id=chat_id,
                order_id=oid,
                group_name=grp["name"],
                login=rental["login"],
                added_time=format_duration_ru(add_minutes * 60),
                expires_at=exp_str,
                remaining=rem_str,
            )
            if chat_id:
                await self._send_fp_chat(chat_id, msg)
            self._add_log(f"Продлена аренда {rental['login']} для {buyer} (+{add_minutes} мин., заказ #{oid})")
            return

        assert acc is not None
        notes = str(grp.get("notes") or "").strip()
        notes_block = f"\n\n📝 Примечание: {notes}" if notes else ""
        bonus_block, _ = self._review_bonus_blocks(grp["id"], review_override=review_override)
        if chat_id:
            msg = self._render_tpl(
                "delivered",
                buyer=buyer,
                chat_id=chat_id,
                order_id=oid,
                group_name=grp["name"],
                login=acc["login"],
                password=acc["password"],
                expires_at=exp_str,
                remaining=rem_str,
                review_bonus_block=bonus_block,
                group_notes_block=notes_block,
            )
            if await self._send_fp_chat(chat_id, msg):
                rental["delivered_sent"] = True
                self._persist_all()
        else:
            self._add_log(
                f"Заказ #{oid}: чат покупателя {buyer} пока не найден, реквизиты отправятся при первом сообщении в чат",
                "WARN",
            )
        self._add_log(f"Автовыдача {acc['login']} для {buyer} (заказ #{oid}, {add_minutes} мин.)")
        affected_lots = self._collect_lot_int_ids(grp, acc)
        if matched_lot_id.isdigit():
            affected_lots.add(int(matched_lot_id))
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)

    async def _handle_refund_order(self, order_id: str) -> None:
        oid = str(order_id or "").lstrip("#").strip()
        if not oid:
            return
        affected_lots: set[int] = set()
        to_rotate: list[str] = []
        now = time.time()
        async with self._lock:
            for r in self.rentals:
                if r.get("order_id") == oid and r.get("status") == "active":
                    r["status"] = "cancelled"
                    r["paused"] = False
                    acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                    if acc:
                        if self._prepare_account_end_of_rental(acc, now):
                            to_rotate.append(str(acc["id"]))
                        else:
                            grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
                            affected_lots.update(self._collect_lot_int_ids(grp, acc))
                    self._add_log(f"Возврат по заказу #{oid} — аренда {r.get('login')} остановлена", "WARN")
            self._persist_all()
        for aid in to_rotate:
            self._schedule_end_of_rental_password_rotation(aid, f"Возврат заказа #{oid}")
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)

    async def extend_rental(self, rental_id: str, add_minutes: int, notify_chat: bool = True) -> dict[str, Any]:
        affected_lots: set[int] = set()
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            now = time.time()
            base = max(now, float(r.get("expires_at") or now))
            r["expires_at"] = base + max(1, int(add_minutes)) * 60
            r["status"] = "active"
            self._reset_warn_stages(r, now)
            r["extended_count"] = int(r.get("extended_count") or 0) + 1
            acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            if acc:
                was_rented = acc.get("status") == "rented"
                acc["status"] = "rented"
                acc["current_rent_id"] = r["id"]
                if not was_rented:
                    grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
                    affected_lots.update(self._collect_lot_int_ids(grp, acc))
            self._persist_all()
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)
        if notify_chat and r.get("chat_id"):
            exp_str = datetime.fromtimestamp(float(r["expires_at"])).strftime("%d.%m %H:%M")
            rem_str = format_duration_ru(max(0.0, float(r["expires_at"]) - time.time() + 10))
            msg = self._render_tpl(
                "extended",
                buyer=r.get("buyer"),
                chat_id=r.get("chat_id"),
                order_id=r.get("order_id"),
                group_name=r.get("group_name"),
                login=r.get("login"),
                added_time=format_duration_ru(max(1, int(add_minutes)) * 60),
                expires_at=exp_str,
                remaining=rem_str,
            )
            await self._send_fp_chat(r["chat_id"], msg)
        self._add_log(f"Аренда {r.get('login')} продлена на +{add_minutes} мин.")
        return r

    async def finish_rental_with_report(
        self, rental_id: str, notify_chat: bool = True
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        grp = None
        acc = None
        acc_to_rotate = ""
        acc_login_hint = ""
        auto_change_enabled = bool(self.config.get("auto_change_password", True))
        skipped_reason = ""
        now = time.time()
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            was_active = r.get("status") == "active"
            r["status"] = "expired"
            r["paused"] = False
            r["expires_at"] = min(float(r.get("expires_at") or now), now)
            acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            if not acc:
                skipped_reason = "Аккаунт Steam не привязан к этой аренде"
            else:
                acc_login_hint = str(acc.get("login") or r.get("login") or "")
                cur_rid = str(acc.get("current_rent_id") or "")
                other_active = (
                    acc.get("status") == "rented"
                    and cur_rid
                    and cur_rid != r["id"]
                    and any(x.get("id") == cur_rid and x.get("status") == "active" for x in self.rentals)
                )
                if other_active:
                    skipped_reason = f"Аккаунт {acc_login_hint} уже занят другой активной арендой"
                elif acc.get("password_changing"):
                    skipped_reason = f"Для {acc_login_hint} уже выполняется смена пароля Steam"
                elif self._prepare_account_end_of_rental(acc, now):
                    acc_to_rotate = str(acc["id"])
                else:
                    skipped_reason = "Автосмена пароля отключена в настройках RentSteam"
                    grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
            self._persist_all()
        if notify_chat and r.get("chat_id") and was_active:
            msg = self._render_tpl(
                "expired",
                buyer=r.get("buyer"),
                chat_id=r.get("chat_id"),
                order_id=r.get("order_id"),
                group_name=r.get("group_name"),
                login=r.get("login"),
            )
            await self._send_fp_chat(r["chat_id"], msg)
        self._add_log(f"Аренда {r.get('login')} завершена досрочно")
        if acc_to_rotate:
            target_st = "free" if self.config.get("auto_return_to_sale") else "check_needed"
            await self.change_account_password_steam(
                acc_to_rotate,
                target_status=target_st,
                reason="Досрочное завершение",
                raise_on_error=False,
            )
        else:
            affected_lots = self._collect_lot_int_ids(grp, acc)
            if affected_lots:
                await self.sync_lots_visibility(lot_ids=affected_lots, force=False)

        async with self._lock:
            acc_after = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            pwd_err = str(acc_after.get("last_password_error") or "") if (acc_after and acc_to_rotate) else ""
            finish_report = {
                "rental_id": str(r.get("id") or ""),
                "account_id": str(r.get("account_id") or ""),
                "account_login": str((acc_after or {}).get("login") or acc_login_hint or r.get("login") or ""),
                "auto_change_enabled": auto_change_enabled,
                "password_attempted": bool(acc_to_rotate),
                "password_rotated": bool(acc_to_rotate and acc_after and not pwd_err),
                "password_error": pwd_err,
                "account_status": str((acc_after or {}).get("status") or ""),
                "skipped_reason": skipped_reason,
            }
        return r, finish_report

    async def finish_rental(self, rental_id: str, notify_chat: bool = True) -> dict[str, Any]:
        r, _ = await self.finish_rental_with_report(rental_id, notify_chat=notify_chat)
        return r

    async def apply_pending_extension(
        self, pending_id: str, selector: str, notify_chat: bool = True
    ) -> dict[str, Any]:
        """Применяет отложенное продление на конкретный аккаунт или делит поровну на все."""
        sel = str(selector or "").strip()
        if not sel:
            raise ValueError("Укажите аккаунт или 'all'")
        reply_msg = ""
        target_cid = ""

        async with self._lock:
            pending_list = list(self.config.get("pending_extensions") or [])
            idx_p = next((i for i, x in enumerate(pending_list) if x.get("id") == pending_id), None)
            if idx_p is None:
                raise ValueError("Ожидающее продление не найдено")
            p = pending_list[idx_p]
            add_min = max(1, int(p.get("add_minutes") or 60))
            rev_ovr = p.get("review_override")
            buyer = str(p.get("buyer") or "")
            target_cid = str(p.get("chat_id") or "")
            oid = str(p.get("order_id") or "")
            gname = str(p.get("group_name") or "")

            active_in_group = [
                r
                for r in self._find_active_rentals_for_buyer(target_cid, buyer)
                if r.get("group_id") == p.get("group_id")
            ]
            if not active_in_group:
                active_in_group = self._find_active_rentals_for_buyer(target_cid, buyer)
            if not active_in_group:
                raise ValueError("У покупателя больше нет активных аренд для продления")

            now = time.time()
            sel_low = sel.lower()
            is_new_acc = sel_low in ("__new__", "новый", "new", "другой", "еще", "ещё", "аккаунт", "второй")
            is_all = sel_low in ("all", "все", "всё", "обоим", "поровну", "обоих")

            issued_new_acc: dict[str, Any] | None = None
            issued_new_grp: dict[str, Any] | None = None
            if is_new_acc:
                gid = str(p.get("group_id") or "")
                pref_lid = str(p.get("preferred_lot_id") or "")
                free_list = self._eligible_free_accounts(gid, pref_lid)
                free_acc = free_list[0] if free_list else None
                if not free_acc:
                    raise ValueError("Свободные аккаунты в группе закончились")
                exp_ts = now + add_min * 60
                new_rental = {
                    "id": _uid("rnt"),
                    "order_id": oid,
                    "chat_id": target_cid,
                    "buyer": buyer,
                    "group_id": gid,
                    "group_name": gname,
                    "account_id": free_acc["id"],
                    "account_label": free_acc.get("label") or free_acc["login"],
                    "login": free_acc["login"],
                    "amount": 1,
                    "planned_minutes": add_min,
                    "started_at": now,
                    "expires_at": exp_ts,
                    "codes_issued": 0,
                    "max_codes": 0,
                    "extended_count": 0,
                    "review_bonus_override": rev_ovr,
                    "review_bonus_granted": False,
                    "review_bonus_minutes": 0,
                    "review_bonus_stars": 0,
                    "followup_sent": False,
                    "status": "active",
                    "warned_expiring": False,
                    "delivered_at": now,
                    "delivered_sent": bool(notify_chat and target_cid),
                }
                self._reset_warn_stages(new_rental, now)
                free_acc["status"] = "rented"
                free_acc["current_rent_id"] = new_rental["id"]
                free_acc["last_buyer"] = buyer
                free_acc["last_rent_at"] = now
                free_acc["total_rents"] = int(free_acc.get("total_rents") or 0) + 1
                free_acc["updated_at"] = now
                free_acc.pop("last_guard_code_at", None)
                self._guard_cooldowns.pop(free_acc["id"], None)
                self.rentals.append(new_rental)
                grp_obj = next((g for g in self.groups if g.get("id") == gid), None)
                issued_new_acc = free_acc
                issued_new_grp = grp_obj
                notes = str((grp_obj or {}).get("notes") or "").strip()
                notes_block = f"\n\n📝 Примечание: {notes}" if notes else ""
                bonus_block, _ = self._review_bonus_blocks(gid, review_override=rev_ovr)
                exp_str = datetime.fromtimestamp(exp_ts).strftime("%d.%m %H:%M")
                rem_str = format_duration_ru(add_min * 60)
                reply_msg = self._render_tpl(
                    "delivered",
                    buyer=buyer,
                    chat_id=target_cid,
                    order_id=oid,
                    group_name=gname,
                    login=free_acc["login"],
                    password=free_acc["password"],
                    expires_at=exp_str,
                    remaining=rem_str,
                    review_bonus_block=bonus_block,
                    group_notes_block=notes_block,
                )
            elif is_all:
                cnt = len(active_in_group)
                base_m, rem_m = divmod(add_min, cnt)
                lines: list[str] = []
                for idx_r, r_item in enumerate(active_in_group):
                    share_m = base_m + (1 if idx_r < rem_m else 0)
                    if share_m <= 0:
                        continue
                    r_item["expires_at"] = float(r_item.get("expires_at") or now) + share_m * 60
                    r_item["extended_count"] = int(r_item.get("extended_count") or 0) + 1
                    self._reset_warn_stages(r_item, now)
                    if rev_ovr is not None:
                        r_item["review_bonus_override"] = rev_ovr
                    exp_r = datetime.fromtimestamp(float(r_item["expires_at"])).strftime("%d.%m %H:%M")
                    lines.append(f"• {r_item.get('login')}: +{format_duration_ru(share_m * 60)} (до {exp_r})")
                reply_msg = (
                    f"⏳ Заказ #{oid} (+{format_duration_ru(add_min * 60)}) распределён поровну:\n"
                    + "\n".join(lines)
                )
            else:
                chosen: dict[str, Any] | None = None
                if sel.isdigit():
                    i_ch = int(sel) - 1
                    if 0 <= i_ch < len(active_in_group):
                        chosen = active_in_group[i_ch]
                if chosen is None:
                    chosen = next(
                        (
                            r
                            for r in active_in_group
                            if r.get("id") == sel
                            or sel_low in str(r.get("login") or "").lower()
                            or sel_low in str(r.get("account_label") or "").lower()
                        ),
                        None,
                    )
                if chosen is None:
                    raise ValueError("Аккаунт для продления не найден")
                chosen["expires_at"] = float(chosen.get("expires_at") or now) + add_min * 60
                chosen["extended_count"] = int(chosen.get("extended_count") or 0) + 1
                self._reset_warn_stages(chosen, now)
                if rev_ovr is not None:
                    chosen["review_bonus_override"] = rev_ovr
                exp_str = datetime.fromtimestamp(float(chosen["expires_at"])).strftime("%d.%m %H:%M")
                rem_str = format_duration_ru(max(0.0, float(chosen["expires_at"]) - now))
                reply_msg = self._render_tpl(
                    "extended",
                    buyer=buyer,
                    chat_id=target_cid,
                    order_id=oid,
                    group_name=gname,
                    login=chosen.get("login"),
                    added_time=format_duration_ru(add_min * 60),
                    expires_at=exp_str,
                    remaining=rem_str,
                )

            pending_list.pop(idx_p)
            self.config["pending_extensions"] = pending_list
            self._persist_all()

        if issued_new_acc is not None:
            affected_lots = self._collect_lot_int_ids(issued_new_grp, issued_new_acc)
            if affected_lots:
                self._schedule_lots_sync(affected_lots, force=False)
        if notify_chat and target_cid and reply_msg:
            await self._send_fp_chat(target_cid, reply_msg)
        self._add_log(f"Продление #{oid} применено ({sel}) для {buyer}")
        return {"ok": True, "reply": reply_msg}

    def _find_pending_extension_for_buyer(self, chat_id: int | str, buyer: str = "") -> dict[str, Any] | None:
        cid_str = str(chat_id or "").strip()
        b_low = str(buyer or "").strip().lower()
        for p in self.config.get("pending_extensions") or []:
            if (cid_str and str(p.get("chat_id") or "") == cid_str) or (b_low and str(p.get("buyer") or "").lower() == b_low):
                return p
        return None

    async def send_guard_for_rental(self, rental_id: str) -> dict[str, Any]:
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            if not acc or not acc.get("shared_secret"):
                raise ValueError("У аккаунта не настроен shared_secret (maFile)")
            code, ttl = generate_steam_guard_code(str(acc["shared_secret"]))
            r["codes_issued"] = int(r.get("codes_issued") or 0) + 1
            self._persist_all()
        rem_str = format_duration_ru(max(0.0, float(r.get("expires_at") or 0) - time.time()))
        msg = self._render_tpl(
            "guard_code",
            buyer=r.get("buyer"),
            chat_id=r.get("chat_id"),
            order_id=r.get("order_id"),
            group_name=r.get("group_name"),
            login=acc["login"],
            guard_code=code,
            code_ttl=ttl,
            remaining=rem_str,
        )
        sent = await self._send_fp_chat(r.get("chat_id") or "", msg)
        self._add_log(f"Отправлен код Steam Guard {code} для {acc['login']} в чат #{r.get('chat_id')}")
        return {"ok": sent, "code": code, "ttl": ttl}

    async def resend_credentials(self, rental_id: str) -> dict[str, Any]:
        """Повторно отправляет логин, пароль и инструкцию покупателю в чат FunPay."""
        r_snap = next((x for x in self.rentals if x.get("id") == rental_id), None)
        if not r_snap:
            raise ValueError("Аренда не найдена")
        resolved_cid = ""
        if not r_snap.get("chat_id") and r_snap.get("buyer"):
            resolved_cid = await self._resolve_buyer_chat_id(str(r_snap.get("buyer") or ""))

        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            if not r.get("chat_id") and resolved_cid:
                r["chat_id"] = resolved_cid
                self._persist_all()
            acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            if not acc:
                raise ValueError("К аренде не привязан аккаунт Steam")
            cid = str(r.get("chat_id") or "").strip()
            if not cid:
                raise ValueError("Не указан chat_id покупателя")
            grp = next((g for g in self.groups if g.get("id") == r.get("group_id")), None)
            exp_ts = float(r.get("expires_at") or time.time())
            rem_sec = float(r.get("paused_remaining_sec") or 0) if r.get("paused") else max(0.0, exp_ts - time.time())
            exp_str = datetime.fromtimestamp(exp_ts).strftime("%d.%m %H:%M") if exp_ts else "—"
            notes = str((grp or {}).get("notes") or "").strip()
            notes_block = f"\n\n📝 Примечание: {notes}" if notes else ""
            bonus_block, _ = self._review_bonus_blocks(str(r.get("group_id") or ""), review_override=r.get("review_bonus_override"))
            msg = self._render_tpl(
                "delivered",
                buyer=r.get("buyer"),
                chat_id=cid,
                order_id=r.get("order_id"),
                group_name=r.get("group_name"),
                login=acc["login"],
                password=acc["password"],
                expires_at=exp_str,
                remaining=format_duration_ru(rem_sec),
                review_bonus_block=bonus_block,
                group_notes_block=notes_block,
            )
            acc_login = str(acc["login"])
        sent, err_msg = await self._send_fp_chat_detailed(cid, msg)
        if sent:
            async with self._lock:
                r_cur = next((x for x in self.rentals if x.get("id") == rental_id), None)
                if r_cur:
                    r_cur["delivered_sent"] = True
                    self._persist_all()
            self._add_log(f"Повторно отправлены данные {acc_login} в чат #{cid}")
        else:
            self._add_log(
                f"Не удалось отправить данные {acc_login} в чат #{cid}: {err_msg or 'ошибка FunPay'}",
                "WARN",
            )
        return {"ok": sent, "chat_id": cid, "error": err_msg}

    async def edit_rental_manual(
        self,
        rental_id: str,
        *,
        remaining_minutes: int | None = None,
        add_minutes: int | None = None,
        max_codes: int | None = None,
        buyer: str | None = None,
        chat_id: str | None = None,
        account_id: str | None = None,
        notify_chat: bool = True,
    ) -> dict[str, Any]:
        """Полное ручное редактирование аренды: время, лимит кодов, чат, замена аккаунта."""
        switched_acc: dict[str, Any] | None = None
        old_acc_to_rotate = ""
        rental_order_id = ""
        edit_affected_lots: set[int] = set()
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            now = time.time()

            if buyer is not None and str(buyer).strip():
                r["buyer"] = str(buyer).strip()
            if chat_id is not None:
                r["chat_id"] = str(chat_id).strip()
            if max_codes is not None:
                r["max_codes"] = max(0, int(max_codes))

            if remaining_minutes is not None:
                mins = max(1, int(remaining_minutes))
                r["expires_at"] = now + mins * 60
                r["started_at"] = now
                if r.get("paused"):
                    r["paused_remaining_sec"] = float(mins * 60)
                if r.get("status") in ("expired", "finished", "waiting", "cancelled"):
                    r["status"] = "active"
                cur_acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                if cur_acc and cur_acc.get("status") != "rented":
                    cur_acc["status"] = "rented"
                    cur_acc["current_rent_id"] = r["id"]
                    cur_acc["updated_at"] = now
                self._reset_warn_stages(r, now)
            elif add_minutes is not None and int(add_minutes) != 0:
                delta_min = int(add_minutes)
                delta = delta_min * 60
                if r.get("paused"):
                    cur_rem = max(60.0, float(r.get("paused_remaining_sec") or 60) + delta)
                    r["paused_remaining_sec"] = cur_rem
                    r["expires_at"] = now + cur_rem
                else:
                    base = max(now, float(r.get("expires_at") or now))
                    r["expires_at"] = max(now + 60, base + delta)
                if delta_min > 0 and r.get("status") in ("expired", "finished", "waiting", "cancelled"):
                    r["status"] = "active"
                    cur_acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                    if cur_acc and cur_acc.get("status") != "rented":
                        cur_acc["status"] = "rented"
                        cur_acc["current_rent_id"] = r["id"]
                        cur_acc["updated_at"] = now
                self._reset_warn_stages(r, now)

            if account_id is not None and str(account_id).strip() and str(account_id).strip() != r.get("account_id"):
                new_acc = next((a for a in self.accounts if a.get("id") == str(account_id).strip()), None)
                if not new_acc:
                    raise ValueError("Выбранный Steam-аккаунт не найден")
                if new_acc.get("status") == "rented":
                    raise ValueError("Выбранный аккаунт уже занят в другой аренде")
                old_acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                if old_acc:
                    cur_rid = str(old_acc.get("current_rent_id") or "")
                    if old_acc.get("status") != "rented" or cur_rid in ("", r["id"]):
                        if self._prepare_account_end_of_rental(old_acc, now):
                            old_acc_to_rotate = str(old_acc["id"])
                        else:
                            old_grp = next((g for g in self.groups if g.get("id") == old_acc.get("group_id")), None)
                            edit_affected_lots.update(self._collect_lot_int_ids(old_grp, old_acc))
                new_acc["status"] = "rented"
                new_acc["current_rent_id"] = r["id"]
                new_acc["last_buyer"] = r.get("buyer") or ""
                new_acc["last_rent_at"] = now
                new_acc["total_rents"] = int(new_acc.get("total_rents") or 0) + 1
                new_acc["updated_at"] = now
                r["account_id"] = new_acc["id"]
                r["account_label"] = new_acc.get("label") or new_acc["login"]
                r["login"] = new_acc["login"]
                if r.get("status") == "waiting":
                    r["status"] = "active"
                    r["started_at"] = now
                    if not r.get("expires_at"):
                        pm = max(1, int(r.get("planned_minutes") or 60))
                        r["expires_at"] = now + pm * 60
                switched_acc = new_acc

            rental_order_id = str(r.get("order_id") or "")
            self._persist_all()

        if old_acc_to_rotate:
            self._schedule_end_of_rental_password_rotation(
                old_acc_to_rotate,
                f"Замена аккаунта в аренде #{rental_order_id}",
            )
        if switched_acc is not None:
            edit_affected_lots.update(self._collect_lot_int_ids(
                next((g for g in self.groups if g.get("id") == switched_acc.get("group_id")), None),
                switched_acc,
            ))
        if remaining_minutes is not None or (add_minutes is not None and int(add_minutes) > 0):
            cur_acc_obj = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            if cur_acc_obj:
                cur_grp_obj = next((g for g in self.groups if g.get("id") == cur_acc_obj.get("group_id")), None)
                edit_affected_lots.update(self._collect_lot_int_ids(cur_grp_obj, cur_acc_obj))
        if edit_affected_lots:
            self._schedule_lots_sync(edit_affected_lots, force=False)

        if notify_chat and r.get("chat_id") and switched_acc is not None:
            await self.resend_credentials(rental_id)
        elif notify_chat and r.get("chat_id") and (remaining_minutes is not None or (add_minutes is not None and int(add_minutes) != 0)):
            exp_ts = float(r.get("expires_at") or time.time())
            exp_str = datetime.fromtimestamp(exp_ts).strftime("%d.%m %H:%M")
            if remaining_minutes is not None:
                rem_str = format_duration_ru(max(1, int(remaining_minutes)) * 60)
                chat_note = (
                    f"⏱ Продавец обновил срок аренды {r.get('login')} (заказ #{r.get('order_id')}): "
                    f"установлено {rem_str} — до {exp_str}."
                )
            else:
                delta_min = int(add_minutes or 0)
                delta_str = format_duration_ru(abs(delta_min) * 60)
                rem_sec = float(r["paused_remaining_sec"]) if r.get("paused") else max(0.0, exp_ts - time.time() + 10)
                rem_str = format_duration_ru(rem_sec)
                if delta_min > 0:
                    chat_note = (
                        f"⏳ Продавец добавил +{delta_str} к аренде {r.get('login')} (заказ #{r.get('order_id')}): "
                        f"до {exp_str} (осталось {rem_str})."
                    )
                else:
                    chat_note = (
                        f"⏱ Продавец уменьшил срок аренды {r.get('login')} (заказ #{r.get('order_id')}) на -{delta_str}: "
                        f"до {exp_str} (осталось {rem_str})."
                    )
            await self._send_fp_chat(r["chat_id"], chat_note)
        self._add_log(f"Вручную обновлена аренда {r.get('login')} (#{r.get('order_id')})")
        return r

    async def toggle_pause_rental(self, rental_id: str, paused: bool | None = None) -> dict[str, Any]:
        """Ставит аренду на паузу (замораживает таймер) или возобновляет её."""
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            now = time.time()
            next_p = (not bool(r.get("paused"))) if paused is None else bool(paused)
            if next_p and not r.get("paused"):
                r["paused"] = True
                r["paused_remaining_sec"] = max(60.0, float(r.get("expires_at") or now) - now)
            elif not next_p and r.get("paused"):
                rem = max(60.0, float(r.get("paused_remaining_sec") or 60))
                r["paused"] = False
                r["expires_at"] = now + rem
                r["paused_remaining_sec"] = 0.0
            self._persist_all()
        self._add_log(f"Аренда {r.get('login')} {'поставлена на паузу' if r.get('paused') else 'возобновлена'}")
        return r

    async def reset_rental(
        self,
        rental_id: str,
        minutes: int | None = None,
        notify_chat: bool = True,
        new_account: bool = False,
        account_id: str = "",
    ) -> dict[str, Any]:
        """Начинает выдачу/отсчёт аренды заново, сбрасывает счётчики и (опционально) перевыдаёт аккаунт и данные в чат."""
        r_snap = next((x for x in self.rentals if x.get("id") == rental_id), None)
        if not r_snap:
            raise ValueError("Аренда не найдена")
        resolved_cid = ""
        if notify_chat and not r_snap.get("chat_id") and r_snap.get("buyer"):
            resolved_cid = await self._resolve_buyer_chat_id(str(r_snap.get("buyer") or ""))

        old_acc_to_rotate = ""
        affected_lots: set[int] = set()
        switched_account = False
        chosen_acc_login = ""
        chosen_acc_id = ""
        dur_min = 60
        order_id_val = ""
        chat_id_out = ""

        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Аренда не найдена")
            if not r.get("chat_id") and resolved_cid:
                r["chat_id"] = resolved_cid

            grp = next((g for g in self.groups if g.get("id") == r.get("group_id")), None)
            if minutes is not None and int(minutes) > 0:
                dur_min = int(minutes)
            elif r.get("planned_minutes"):
                dur_min = max(1, int(r["planned_minutes"]))
            elif (
                not r.get("extended_count")
                and not r.get("review_bonus_granted")
                and float(r.get("expires_at") or 0) > float(r.get("started_at") or 0)
            ):
                dur_min = max(1, round((float(r["expires_at"]) - float(r["started_at"])) / 60))
            else:
                dur_min = max(1, int((grp or {}).get("rent_minutes") or 60))

            old_acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
            target_aid = str(account_id or "").strip()
            chosen_acc: dict[str, Any] | None = None

            def _is_usable_existing(a: dict[str, Any] | None) -> bool:
                if a is None:
                    return False
                if a.get("status") == "disabled" or a.get("password_changing"):
                    return False
                if a.get("status") == "rented" and a.get("current_rent_id") not in ("", r["id"]):
                    return False
                return True

            if target_aid and target_aid != str(r.get("account_id") or ""):
                cand = next((a for a in self.accounts if a.get("id") == target_aid), None)
                if not cand:
                    raise ValueError("Выбранный Steam-аккаунт не найден")
                if cand.get("status") == "disabled":
                    raise ValueError(f"Аккаунт {cand.get('login')} отключён")
                if cand.get("password_changing"):
                    raise ValueError(f"У аккаунта {cand.get('login')} сейчас меняется пароль Steam")
                if cand.get("status") == "rented" and cand.get("current_rent_id") not in ("", r["id"]):
                    raise ValueError(f"Аккаунт {cand.get('login')} уже занят в другой аренде")
                chosen_acc = cand
                switched_account = True
            elif new_account:
                free_list = self._eligible_free_accounts(str(r.get("group_id") or ""))
                diff_free = [a for a in free_list if a.get("id") != r.get("account_id")]
                if not diff_free:
                    raise ValueError("Нет другого свободного аккаунта в этой подгруппе")
                chosen_acc = diff_free[0]
                switched_account = True
            elif _is_usable_existing(old_acc):
                chosen_acc = old_acc
            else:
                free_list = self._eligible_free_accounts(str(r.get("group_id") or ""))
                if free_list:
                    chosen_acc = free_list[0]
                    switched_account = True
                elif old_acc is None:
                    raise ValueError("К аренде не привязан аккаунт Steam, а свободных аккаунтов в группе нет")
                elif old_acc.get("password_changing"):
                    raise ValueError(f"У аккаунта {old_acc.get('login')} сейчас выполняется смена пароля Steam")
                elif old_acc.get("status") == "rented":
                    raise ValueError(f"Аккаунт {old_acc.get('login')} уже занят другой арендой, свободных замен нет")
                else:
                    raise ValueError(f"Аккаунт {old_acc.get('login')} отключён, свободных замен нет")

            assert chosen_acc is not None
            now = time.time()
            if switched_account and old_acc is not None and old_acc.get("id") != chosen_acc.get("id"):
                if old_acc.get("status") == "rented" and old_acc.get("current_rent_id") in ("", r["id"]):
                    if self._prepare_account_end_of_rental(old_acc, now):
                        old_acc_to_rotate = str(old_acc["id"])
                    else:
                        old_grp = next((g for g in self.groups if g.get("id") == old_acc.get("group_id")), None)
                        affected_lots.update(self._collect_lot_int_ids(old_grp, old_acc))

            was_unrented_here = (
                chosen_acc.get("status") != "rented" or chosen_acc.get("current_rent_id") != r["id"]
            )
            chosen_acc["status"] = "rented"
            chosen_acc["current_rent_id"] = r["id"]
            chosen_acc["last_buyer"] = r.get("buyer") or ""
            chosen_acc["last_rent_at"] = now
            if switched_account or (was_unrented_here and r.get("status") in ("expired", "finished", "cancelled", "waiting")):
                chosen_acc["total_rents"] = int(chosen_acc.get("total_rents") or 0) + 1
            chosen_acc["updated_at"] = now
            chosen_acc.pop("last_guard_code_at", None)
            self._guard_cooldowns.pop(chosen_acc["id"], None)

            r["account_id"] = chosen_acc["id"]
            r["account_label"] = chosen_acc.get("label") or chosen_acc["login"]
            r["login"] = chosen_acc["login"]
            r["planned_minutes"] = dur_min
            r["started_at"] = now
            r["expires_at"] = now + dur_min * 60
            r["delivered_at"] = now
            r["last_reset_at"] = now
            r["delivered_sent"] = False
            r["codes_issued"] = 0
            r["extended_count"] = 0
            self._reset_warn_stages(r, now)
            r["followup_sent"] = False
            r["review_bonus_granted"] = False
            r["review_bonus_minutes"] = 0
            r["review_bonus_stars"] = 0
            r["paused"] = False
            r["paused_remaining_sec"] = 0.0
            r["status"] = "active"

            chosen_grp = next((g for g in self.groups if g.get("id") == chosen_acc.get("group_id")), None) or grp
            affected_lots.update(self._collect_lot_int_ids(chosen_grp, chosen_acc))
            chosen_acc_login = str(chosen_acc["login"])
            chosen_acc_id = str(chosen_acc["id"])
            order_id_val = str(r.get("order_id") or "")
            chat_id_out = str(r.get("chat_id") or "")
            self._persist_all()

        if old_acc_to_rotate:
            self._schedule_end_of_rental_password_rotation(
                old_acc_to_rotate,
                f"Перезапуск выдачи #{order_id_val}",
            )
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)

        chat_sent = False
        chat_error = ""
        if notify_chat:
            if not chat_id_out:
                chat_error = "Не найден chat_id покупателя — укажите chat_id или дождитесь сообщения от покупателя"
            else:
                try:
                    send_res = await self.resend_credentials(rental_id)
                    chat_sent = bool(send_res.get("ok"))
                    chat_error = str(send_res.get("error") or "")
                    chat_id_out = str(send_res.get("chat_id") or chat_id_out)
                except ValueError as exc:
                    chat_error = str(exc)

        if notify_chat and not chat_sent:
            self._add_log(
                f"Аренда {chosen_acc_login} (#{order_id_val}) перезапущена на {dur_min} мин., но данные в чат не отправлены ({chat_error or 'ошибка'})",
                "WARN",
            )
        else:
            self._add_log(
                f"Аренда {chosen_acc_login} (#{order_id_val}) начата заново на {dur_min} мин."
                + (f" → чат #{chat_id_out}" if chat_sent else "")
            )
        return {
            "ok": True,
            "rental": r,
            "account_id": chosen_acc_id,
            "account_login": chosen_acc_login,
            "switched_account": switched_account,
            "duration_minutes": dur_min,
            "chat_sent": chat_sent,
            "chat_id": chat_id_out,
            "chat_error": chat_error,
        }

    async def fulfill_waiting_rental(
        self, rental_id: str, account_id: str = "", minutes: int | None = None, notify_chat: bool = True
    ) -> dict[str, Any]:
        """Вручную выдаёт аккаунт по ожидающему заказу (status='waiting')."""
        r_snap = next((x for x in self.rentals if x.get("id") == rental_id), None)
        if not r_snap:
            raise ValueError("Заказ/аренда не найдена")
        resolved_cid = ""
        if notify_chat and not r_snap.get("chat_id") and r_snap.get("buyer"):
            resolved_cid = await self._resolve_buyer_chat_id(str(r_snap.get("buyer") or ""))
        grp = None
        async with self._lock:
            r = next((x for x in self.rentals if x.get("id") == rental_id), None)
            if not r:
                raise ValueError("Заказ/аренда не найдена")
            if not r.get("chat_id") and resolved_cid:
                r["chat_id"] = resolved_cid
            if account_id:
                acc = next((a for a in self.accounts if a.get("id") == account_id and a.get("status") == "free"), None)
                if not acc:
                    raise ValueError("Выбранный аккаунт не свободен")
            else:
                acc = next((a for a in self.accounts if a.get("group_id") == r.get("group_id") and a.get("status") == "free"), None)
                if not acc:
                    raise ValueError("Нет свободного аккаунта в этой подгруппе")
            now = time.time()
            dur_min = max(1, int(minutes or r.get("planned_minutes") or 60))
            r["account_id"] = acc["id"]
            r["account_label"] = acc.get("label") or acc["login"]
            r["login"] = acc["login"]
            r["planned_minutes"] = dur_min
            r["started_at"] = now
            r["expires_at"] = now + dur_min * 60
            r["status"] = "active"
            r["delivered_at"] = now
            acc["status"] = "rented"
            acc["current_rent_id"] = r["id"]
            acc["last_buyer"] = r.get("buyer") or ""
            acc["last_rent_at"] = now
            acc["total_rents"] = int(acc.get("total_rents") or 0) + 1
            acc["updated_at"] = now
            acc.pop("last_guard_code_at", None)
            self._guard_cooldowns.pop(acc["id"], None)
            grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
            self._persist_all()
        if notify_chat and r.get("chat_id"):
            await self.resend_credentials(rental_id)
        affected_lots = self._collect_lot_int_ids(grp, acc)
        if affected_lots:
            self._schedule_lots_sync(affected_lots, force=False)
        self._add_log(f"Ожидающий заказ #{r.get('order_id')} выдан вручную ({acc['login']})")
        return r

    async def send_custom_chat_message(self, rental_id: str, text: str) -> dict[str, Any]:
        """Отправляет произвольное сообщение продавца прямо в чат этой аренды."""
        clean = str(text or "").strip()
        if not clean:
            raise ValueError("Текст сообщения пустой")
        r = next((x for x in self.rentals if x.get("id") == rental_id), None)
        if not r:
            raise ValueError("Аренда не найдена")
        cid = r.get("chat_id") or ""
        if not cid:
            raise ValueError("У аренды не указан chat_id покупателя")
        ok = await self._send_fp_chat(cid, clean)
        if ok:
            self._add_log(f"Ручное сообщение в чат #{cid} ({r.get('buyer')}): {clean[:60]}")
        return {"ok": ok}

    def clear_rentals(self, mode: str = "finished", rental_ids: list[str] | None = None) -> dict[str, Any]:
        """Удаляет выбранные или завершённые/истёкшие записи аренд (не трогая активные, если mode != 'selected')."""
        before = len(self.rentals)
        if mode == "selected" and rental_ids:
            rm_set = set(rental_ids)
            self.rentals = [r for r in self.rentals if not (r.get("id") in rm_set and r.get("status") != "active")]
        elif mode == "all_non_active":
            self.rentals = [r for r in self.rentals if r.get("status") in ("active", "waiting")]
        else:
            self.rentals = [r for r in self.rentals if r.get("status") in ("active", "waiting")]
        self._persist_all()
        removed = before - len(self.rentals)
        self._add_log(f"Очищено записей истории аренд: {removed}")
        return {"removed": removed}

    # --------------------------------------------------------------- Chat Commands
    _KNOWN_CMD_HEADS: set[str] = {
        "код", "code", "guard", "g", "steam", "стим", "гвард",
        "время", "time", "статус", "status", "осталось",
        "аккаунт", "аккаунты", "account", "accounts", "наличие", "игры",
        "данные", "логин", "пароль", "мои",
        "бонус", "bonus", "отзыв",
        "продлить", "extend", "новый", "new",
        "правила", "инструкция", "rules",
        "позвать", "админ", "менеджер",
        "аренда", "rent", "помощь", "help", "команды",
    }

    @classmethod
    def _parse_buyer_command(cls, text: str, prefix: str) -> tuple[str, str]:
        """Распознаёт команды вида !код, ! код, / код, а также ! код внутри фразы."""
        raw = (text or "").strip()
        if not raw:
            return "", ""
        prefs = sorted({p for p in ("!", "/", (prefix or "!").strip()) if p}, key=len, reverse=True)
        pref_alt = "|".join(re.escape(p) + "+" for p in prefs)
        # 1) Команда в начале сообщения: '!код', '! код', '!  код 1', '/ время'
        m_start = re.match(rf"^(?:{pref_alt})\s*([^\s.,!?:;]+)(?:\s+(.*))?$", raw, re.DOTALL)
        if m_start:
            head = m_start.group(1).strip(".,!?:;").lower()
            args = (m_start.group(2) or "").strip()
            return head, args
        # 2) Команда внутри короткого сообщения: 'привет, ! код 1'
        for m_any in re.finditer(rf"(?:^|[\s,.;:(\[])(?:{pref_alt})\s*([a-zа-яё0-9_-]+)(?:\s+([^\n!?]+))?", raw, re.IGNORECASE):
            cand = m_any.group(1).strip(".,!?:;").lower()
            if cand in cls._KNOWN_CMD_HEADS:
                return cand, (m_any.group(2) or "").strip()
        return "", ""

    def _resolve_buyer_command(
        self,
        text: str,
        chat_id: int | str,
        buyer: str,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any] | None:
        # Проверяем, не ждём ли от этого покупателя выбор аккаунта для продления
        pending_ext = self._find_pending_extension_for_buyer(chat_id, buyer)
        if pending_ext is not None:
            raw_clean = (text or "").strip()
            head_ext, args_ext = self._parse_buyer_command(raw_clean, self._prefix())
            cand = ""
            if head_ext in ("продлить", "extend"):
                cand = args_ext.strip() or ("1" if pending_ext.get("allow_new") else "")
            elif head_ext in ("новый", "new"):
                cand = "новый"
            elif not head_ext:
                cand = raw_clean
            if cand:
                active_ext = [
                    r
                    for r in self._find_active_rentals_for_buyer(chat_id, buyer)
                    if r.get("group_id") == pending_ext.get("group_id")
                ]
                cand_low = cand.lower()
                is_new_choice = pending_ext.get("allow_new") and (
                    cand_low in ("новый", "new", "другой", "еще", "ещё", "аккаунт", "второй")
                    or (len(active_ext) == 1 and cand_low == "2")
                )
                is_ext_first = len(active_ext) == 1 and cand_low in ("продлить", "extend", "текущий")
                is_valid_sel = (
                    is_new_choice
                    or is_ext_first
                    or cand_low in ("all", "все", "всё", "обоим", "поровну", "обоих")
                    or (cand.isdigit() and 1 <= int(cand) <= len(active_ext))
                    or any(
                        cand_low in str(r.get("login") or "").lower() or cand_low in str(r.get("account_label") or "").lower()
                        for r in active_ext
                    )
                )
                if is_valid_sel:
                    sel_final = "__new__" if is_new_choice else ("1" if is_ext_first else cand)
                    return {
                        "kind": "apply_extension",
                        "pending_id": pending_ext["id"],
                        "selector": sel_final,
                        "reply": f"⏳ Выбор по #{pending_ext.get('order_id')} будет применён ({cand})." if dry_run else "",
                    }

        head, args = self._parse_buyer_command(text, self._prefix())
        if not head:
            return None

        is_guard_cmd = head in ("код", "code", "guard", "g", "steam", "стим", "гвард")
        is_time_cmd = head in ("время", "time", "статус", "status", "осталось")
        is_catalog_cmd = head in ("аккаунт", "аккаунты", "account", "accounts", "наличие", "игры")
        is_acc_cmd = head in ("данные", "логин", "пароль", "мои")
        is_bonus_cmd = head in ("бонус", "bonus", "отзыв")
        is_extend_cmd = head in ("продлить", "extend")
        is_rules_cmd = head in ("правила", "инструкция", "rules")
        is_call_cmd = head in ("позвать", "админ", "менеджер")
        is_help_cmd = head in ("аренда", "rent", "помощь", "help", "команды")
        if not (is_guard_cmd or is_time_cmd or is_catalog_cmd or is_acc_cmd or is_bonus_cmd or is_extend_cmd or is_rules_cmd or is_call_cmd or is_help_cmd):
            return None

        if is_catalog_cmd:
            return {
                "kind": "catalog_info",
                "reply": self._render_tpl(
                    "catalog_info",
                    buyer=buyer,
                    chat_id=chat_id,
                    games_availability=self._format_games_availability(),
                ),
            }

        active = self._find_active_rentals_for_buyer(chat_id, buyer)
        if not active:
            if is_help_cmd and head not in ("аренда", "rent"):
                return None
            had_recent = any(
                (str(r.get("chat_id") or "") == str(chat_id or "") or (buyer and str(r.get("buyer") or "").lower() == buyer.lower()))
                and r.get("status") == "expired"
                for r in self.rentals[-100:]
            )
            if had_recent and (is_guard_cmd or is_time_cmd or is_acc_cmd):
                return {
                    "kind": "expired_notice",
                    "reply": "⌛ Срок вашей аренды уже истёк — доступ к Steam Guard и данным закрыт. Оформите новый заказ для продолжения.",
                }
            return None

        if is_extend_cmd:
            return {
                "kind": "extend_hint",
                "reply": (
                    "Чтобы продлить аренду — просто оплатите нужное количество времени в том же лоте. "
                    "Если у вас несколько аккаунтов, бот сам спросит, на какой начислить время или поделить поровну!"
                ),
            }

        if is_bonus_cmd:
            gid = str(active[-1].get("group_id") or "")
            mins = self._get_review_bonus_minutes_for_group(gid)
            if mins <= 0:
                return {"kind": "bonus_info", "reply": "Сейчас бонус времени за отзыв отключён для этого тарифа."}
            min_stars = max(1, min(5, int(self.config.get("review_bonus_min_stars") or 5)))
            stars_txt = "5★" if min_stars == 5 else f"{min_stars}–5★"
            dur = format_duration_ru(mins * 60)
            return {
                "kind": "bonus_info",
                "reply": (
                    f"🎁 Подтвердите заказ и оставьте отзыв от {stars_txt} — "
                    f"система автоматически добавит +{dur} к вашей активной аренде!"
                ),
            }

        if is_rules_cmd:
            lines = ["📌 Памятка по аренде:"]
            for idx, r in enumerate(active, 1):
                g = next((x for x in self.groups if x.get("id") == r.get("group_id")), None)
                note = str((g or {}).get("notes") or "").strip() or "Не меняйте пароль, почту и не используйте запрещённый софт."
                lines.append(f"{idx}) {r.get('login')} ({r.get('group_name')}): {note}")
            p = self._prefix()
            lines.append(f"\nКоманды: {p}код <логин> • {p}время • {p}аккаунты • {p}бонус • {p}позвать")
            return {"kind": "rules_info", "reply": "\n".join(lines)}

        if is_call_cmd:
            if not dry_run:
                last_call = self._call_cooldowns.get(str(chat_id), 0.0)
                if (time.time() - last_call) < 60:
                    return {"kind": "call_cooldown", "reply": "📣 Продавец уже получил уведомление — пожалуйста, ожидайте ответа."}
                self._call_cooldowns[str(chat_id)] = time.time()
            return {
                "kind": "call_seller",
                "notify_tg": f"📣 RentSteam: покупатель {buyer} (чат #{chat_id}, {active[-1].get('login')}) позвал продавца!",
                "reply": "📣 Передали сообщение продавцу в Telegram — скоро подключится в чат.",
            }

        if is_time_cmd or (is_help_cmd and active):
            return {
                "kind": "status_info",
                "reply": self._render_tpl(
                    "status_info",
                    buyer=buyer,
                    chat_id=chat_id,
                    active_count=len(active),
                    accounts_numbered=self._format_rentals_lines(active, with_passwords=False),
                ),
            }

        if is_acc_cmd:
            return {
                "kind": "account_info",
                "reply": self._render_tpl(
                    "account_info",
                    buyer=buyer,
                    chat_id=chat_id,
                    active_count=len(active),
                    accounts_credentials=self._format_rentals_lines(active, with_passwords=True),
                ),
            }

        # Команда !код [логин | номер]
        clean_arg = ""
        if args:
            first_tok = args.strip().split()[0]
            clean_arg = re.sub(r"^[(\[\"'#@]+|[)\]\"'.,!?;:]+$", "", first_tok).strip().lower()

        chosen: dict[str, Any] | None = None
        if len(active) == 1 and not clean_arg:
            chosen = active[0]
        elif clean_arg:
            # 1) Точное совпадение по логину или метке аккаунта
            for r in active:
                if clean_arg == str(r.get("login") or "").strip().lower() or clean_arg == str(r.get("account_label") or "").strip().lower():
                    chosen = r
                    break
            # 2) Частичное совпадение (если не просто число)
            if chosen is None and not clean_arg.isdigit():
                for r in active:
                    if clean_arg in str(r.get("login") or "").lower() or clean_arg in str(r.get("account_label") or "").lower():
                        chosen = r
                        break
            # 3) Порядковый номер (если ввели 1, 2...)
            if chosen is None and clean_arg.isdigit():
                idx = int(clean_arg) - 1
                if 0 <= idx < len(active):
                    chosen = active[idx]

        if chosen is None:
            if len(active) == 1:
                only_login = str(active[0].get("login") or "login")
                return {
                    "kind": "guard_not_found",
                    "reply": f"❌ Аккаунт «{clean_arg}» не найден. Для вашего аккаунта напишите: {self._prefix()}код {only_login}",
                }
            prompt = self._render_tpl(
                "multi_guard_prompt",
                buyer=buyer,
                chat_id=chat_id,
                active_count=len(active),
                accounts_numbered=self._format_rentals_lines(active, with_passwords=False),
                example_login=active[0].get("login") or "login",
            )
            if clean_arg:
                prompt = f"❌ Аккаунт «{clean_arg}» не найден.\n\n{prompt}"
            return {
                "kind": "multi_prompt",
                "reply": prompt,
            }

        acc = next((a for a in self.accounts if a.get("id") == chosen.get("account_id")), None)
        if not acc or not acc.get("shared_secret"):
            return {"kind": "no_secret", "reply": f"⚠️ Для аккаунта {chosen['login']} не настроен Steam Guard (обратитесь к продавцу)."}

        cd_sec = max(0.0, float(self.config.get("guard_cooldown_sec") or 0))
        cd_key = str(chosen.get("account_id") or chosen["id"])
        if not dry_run and cd_sec > 0:
            last = max(self._guard_cooldowns.get(cd_key, 0.0), float(acc.get("last_guard_code_at") or 0.0))
            if (time.time() - last) < cd_sec:
                wait_left = max(1, math.ceil(cd_sec - (time.time() - last)))
                wm, ws = divmod(wait_left, 60)
                wait_str = (f"{wm} мин. {ws} сек." if ws else f"{wm} мин.") if wm > 0 else f"{wait_left} сек."
                cm, cs = divmod(int(cd_sec), 60)
                cd_str = (f"{cm} мин. {cs} сек." if cs else f"{cm} мин.") if cm > 0 else f"{int(cd_sec)} сек."
                return {
                    "kind": "cooldown",
                    "reply": f"⏱ Код для аккаунта {chosen['login']} можно запрашивать раз в {cd_str}. Подождите {wait_str}.",
                }

        code, ttl = generate_steam_guard_code(str(acc["shared_secret"]))
        if not dry_run:
            now_cd = time.time()
            self._guard_cooldowns[cd_key] = now_cd
            acc["last_guard_code_at"] = now_cd
            chosen["codes_issued"] = int(chosen.get("codes_issued") or 0) + 1
            self._persist_all()

        rem_str = format_duration_ru(max(0.0, float(chosen.get("expires_at") or 0) - time.time()))
        return {
            "kind": "guard_code",
            "rental_id": chosen["id"],
            "code": code,
            "reply": self._render_tpl(
                "guard_code",
                buyer=buyer,
                chat_id=chat_id,
                order_id=chosen.get("order_id"),
                group_name=chosen.get("group_name"),
                login=acc["login"],
                guard_code=code,
                code_ttl=ttl,
                remaining=rem_str,
            ),
        }

    def simulate_command(self, text: str, chat_id: str = "", buyer: str = "Покупатель") -> dict[str, Any]:
        res = self._resolve_buyer_command(text, chat_id, buyer, dry_run=True)
        if not res:
            return {"matched": False, "kind": "none", "reply": ""}
        return {"matched": True, **res}

    # --------------------------------------------------------------- Watcher & Events
    async def _watcher_loop(self) -> None:
        while True:
            try:
                if not self.config.get("enabled"):
                    await asyncio.sleep(5)
                    continue
                now = time.time()
                warn_stages = self._warn_thresholds()

                to_warn: list[dict[str, Any]] = []
                to_expire: list[tuple[dict[str, Any], dict[str, Any] | None]] = []

                async with self._lock:
                    changed = False
                    for r in self.rentals:
                        if r.get("status") != "active" or r.get("paused"):
                            continue
                        exp = float(r.get("expires_at") or 0)
                        if now >= exp:
                            r["status"] = "expired"
                            acc = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                            grp = None
                            needs_pwd_rotate = False
                            if acc:
                                needs_pwd_rotate = self._prepare_account_end_of_rental(acc, now)
                                grp = next((g for g in self.groups if g.get("id") == acc.get("group_id")), None)
                            to_expire.append((dict(r), grp, acc, needs_pwd_rotate))
                            changed = True
                        elif warn_stages:
                            done_stages = r.get("warned_stages")
                            if not isinstance(done_stages, list):
                                done_stages = [max(warn_stages)] if r.get("warned_expiring") else []
                                r["warned_stages"] = done_stages
                            rem = exp - now
                            due = [m for m in warn_stages if m not in done_stages and rem <= m * 60]
                            if due:
                                for m in due:
                                    done_stages.append(m)
                                r["warned_expiring"] = True
                                to_warn.append(dict(r))
                                changed = True
                    if changed:
                        self._persist_all()

                for r in to_warn:
                    if r.get("chat_id"):
                        exp_str = datetime.fromtimestamp(float(r["expires_at"])).strftime("%d.%m %H:%M")
                        rem_str = format_duration_ru(float(r["expires_at"]) - time.time())
                        msg = self._render_tpl(
                            "expiring_soon",
                            buyer=r.get("buyer"),
                            chat_id=r.get("chat_id"),
                            order_id=r.get("order_id"),
                            group_name=r.get("group_name"),
                            login=r.get("login"),
                            expires_at=exp_str,
                            remaining=rem_str,
                        )
                        await self._send_fp_chat(r["chat_id"], msg)

                for r, grp, acc_obj, needs_pwd_rotate in to_expire:
                    if r.get("chat_id"):
                        msg = self._render_tpl(
                            "expired",
                            buyer=r.get("buyer"),
                            chat_id=r.get("chat_id"),
                            order_id=r.get("order_id"),
                            group_name=r.get("group_name"),
                            login=r.get("login"),
                        )
                        await self._send_fp_chat(r["chat_id"], msg)
                    auto_ret = bool(self.config.get("auto_return_to_sale"))
                    if needs_pwd_rotate and r.get("account_id"):
                        self._add_log(
                            f"Аренда {r.get('login')} ({r.get('buyer')}) завершена — запускаю смену пароля в Steam"
                        )
                        self._schedule_end_of_rental_password_rotation(
                            str(r["account_id"]),
                            "Истечение аренды",
                        )
                    else:
                        self._add_log(
                            f"Аренда {r.get('login')} ({r.get('buyer')}) завершена — "
                            + ("аккаунт возвращён в продажу" if auto_ret else "ожидает проверки доступа"),
                            "INFO" if auto_ret else "WARN",
                        )
                        if not auto_ret:
                            await self._notify_tg(
                                f"🔓 RentSteam: аренда {r.get('login')} ({r.get('buyer')}) истекла.\n"
                                "Проверьте доступ / смените пароль и верните аккаунт в продажу в интерфейсе."
                            )
                        affected_lots = self._collect_lot_int_ids(grp, acc_obj)
                        if affected_lots:
                            self._schedule_lots_sync(affected_lots, force=False)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка фонового таймера: {exc}", "WARN")
            await asyncio.sleep(5)

    async def on_event(self, data: dict[str, Any]) -> None:
        acc = data.get("account") or {}
        if acc.get("golden_key"):
            self._account_auth = {
                "golden_key": acc["golden_key"],
                "user_agent": acc.get("user_agent", ""),
                "username": acc.get("username", ""),
            }

        if not self.config.get("enabled"):
            return

        etype = data.get("type")
        if etype == "new_order":
            order = data.get("order") or {}
            if "PAID" in str(order.get("status") or "").upper():
                await self._handle_paid_order(order)
            return

        if etype == "sync_paid_orders":
            orders = data.get("orders") or []
            if not self._initial_sync_done:
                self._initial_sync_done = True
                now_utc_ts = time.time()
                for o in orders:
                    oid = str(o.get("order_id") or "").lstrip("#").strip()
                    if not oid:
                        continue
                    self._seeded_paid_orders.add(oid)
                    st = str(o.get("status") or "").upper()
                    if "PAID" in st and oid not in set(self.config.get("processed_orders") or []):
                        # Если заказ оплачен в последние 15 минут (например, во время перезапуска воркера), обрабатываем его
                        is_fresh = False
                        if o.get("date_iso"):
                            try:
                                odt = datetime.fromisoformat(str(o["date_iso"]))
                                is_fresh = (now_utc_ts - odt.timestamp()) <= 900
                            except Exception:
                                is_fresh = False
                        if is_fresh:
                            await self._handle_paid_order(o)
                # Первичная сверка видимости привязанных лотов на FunPay после старта
                self._schedule_lots_sync(force=True)
                return
            for o in orders:
                oid = str(o.get("order_id") or "").lstrip("#").strip()
                st = str(o.get("status") or "").upper()
                if "REFUND" in st:
                    await self._handle_refund_order(oid)
                elif "PAID" in st and oid and oid not in self._seeded_paid_orders:
                    self._seeded_paid_orders.add(oid)
                    await self._handle_paid_order(o)
            return

        if etype == "order_refunded":
            order = data.get("order") or data
            await self._handle_refund_order(str(order.get("order_id") or ""))
            return

        if etype == "new_review" and self.config.get("review_bonus_enabled"):
            rev = data.get("review") or {}
            rating = int(rev.get("rating") or 0)
            min_stars = max(1, min(5, int(self.config.get("review_bonus_min_stars") or 5)))
            if rating >= min_stars:
                await self.grant_review_bonus(
                    order_id=str(rev.get("order_id") or ""),
                    chat_id=rev.get("chat_id") or "",
                    buyer=str(rev.get("buyer_name") or ""),
                    rating=rating,
                    notify_chat=True,
                )
            return

        if etype == "new_message":
            ch = data.get("chat") or {}
            cid = int(ch.get("chat_id") or 0)
            text = str(ch.get("last_message") or "").strip()
            author = str(ch.get("author") or ch.get("name") or "Покупатель")
            if not cid or not text:
                return
            low_author = author.lower()
            if "funpay" in low_author or low_author in ("система", "support"):
                return
            # Если заказ выдался до определения chat_id — подхватываем chat_id из первого сообщения покупателя
            for r in self._find_active_rentals_for_buyer(cid, author):
                if not r.get("chat_id"):
                    r["chat_id"] = str(cid)
                    if not r.get("delivered_sent"):
                        acc_obj = next((a for a in self.accounts if a.get("id") == r.get("account_id")), None)
                        if acc_obj:
                            exp_str = datetime.fromtimestamp(float(r["expires_at"])).strftime("%d.%m %H:%M")
                            rem_str = format_duration_ru(max(0.0, float(r["expires_at"]) - time.time()))
                            grp_obj = next((g for g in self.groups if g.get("id") == r.get("group_id")), None)
                            notes = str((grp_obj or {}).get("notes") or "").strip()
                            notes_block = f"\n\n📝 Примечание: {notes}" if notes else ""
                            bonus_block, _ = self._review_bonus_blocks(str(r.get("group_id") or ""))
                            deliv_msg = self._render_tpl(
                                "delivered",
                                buyer=author,
                                chat_id=cid,
                                order_id=r.get("order_id"),
                                group_name=r.get("group_name"),
                                login=acc_obj["login"],
                                password=acc_obj["password"],
                                expires_at=exp_str,
                                remaining=rem_str,
                                review_bonus_block=bonus_block,
                                group_notes_block=notes_block,
                            )
                            if await self._send_fp_chat(cid, deliv_msg):
                                r["delivered_sent"] = True
                    self._persist_all()
            res = self._resolve_buyer_command(text, cid, author, dry_run=False)
            if res:
                if res.get("kind") == "apply_extension":
                    try:
                        await self.apply_pending_extension(
                            str(res["pending_id"]),
                            str(res["selector"]),
                            notify_chat=True,
                        )
                    except Exception as ext_exc:
                        await self._send_fp_chat(cid, f"⚠️ Не удалось применить продление: {ext_exc}")
                    return
                if res.get("notify_tg"):
                    await self._notify_tg(str(res["notify_tg"]))
                if res.get("reply") and await self._send_fp_chat(cid, res["reply"]):
                    self._add_log(f"Команда ({res.get('kind')}) от {author} → чат #{cid}")

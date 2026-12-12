"""FunPay Target Worker Plugin: AutoResponder.

Приветствия, ответы по ключевым словам, пользовательские команды и ответы на отзывы.
Документация: https://funpaypulse.com/docs/plugins/autoresponder
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from app.core.plugin_base import BasePlugin

DATA_DIR = Path(
    os.environ.get("AUTORESPONDER_DATA_DIR")
    or (Path(__file__).resolve().parent.parent.parent / "data" / "auto_responder")
)
SEED_DIR = Path(__file__).resolve().parent / "data"
CONFIG_PATH = DATA_DIR / "config.json"
LOGS_PATH = DATA_DIR / "logs.json"
SEED_CONFIG_PATH = SEED_DIR / "config.json"

DEFAULT_TEMPLATES = {
    "greeting": (
        "Здравствуйте, {buyer_name}! 👋\n"
        "Спасибо за обращение. Опишите, пожалуйста, ваш вопрос — отвечу в ближайшее время."
    ),
    "review_1": "Спасибо за отзыв! Нам жаль, что не всё прошло гладко. Напишите, что случилось — обязательно поможем.",
    "review_2": "Спасибо за отзыв! Подскажите, что можно улучшить — постараемся стать лучше.",
    "review_3": "Спасибо за отзыв! Рады, что в целом всё прошло хорошо.",
    "review_4": "Спасибо за отличный отзыв! Всегда рады помочь.",
    "review_5": "Спасибо за 5 звёзд! Очень приятно, ждём вас снова. ⭐",
    "cmd_help": (
        "📋 Доступные команды:\n"
        "{commands}"
    ),
}

DEFAULT_CONFIG = {
    "enabled": False,
    "user_stopped": False,
    # --- Приветствия ---
    "greeting_enabled": True,
    "greeting_delay_sec": 2,
    "greeting_only_new": True,
    "greeting_cooldown_days": 0,
    "greeting_template": DEFAULT_TEMPLATES["greeting"],
    # --- Ключевые слова ---
    "keywords_enabled": True,
    # [{"id","pattern","mode": exact|contains|starts_with|regex,"reply","cooldown_sec","enabled"}]
    "keyword_rules": [],
    # --- Команды ---
    "commands_enabled": True,
    "command_prefix": "!",
    # [{"id","command","aliases":[...],"reply","enabled"}]
    "command_rules": [],
    # --- Отзывы ---
    "reviews_enabled": True,
    "review_delay_sec": 5,
    "review_skip_empty": True,
    "review_templates": {
        "1": DEFAULT_TEMPLATES["review_1"],
        "2": DEFAULT_TEMPLATES["review_2"],
        "3": DEFAULT_TEMPLATES["review_3"],
        "4": DEFAULT_TEMPLATES["review_4"],
        "5": DEFAULT_TEMPLATES["review_5"],
    },
    # --- Общее ---
    "templates_version": 1,
    "legacy_migrated": False,
}

_INSTANCE: AutoResponderPlugin | None = None


def get_autoresponder_plugin() -> AutoResponderPlugin | None:
    return _INSTANCE


class AutoResponderPlugin(BasePlugin):
    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        global _INSTANCE
        super().__init__(manifest, log_callback=log_callback)
        _INSTANCE = self
        self.config: dict[str, Any] = {}
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        # Состояние кулдаунов/дедупликации: (chat_id, key) -> timestamp
        self._cooldowns: dict[str, float] = {}
        self._greeted: dict[str, float] = {}      # chat_id -> ts первого приветствия
        self._reviewed: set[str] = set()          # order_id/chat_id отвеченных отзывов
        self._pending: dict[str, asyncio.Task] = {}
        self._stats = {"greetings": 0, "keywords": 0, "commands": 0, "reviews": 0}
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
            print(f"[AutoResponder] Не удалось сохранить {path.name}: {exc}")

    def _load_all(self) -> None:
        raw = self._read_json(CONFIG_PATH, {})
        if not raw and SEED_CONFIG_PATH.is_file():
            raw = self._read_json(SEED_CONFIG_PATH, {})
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(raw, dict):
            cfg.update(raw)
        # Вложенные словари мержим, чтобы новые дефолты подхватывались
        rt = dict(DEFAULT_CONFIG["review_templates"])
        if isinstance(cfg.get("review_templates"), dict):
            rt.update({k: v for k, v in cfg["review_templates"].items() if isinstance(v, str)})
        cfg["review_templates"] = rt
        if not isinstance(cfg.get("keyword_rules"), list):
            cfg["keyword_rules"] = []
        if not isinstance(cfg.get("command_rules"), list):
            cfg["command_rules"] = []
        self.config = cfg
        logs = self._read_json(LOGS_PATH, [])
        self.logs = logs if isinstance(logs, list) else []

    def _add_log(self, message: str, level: str = "INFO") -> None:
        self.logs.insert(0, {
            "ts": datetime.now().strftime("%d.%m. %H:%M"),
            "level": level.upper(),
            "message": message,
        })
        self.logs = self.logs[:200]
        self._save_json(LOGS_PATH, self.logs)

    # --------------------------------------------------------------- lifecycle
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self.config["user_stopped"] = False
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Плагин запущен")
        await self.log("AutoResponder запущен")
        # Авто-миграция старых правил из «Переписки» (AutoReplyRule в БД).
        # Выполняется один раз при первом запуске, чтобы пользователю не пришлось ничего переносить.
        try:
            await self._migrate_legacy_rules()
        except Exception as exc:
            self._add_log(f"Миграция правил пропущена: {exc}", "WARN")

    async def _migrate_legacy_rules(self) -> dict[str, Any]:
        """Переносит AutoReplyRule из БД в keyword_rules плагина (однократно)."""
        if self.config.get("legacy_migrated"):
            return {"migrated": 0, "skipped": True}

        from sqlalchemy import select  # noqa: PLC0415

        from app.database import async_session_factory  # noqa: PLC0415
        from app.models import AutoReplyRule  # noqa: PLC0415

        async with async_session_factory() as db:
            rows = (
                await db.execute(
                    select(AutoReplyRule).where(AutoReplyRule.is_active.is_(True))
                )
            ).scalars().all()

        existing = self.config.get("keyword_rules") or []
        existing_patterns = {
            str(r.get("pattern") or "").strip().lower() for r in existing if isinstance(r, dict)
        }

        added = 0
        for rule in rows:
            kw = str(getattr(rule, "keyword", "") or "").strip()
            reply = str(getattr(rule, "response_text", "") or "").strip()
            if not kw or not reply or kw.lower() in existing_patterns:
                continue
            existing.append({
                "id": f"legacy_{getattr(rule, 'id', added)}",
                "pattern": kw,
                "mode": "contains",  # старые правила работали по вхождению
                "reply": reply,
                "cooldown_sec": 60,
                "enabled": True,
            })
            existing_patterns.add(kw.lower())
            added += 1

        self.config["keyword_rules"] = existing
        self.config["legacy_migrated"] = True
        self._save_json(CONFIG_PATH, self.config)

        if added:
            self._add_log(f"Миграция: перенесено правил из «Переписки» — {added}")
            await self.log(f"AutoResponder: перенесено {added} старых правил автоответа")
        else:
            self._add_log("Миграция: старых правил не найдено")
        return {"migrated": added, "skipped": False}

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self.config["user_stopped"] = True
        self._save_json(CONFIG_PATH, self.config)
        for t in list(self._pending.values()):
            if t and not t.done():
                t.cancel()
        self._pending.clear()
        self._add_log("Плагин остановлен")
        await self.log("AutoResponder остановлен")

    # ------------------------------------------------------------------ state
    def get_state(self) -> dict[str, Any]:
        return {
            "config": dict(self.config),
            "logs": self.logs,
            "stats": dict(self._stats),
            "default_templates": DEFAULT_TEMPLATES,
            "build": {
                "plugin_version": self.version,
                "enabled": bool(self.config.get("enabled")),
                "data_dir": str(DATA_DIR),
                "has_account_auth": bool(self._account_auth.get("golden_key")),
            },
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k == "review_templates" and isinstance(v, dict):
                self.config["review_templates"].update(
                    {str(a): b for a, b in v.items() if isinstance(b, str)}
                )
                continue
            if k in DEFAULT_CONFIG:
                self.config[k] = v
        self._save_json(CONFIG_PATH, self.config)
        self._add_log("Настройки обновлены")
        return self.get_state()

    # -------------------------------------------------------------- helpers
    async def _send_fp_chat(self, chat_id: int | str, text: str) -> None:
        if not chat_id or not text:
            return
        gk = self._account_auth.get("golden_key")
        ua = self._account_auth.get("user_agent", "")
        if not gk:
            self._add_log("Нет авторизации FunPay — ответ не отправлен", "WARN")
            return
        try:
            from app.routers.chats import _send_chat_message_sync  # noqa: PLC0415

            await asyncio.to_thread(_send_chat_message_sync, gk, ua, int(chat_id), text)
        except Exception as exc:
            self._add_log(f"Ошибка отправки в чат #{chat_id}: {exc}", "ERROR")

    @staticmethod
    def _render(template: str, ctx: dict[str, Any]) -> str:
        out = template or ""
        for k, v in ctx.items():
            out = out.replace("{" + k + "}", str(v))
        return out

    @staticmethod
    def _ctx(buyer_name: str, **extra: Any) -> dict[str, Any]:
        now = datetime.now()
        base = {
            "buyer_name": buyer_name or "покупатель",
            "order_title": "",
            "order_price": "",
            "time": now.strftime("%H:%M"),
            "date": now.strftime("%d.%m.%Y"),
            "rating": "",
            "review_text": "",
        }
        base.update({k: v for k, v in extra.items() if v is not None})
        return base

    def _cooldown_ok(self, key: str, seconds: float) -> bool:
        now = time.time()
        last = self._cooldowns.get(key, 0.0)
        if seconds > 0 and (now - last) < seconds:
            return False
        self._cooldowns[key] = now
        return True

    # ---------------------------------------------------- keyword matching
    @staticmethod
    def _match_rule(text: str, pattern: str, mode: str) -> bool:
        low = (text or "").strip().lower()
        pat = (pattern or "").strip()
        if not pat:
            return False
        if mode == "exact":
            return low == pat.lower()
        if mode == "starts_with":
            return low.startswith(pat.lower())
        if mode == "regex":
            try:
                return re.search(pat, low, re.IGNORECASE | re.DOTALL) is not None
            except re.error:
                return False
        # по умолчанию contains
        return pat.lower() in low

    # ----------------------------------------------------------- main event
    async def on_event(self, data: dict[str, Any]) -> None:
        acc = data.get("account") or {}
        if acc.get("golden_key"):
            self._account_auth = {
                "golden_key": acc["golden_key"],
                "user_agent": acc.get("user_agent", ""),
            }
        if data.get("type") in ("new_message", "review"):
            self._account_auth.setdefault("username", str(acc.get("username") or ""))

        if not self.config.get("enabled"):
            return

        etype = data.get("type")
        if etype == "new_message":
            await self._handle_message(data)
        # Ответы на отзывы настраиваются в аккаунте FunPay (Cardinal),
        # поэтому плагин на событие new_review не реагирует.

    async def _handle_message(self, data: dict[str, Any]) -> None:
        ch = data.get("chat") or {}
        cid = int(ch.get("chat_id") or 0)
        text = str(ch.get("last_message") or "").strip()
        author = str(ch.get("author") or ch.get("name") or "Покупатель")
        if not cid or not text:
            return

        low_author = author.lower()
        if "funpay" in low_author or low_author in ("система", "support"):
            return

        ctx = self._ctx(author)

        # 1. Команды (высший приоритет)
        if self.config.get("commands_enabled") and await self._try_commands(cid, text, ctx):
            return

        # 2. Ключевые слова
        if self.config.get("keywords_enabled") and await self._try_keywords(cid, text, ctx):
            return

        # 3. Приветствие на первое сообщение.
        # Не приветствуем, если это уже делает Cardinal в настройках аккаунта —
        # иначе покупатель получит два приветствия.
        cardinal_handles_greeting = bool(data.get("cardinal_greeting"))
        if self.config.get("greeting_enabled") and not cardinal_handles_greeting:
            await self._maybe_greet(cid, text, ctx)

    async def _try_commands(self, cid: int, text: str, ctx: dict[str, Any]) -> bool:
        prefix = str(self.config.get("command_prefix") or "!")
        rules = self.config.get("command_rules") or []
        if not rules:
            return False
        low = text.strip().lower()
        # Нормализуем «! help» -> «!help»
        normalized = re.sub(rf"^{re.escape(prefix)}\s+", prefix, low)

        for rule in rules:
            if not rule.get("enabled", True):
                continue
            names = [str(rule.get("command") or "").strip().lower()]
            names += [str(a).strip().lower() for a in (rule.get("aliases") or [])]
            names = [n for n in names if n]
            matched = any(
                normalized == f"{prefix}{n}" or normalized == f"{prefix}{n.lstrip(prefix)}"
                for n in names
            )
            if not matched:
                continue
            if not self._cooldown_ok(f"cmd:{cid}:{rule.get('id')}", 2.0):
                return True
            if str(rule.get("command") or "").lower() in ("help", "помощь", "команды"):
                ctx = {**ctx, "commands": self._commands_list()}
            reply = self._render(str(rule.get("reply") or ""), ctx)
            if reply.strip():
                await self._send_fp_chat(cid, reply)
                self._stats["commands"] += 1
                self._add_log(f"Команда «{prefix}{rule.get('command')}» → чат #{cid}")
            return True
        return False

    def _commands_list(self) -> str:
        prefix = str(self.config.get("command_prefix") or "!")
        lines = []
        for r in self.config.get("command_rules") or []:
            if not r.get("enabled", True):
                continue
            cmd = str(r.get("command") or "").strip()
            if not cmd:
                continue
            desc = str(r.get("description") or "").strip()
            lines.append(f"{prefix}{cmd}" + (f" — {desc}" if desc else ""))
        return "\n".join(lines) if lines else "— команд пока нет —"

    async def _try_keywords(self, cid: int, text: str, ctx: dict[str, Any]) -> bool:
        for rule in self.config.get("keyword_rules") or []:
            if not rule.get("enabled", True):
                continue
            if not self._match_rule(text, str(rule.get("pattern") or ""), str(rule.get("mode") or "contains")):
                continue
            cd = float(rule.get("cooldown_sec") or 60)
            if not self._cooldown_ok(f"kw:{cid}:{rule.get('id')}", cd):
                return True
            reply = self._render(str(rule.get("reply") or ""), ctx)
            if reply.strip():
                await self._send_fp_chat(cid, reply)
                self._stats["keywords"] += 1
                self._add_log(f"Ключевое слово «{rule.get('pattern')}» → чат #{cid}")
            return True
        return False

    async def _maybe_greet(self, cid: int, text: str, ctx: dict[str, Any]) -> None:
        key = str(cid)
        now = time.time()
        prev = self._greeted.get(key, 0.0)
        if prev > 0 and self.config.get("greeting_only_new", True):
            return
        cd_days = float(self.config.get("greeting_cooldown_days") or 0)
        if prev > 0 and cd_days > 0 and (now - prev) < cd_days * 86400:
            return
        tpl = str(self.config.get("greeting_template") or "").strip()
        if not tpl:
            return
        self._greeted[key] = now
        delay = max(0, int(self.config.get("greeting_delay_sec") or 0))

        async def _send() -> None:
            if delay:
                await asyncio.sleep(delay)
            await self._send_fp_chat(cid, self._render(tpl, ctx))
            self._stats["greetings"] += 1
            self._add_log(f"Приветствие отправлено в чат #{cid}")

        task = asyncio.create_task(_send())
        self._pending[f"greet:{cid}"] = task
        task.add_done_callback(lambda _t: self._pending.pop(f"greet:{cid}", None))

    # --------------------------------------------------------------- reviews
    async def _handle_review(self, data: dict[str, Any]) -> None:
        """Ответ на отзыв. Ожидает поля: chat_id, rating (1-5), text, buyer_name, order_id."""
        if not self.config.get("reviews_enabled"):
            return
        rev = data.get("review") or data.get("chat") or {}
        cid = int(rev.get("chat_id") or data.get("chat_id") or 0)
        try:
            rating = int(rev.get("rating") or 0)
        except (TypeError, ValueError):
            rating = 0
        review_text = str(rev.get("text") or rev.get("last_message") or "").strip()
        buyer = str(rev.get("buyer_name") or rev.get("name") or "покупатель")
        order_id = str(rev.get("order_id") or "")

        if not (1 <= rating <= 5):
            return
        if self.config.get("review_skip_empty", True) and not review_text:
            return
        dedupe_key = order_id or str(cid)
        if dedupe_key in self._reviewed:
            return
        tpl = str((self.config.get("review_templates") or {}).get(str(rating)) or "").strip()
        if not tpl or not cid:
            return

        self._reviewed.add(dedupe_key)
        ctx = self._ctx(buyer, rating=rating, review_text=review_text)
        delay = max(0, int(self.config.get("review_delay_sec") or 0))

        async def _send() -> None:
            if delay:
                await asyncio.sleep(delay)
            await self._send_fp_chat(cid, self._render(tpl, ctx))
            self._stats["reviews"] += 1
            self._add_log(f"Ответ на отзыв {rating}★ → чат #{cid}")

        task = asyncio.create_task(_send())
        self._pending[f"rev:{dedupe_key}"] = task
        task.add_done_callback(lambda _t: self._pending.pop(f"rev:{dedupe_key}", None))

    # ------------------------------------------------------- manual triggers
    async def send_test(self, chat_id: int, kind: str = "greeting") -> dict[str, Any]:
        """Отправить тестовое сообщение в чат для проверки настройки."""
        ctx = self._ctx("Тестовый покупатель")
        if kind == "greeting":
            tpl = str(self.config.get("greeting_template") or "")
        elif kind == "review":
            rating = str(self.config.get("_test_rating") or "5")
            tpl = str((self.config.get("review_templates") or {}).get(rating) or "")
            ctx = {**ctx, "rating": rating, "review_text": "Тестовый отзыв"}
        else:
            return {"ok": False, "error": "Неизвестный тип теста"}
        if not str(tpl).strip():
            return {"ok": False, "error": "Шаблон пустой"}
        await self._send_fp_chat(chat_id, self._render(tpl, ctx))
        return {"ok": True}

"""FunPay Target Worker Plugin: AutoTicket.

Автоматизация создания обращений (тикетов) в службу поддержки FunPay
(https://support.funpay.com) по просроченным неодобренным заказам (> 24 часов).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import html as html_lib
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse
import uuid

from bs4 import BeautifulSoup
import requests

from app.core.plugin_base import BasePlugin

logger = logging.getLogger(__name__)

DATA_DIR = Path(
    os.environ.get("AUTOTICKET_DATA_DIR")
    or (Path(__file__).resolve().parent.parent.parent / "data" / "auto_ticket")
)
CONFIG_PATH = DATA_DIR / "config.json"
STATE_PATH = DATA_DIR / "state.json"
LOGS_PATH = DATA_DIR / "logs.json"

MAX_ORDERS_PER_TICKET = 100
SUPPORT_BASE_URL = "https://support.funpay.com"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "auto_send_enabled": True,
    "min_order_age_hours": 24,
    "check_interval_minutes": 5,
    "auto_send_interval_minutes": 60,
    "auto_send_order_limit": 5,
    "order_cooldown_hours": 24,
    "message_template": "1. {order_ids}\n2. Нету",
    "excluded_categories": [],
    "excluded_keywords": [],
    "notify_tg": True,
    "notify_on_success": True,
    "notify_on_error": True,
    "last_auto_send_at": 0.0,
    "last_check_at": 0.0,
}


def _uid(prefix: str = "tkt") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _safe_str_list(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = str(raw or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _render_ticket_message(
    template: str,
    order_ids: list[str],
    username: str = "",
) -> str:
    cleaned = [str(oid or "").lstrip("#").strip() for oid in order_ids if str(oid or "").strip()]
    order_ids_hash = ", ".join(f"#{oid}" for oid in cleaned)
    order_ids_plain = ", ".join(cleaned)
    tpl = str(template or DEFAULT_CONFIG["message_template"])
    if "{order_ids}" not in tpl and "{order_ids_plain}" not in tpl:
        tpl = f"{tpl.rstrip()}\n1. {{order_ids}}"
    try:
        return tpl.format(
            order_ids=order_ids_hash,
            order_ids_plain=order_ids_plain,
            count=len(cleaned),
            username=username or "",
        )
    except Exception:
        return f"1. {order_ids_hash}\n2. Нету"


def _message_to_body_html(text: str) -> str:
    escaped = html_lib.escape(str(text or "").strip())
    html_lines = "<br>".join(escaped.splitlines()) if escaped else ""
    return f'<p dir="auto">{html_lines}</p>'


def _extract_csrf_and_username(html_text: str) -> tuple[str, str]:
    soup = BeautifulSoup(html_text or "", "html.parser")
    username = ""
    dropdown = soup.find("div", {"class": "dropdown"})
    if dropdown:
        span = dropdown.find("span")
        if span and span.text:
            username = span.text.strip()
    if not username:
        user_el = soup.select_one(".user-link-name, .navbar .dropdown-toggle")
        if user_el and user_el.text:
            username = user_el.text.strip()

    csrf = ""
    token_input = soup.find("input", {"id": "ticket__token"}) or soup.find("input", {"name": "ticket[_token]"})
    if token_input and token_input.get("value"):
        csrf = str(token_input.get("value") or "").strip()
    if not csrf:
        token_attr = soup.find(attrs={"data-csrf-token": True})
        if token_attr and token_attr.get("data-csrf-token"):
            csrf = str(token_attr.get("data-csrf-token") or "").strip()
    if not csrf:
        m = re.search(r'"csrfToken"\s*:\s*"([^"]+)"', html_text or "")
        if m:
            csrf = m.group(1).strip()
    return csrf, username


def _extract_support_form_error(html_text: str) -> str:
    soup = BeautifulSoup(html_text or "", "html.parser")
    for sel in (".form-error-message", ".help-block", ".alert-danger", ".flash-error"):
        el = soup.select_one(sel)
        if el and el.text and el.text.strip():
            return el.text.strip()[:300]
    return ""


def _parse_ticket_response(resp: requests.Response) -> tuple[str, str]:
    """Разбирает ответ POST /tickets/create/1 (поддерживает 302, HTML-редирект и AJAX JSON).

    Возвращает (ticket_id, ticket_url) или кидает ValueError с ошибкой поддержки.
    """
    ctype = str(resp.headers.get("content-type") or "").lower()
    text = resp.text or ""
    if "application/json" in ctype or text.lstrip().startswith("{"):
        try:
            data = resp.json()
        except Exception:
            data = {}
        if isinstance(data, dict):
            err = data.get("error") or data.get("message")
            errs = data.get("errors")
            if errs and isinstance(errs, (list, dict)):
                err = err or json.dumps(errs, ensure_ascii=False)[:300]
            if err and not data.get("url") and not data.get("redirect"):
                raise ValueError(str(err))
            target_url = str(data.get("url") or data.get("redirect") or data.get("location") or "").strip()
            if target_url:
                if target_url.startswith("/"):
                    target_url = f"{SUPPORT_BASE_URL}{target_url}"
                m = re.search(r"/tickets/(\d+)", target_url)
                tid = m.group(1) if m else (target_url.rstrip("/").split("/")[-1] or "Created")
                return tid, target_url

    loc = str(resp.headers.get("Location") or "").strip()
    final_url = loc or str(resp.url or "")
    if final_url.startswith("/"):
        final_url = f"{SUPPORT_BASE_URL}{final_url}"
    m = re.search(r"/tickets/(\d+)", final_url)
    if m:
        return m.group(1), final_url

    form_err = _extract_support_form_error(text)
    if form_err:
        raise ValueError(form_err)
    if resp.status_code >= 400:
        raise ValueError(f"HTTP {resp.status_code} от support.funpay.com")
    raise ValueError("support.funpay.com не подтвердил создание тикета (проверьте поля и авторизацию)")


class AutoTicketPlugin(BasePlugin):
    """Автоматизация тикетов в поддержку FunPay для просроченных заказов (>24ч)."""

    def __init__(self, manifest: dict[str, Any], log_callback: Any = None) -> None:
        super().__init__(manifest, log_callback=log_callback)
        self._lock = asyncio.Lock()
        self._watcher_task: asyncio.Task | None = None
        self.config: dict[str, Any] = dict(DEFAULT_CONFIG)
        self.sent_orders: dict[str, float] = {}
        self.tickets_history: list[dict[str, Any]] = []
        self.cached_overdue: list[dict[str, Any]] = []
        self.support_username: str = ""
        self.support_checked_at: float = 0.0
        self.support_error: str = ""
        self.logs: list[dict[str, Any]] = []
        self._account_auth: dict[str, str] = {}
        self._load_all()

    # --------------------------------------------------------------- Persistence
    def _read_json(self, path: Path, default: Any) -> Any:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("AutoTicket failed reading %s: %s", path.name, exc)
        return default

    def _save_json(self, path: Path, data: Any) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _load_all(self) -> None:
        raw_cfg = self._read_json(CONFIG_PATH, {})
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(raw_cfg, dict):
            cfg.update(raw_cfg)
        cfg["excluded_categories"] = _safe_str_list(cfg.get("excluded_categories"))
        cfg["excluded_keywords"] = _safe_str_list(cfg.get("excluded_keywords"))
        self.config = cfg

        raw_state = self._read_json(STATE_PATH, {})
        if isinstance(raw_state, dict):
            so = raw_state.get("sent_orders")
            self.sent_orders = (
                {str(k): float(v) for k, v in so.items() if str(k).strip()}
                if isinstance(so, dict)
                else {}
            )
            hist = raw_state.get("tickets_history")
            self.tickets_history = hist if isinstance(hist, list) else []
            ov = raw_state.get("cached_overdue")
            self.cached_overdue = ov if isinstance(ov, list) else []
            self.support_username = str(raw_state.get("support_username") or "")
            self.support_checked_at = float(raw_state.get("support_checked_at") or 0.0)
            self.support_error = str(raw_state.get("support_error") or "")

        logs = self._read_json(LOGS_PATH, [])
        self.logs = logs if isinstance(logs, list) else []

    def _persist_all(self) -> None:
        cutoff = time.time() - 60 * 86400
        self.sent_orders = {k: v for k, v in self.sent_orders.items() if float(v) >= cutoff}
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(
            STATE_PATH,
            {
                "sent_orders": self.sent_orders,
                "tickets_history": self.tickets_history[:200],
                "cached_overdue": self.cached_overdue[:300],
                "support_username": self.support_username,
                "support_checked_at": self.support_checked_at,
                "support_error": self.support_error,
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

    async def _notify_tg(self, text: str, *, is_error: bool = False) -> None:
        if not self.config.get("notify_tg", True):
            return
        if is_error and not self.config.get("notify_on_error", True):
            return
        if not is_error and not self.config.get("notify_on_success", True):
            return
        try:
            from app.routers.extras import send_tg_event  # noqa: PLC0415

            await send_tg_event("order", text)
        except Exception:
            pass

    # --------------------------------------------------------------- Lifecycle & State
    async def on_start(self) -> None:
        self.config["enabled"] = True
        self._persist_all()
        if self._watcher_task is None or self._watcher_task.done():
            self._watcher_task = asyncio.create_task(self._watcher_loop())
        self._add_log("Плагин AutoTicket запущен")
        await self.log("Плагин AutoTicket запущен")

    async def on_stop(self) -> None:
        self.config["enabled"] = False
        self._persist_all()
        if self._watcher_task and not self._watcher_task.done():
            self._watcher_task.cancel()
            try:
                await self._watcher_task
            except asyncio.CancelledError:
                pass
        self._watcher_task = None
        self._add_log("Плагин AutoTicket остановлен")
        await self.log("Плагин AutoTicket остановлен")

    async def on_event(self, data: dict[str, Any]) -> None:
        acc = data.get("account") or {}
        if isinstance(acc, dict) and acc.get("golden_key"):
            self._account_auth = {
                "golden_key": str(acc["golden_key"]),
                "user_agent": str(acc.get("user_agent") or ""),
                "username": str(acc.get("username") or acc.get("funpay_username") or ""),
            }

    def get_state(self) -> dict[str, Any]:
        now = time.time()
        last_send = float(self.config.get("last_auto_send_at") or 0.0)
        interval_sec = max(60, int(self.config.get("auto_send_interval_minutes") or 60) * 60)
        next_auto_send_at = (last_send + interval_sec) if self.config.get("auto_send_enabled") and last_send > 0 else 0.0
        cooldown_sec = max(3600, int(self.config.get("order_cooldown_hours") or 24) * 3600)

        overdue_out: list[dict[str, Any]] = []
        eligible_count = 0
        cooldown_count = 0
        excluded_count = 0
        for item in self.cached_overdue:
            oid = str(item.get("order_id") or "")
            sent_ts = float(self.sent_orders.get(oid) or 0.0)
            in_cooldown = bool(sent_ts and (now - sent_ts) < cooldown_sec)
            is_excluded = bool(item.get("excluded"))
            if is_excluded:
                excluded_count += 1
            elif in_cooldown:
                cooldown_count += 1
            else:
                eligible_count += 1
            overdue_out.append({
                **item,
                "sent_at": sent_ts,
                "in_cooldown": in_cooldown,
                "cooldown_until": (sent_ts + cooldown_sec) if in_cooldown else 0.0,
            })

        return {
            "config": dict(self.config),
            "support": {
                "username": self.support_username,
                "checked_at": self.support_checked_at,
                "error": self.support_error,
            },
            "overdue_orders": overdue_out,
            "stats": {
                "eligible": eligible_count,
                "in_cooldown": cooldown_count,
                "excluded": excluded_count,
                "total_overdue": len(overdue_out),
                "sent_tickets_total": sum(1 for t in self.tickets_history if t.get("status") == "sent"),
                "failed_tickets_total": sum(1 for t in self.tickets_history if t.get("status") == "error"),
                "next_auto_send_at": next_auto_send_at,
            },
            "tickets_history": self.tickets_history[:100],
            "logs": self.logs[:100],
            "server_now": now,
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_state()
        bool_keys = ("enabled", "auto_send_enabled", "notify_tg", "notify_on_success", "notify_on_error")
        for k in bool_keys:
            if k in patch:
                self.config[k] = bool(patch[k])
        int_bounds = {
            "min_order_age_hours": (1, 720),
            "check_interval_minutes": (1, 120),
            "auto_send_interval_minutes": (5, 10080),
            "auto_send_order_limit": (1, MAX_ORDERS_PER_TICKET),
            "order_cooldown_hours": (1, 720),
        }
        for k, (lo, hi) in int_bounds.items():
            if k in patch and patch[k] != "":
                try:
                    self.config[k] = max(lo, min(hi, int(patch[k])))
                except (TypeError, ValueError):
                    pass
        if "message_template" in patch:
            tpl = str(patch["message_template"] or "").strip()
            if tpl:
                self.config["message_template"] = tpl
        if "excluded_categories" in patch:
            self.config["excluded_categories"] = _safe_str_list(patch["excluded_categories"])
        if "excluded_keywords" in patch:
            self.config["excluded_keywords"] = _safe_str_list(patch["excluded_keywords"])
        self._persist_all()
        self._add_log("Настройки AutoTicket обновлены")
        return self.get_state()

    # --------------------------------------------------------------- Auth & Support HTTP
    async def _get_fp_auth(self) -> tuple[str, str, str]:
        gk = str(self._account_auth.get("golden_key") or "").strip()
        ua = str(self._account_auth.get("user_agent") or "").strip()
        uname = str(self._account_auth.get("username") or "").strip()
        if gk:
            return gk, ua or DEFAULT_UA, uname
        try:
            from sqlalchemy import select  # noqa: PLC0415
            from app.database import async_session_factory  # noqa: PLC0415
            from app.models import FunPayAccount  # noqa: PLC0415

            async with async_session_factory() as db:
                acc = (
                    await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
                ).scalars().first()
            if acc and acc.golden_key:
                self._account_auth = {
                    "golden_key": acc.golden_key,
                    "user_agent": acc.user_agent or DEFAULT_UA,
                    "username": acc.funpay_username or "",
                }
                return acc.golden_key, acc.user_agent or DEFAULT_UA, acc.funpay_username or ""
        except Exception:
            pass
        raise ValueError("Активный аккаунт FunPay не подключён (нет golden_key)")

    def _create_support_session_sync(
        self, golden_key: str, user_agent: str
    ) -> tuple[requests.Session, str, str]:
        """Выполняет SSO на support.funpay.com и получает (session, csrf_token, support_username)."""
        from app.funpay_session import (  # noqa: PLC0415
            funpay_available,
            funpay_cooldown_left,
            get_fp_http_session,
            get_funpay_proxies,
            report_funpay_error,
            trip_funpay_cooldown,
        )

        if not funpay_available():
            raise ValueError(
                f"FunPay временно на паузе (сеть/лимит), повтор через {funpay_cooldown_left()} с"
            )

        ua = user_agent.strip() or DEFAULT_UA
        proxies = get_funpay_proxies()

        class _SupportSsoBounceError(ValueError):
            pass

        def _make_fp_session(seed_cookies: Any = None) -> requests.Session:
            s = requests.Session()
            if proxies:
                s.proxies.update(proxies)
            s.headers.update({
                "User-Agent": ua,
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
            })
            if seed_cookies is not None:
                for c in seed_cookies:
                    dom = str(getattr(c, "domain", "") or "funpay.com").lstrip(".")
                    if dom.endswith("funpay.com") and dom != "support.funpay.com":
                        s.cookies.set(c.name, c.value, domain="funpay.com")
            s.cookies.set("golden_key", golden_key, domain="funpay.com")
            return s

        def _run_sso_once(fp_sess: requests.Session, visit_acc_loc: bool = False) -> tuple[requests.Session, requests.Response]:
            sso_resp = fp_sess.get(
                "https://funpay.com/support/sso?return_to=%2Ftickets%2Fnew",
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Referer": "https://funpay.com/",
                },
                allow_redirects=False,
                timeout=20,
            )
            if sso_resp.status_code == 429:
                cd = trip_funpay_cooldown("AutoTicket SSO 429", rate_limit=True)
                raise ValueError(
                    f"FunPay временно ограничил запросы (429 Too Many Requests). Пауза ~{cd} с — подождите или проверьте прокси."
                )
            if sso_resp.status_code not in (301, 302, 303):
                raise ValueError(f"FunPay SSO вернул статус {sso_resp.status_code} (проверьте golden_key)")

            loc = str(sso_resp.headers.get("Location") or "").strip()
            if "/account/login" in loc:
                raise ValueError(
                    "FunPay не авторизовал golden_key для support.funpay.com (редирект на /account/login). Проверьте golden_key и User-Agent во вкладке «Аккаунты»."
                )
            access_url = urljoin("https://funpay.com", loc)
            parsed = urlparse(access_url)
            jwt_vals = parse_qs(parsed.query).get("jwt") or []
            if not jwt_vals or not jwt_vals[0]:
                raise ValueError("FunPay SSO не выдал JWT-токен для поддержки")

            # Отдельная чистая сессия только для support.funpay.com:
            # не смешиваем funpay.com PHPSESSID/golden_key и support PHPSESSID (причина 30 редиректов).
            sup_sess = requests.Session()
            if proxies:
                sup_sess.proxies.update(proxies)
            sup_sess.headers.update({
                "User-Agent": ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
            })

            access_resp = sup_sess.get(access_url, allow_redirects=False, timeout=20)
            if access_resp.status_code == 429:
                cd = trip_funpay_cooldown("support.funpay.com JWT 429", rate_limit=True)
                raise ValueError(
                    f"FunPay временно ограничил запросы (429 Too Many Requests). Пауза ~{cd} с."
                )
            if access_resp.status_code not in (200, 301, 302, 303):
                raise ValueError(f"support.funpay.com/access/jwt вернул статус {access_resp.status_code}")

            phpsessid = ""
            for c in sup_sess.cookies:
                if c.name == "PHPSESSID" and "support.funpay.com" in str(c.domain or ""):
                    phpsessid = str(c.value or "")
                    break
            if not phpsessid:
                raise ValueError("Не получен PHPSESSID от support.funpay.com")

            if visit_acc_loc:
                acc_loc = str(access_resp.headers.get("Location") or "").strip()
                if acc_loc:
                    acc_next = urljoin(SUPPORT_BASE_URL, acc_loc)
                    if urlparse(acc_next).netloc.lower() == "support.funpay.com" and "/tickets/new/1" not in acc_next:
                        try:
                            sup_sess.get(acc_next, allow_redirects=False, timeout=15)
                        except Exception:
                            pass

            # Пошаговый запрос /tickets/new/1 без авто-цикла через funpay.com/support/sso
            cur_url = f"{SUPPORT_BASE_URL}/tickets/new/1"
            form_resp = None
            for _ in range(5):
                r = sup_sess.get(
                    cur_url,
                    headers={"Referer": f"{SUPPORT_BASE_URL}/tickets/new"},
                    allow_redirects=False,
                    timeout=20,
                )
                if r.status_code == 429:
                    cd = trip_funpay_cooldown("support.funpay.com form 429", rate_limit=True)
                    raise ValueError(
                        f"FunPay временно ограничил запросы к поддержке (429 Too Many Requests). Пауза ~{cd} с — проверьте прокси."
                    )
                if r.status_code in (301, 302, 303, 307, 308):
                    nxt = urljoin(SUPPORT_BASE_URL, str(r.headers.get("Location") or "").strip())
                    nxt_host = urlparse(nxt).netloc.lower()
                    if nxt_host and nxt_host != "support.funpay.com":
                        raise _SupportSsoBounceError(f"support.funpay.com перенаправил обратно на {nxt}")
                    cur_url = nxt
                    continue
                r.raise_for_status()
                form_resp = r
                break

            if form_resp is None:
                raise _SupportSsoBounceError("Превышено число внутренних редиректов support.funpay.com")
            return sup_sess, form_resp

        trip_fn = trip_funpay_cooldown
        try:
            try:
                sess, form_resp = _run_sso_once(_make_fp_session(), visit_acc_loc=False)
            except _SupportSsoBounceError:
                warm_sess, *_ = get_fp_http_session(golden_key, ua, force_refresh=True)
                try:
                    sess, form_resp = _run_sso_once(_make_fp_session(warm_sess.cookies), visit_acc_loc=True)
                except _SupportSsoBounceError as bounce_exc:
                    raise ValueError(
                        "support.funpay.com сбросил сессию при входе через SSO. Проверьте golden_key, User-Agent браузера во вкладке «Аккаунты» и прокси."
                    ) from bounce_exc
        except ValueError:
            raise
        except Exception as exc:
            is_429, cd = report_funpay_error(exc, "AutoTicket support SSO")
            if is_429 or "429" in str(exc):
                raise ValueError(
                    f"FunPay временно ограничил запросы к поддержке (429 Too Many Requests). Пауза ~{cd or 60} с."
                ) from exc
            raise ValueError(f"Ошибка подключения к support.funpay.com: {exc}") from exc

        csrf_token, sup_user = _extract_csrf_and_username(form_resp.text)
        if not csrf_token:
            raise ValueError("Не удалось получить CSRF-токен формы support.funpay.com")
        return sess, csrf_token, sup_user

    def _send_ticket_sync(
        self,
        golden_key: str,
        user_agent: str,
        username_fallback: str,
        order_ids: list[str],
        message_text: str,
    ) -> tuple[str, str, str]:
        sess, csrf_token, sup_user = self._create_support_session_sync(golden_key, user_agent)
        field_username = sup_user or username_fallback or ""
        first_oid = str(order_ids[0]).lstrip("#").strip() if order_ids else ""
        payload = {
            "ticket[fields][1]": field_username,
            "ticket[fields][2]": first_oid,
            "ticket[fields][3]": "2",
            "ticket[fields][5]": "201",
            "ticket[comment][body_html]": _message_to_body_html(message_text),
            "ticket[comment][attachments]": "",
            "ticket[_token]": csrf_token,
            "ticket[submit]": "Отправить",
        }
        resp = sess.post(
            f"{SUPPORT_BASE_URL}/tickets/create/1",
            data=payload,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Origin": SUPPORT_BASE_URL,
                "Referer": f"{SUPPORT_BASE_URL}/tickets/new/1",
                "X-Requested-With": "XMLHttpRequest",
            },
            allow_redirects=True,
            timeout=25,
        )
        tid, url = _parse_ticket_response(resp)
        return tid, url, field_username

    async def test_support_connection(self) -> dict[str, Any]:
        gk, ua, uname = await self._get_fp_auth()
        now = time.time()
        try:
            _, _, sup_user = await asyncio.to_thread(self._create_support_session_sync, gk, ua)
            async with self._lock:
                self.support_username = sup_user or uname or "Подключено"
                self.support_checked_at = now
                self.support_error = ""
                self._persist_all()
            self._add_log(f"Проверка support.funpay.com успешна ({self.support_username})")
            return {
                "ok": True,
                "username": self.support_username,
                "state": self.get_state(),
            }
        except Exception as exc:
            err = str(exc) or exc.__class__.__name__
            async with self._lock:
                self.support_checked_at = now
                self.support_error = err
                self._persist_all()
            self._add_log(f"Ошибка проверки support.funpay.com: {err}", "ERROR")
            return {"ok": False, "error": err, "state": self.get_state()}

    # --------------------------------------------------------------- Orders Scanning
    @staticmethod
    def _classify_fp_error(exc: BaseException) -> tuple[bool, bool, bool, str]:
        msg = str(exc) or exc.__class__.__name__
        low = msg.lower()
        cls_low = exc.__class__.__name__.lower()
        sc = getattr(exc, "status_code", None)
        if sc is None:
            resp = getattr(exc, "response", None)
            if resp is not None:
                sc = getattr(resp, "status_code", None)
        try:
            from app.funpay_session import is_network_error  # noqa: PLC0415

            net_err = is_network_error(exc)
        except Exception:
            net_err = False
        is_429 = (sc == 429) or ("429" in msg) or ("too many requests" in low)
        is_auth = (sc in (401, 403, 428)) or ("428" in msg) or ("unauthorized" in cls_low) or ("unauthorized" in low)
        is_net = net_err or ("funpayunavailable" in cls_low) or ("timeout" in low) or ("connection" in low) or ("proxy" in low)
        if is_429:
            short = "429 (лимит запросов)"
        elif is_auth:
            short = f"{sc or 428} (проверка сессии)"
        elif is_net:
            short = "сбой сети/таймаут"
        else:
            short = msg[:140]
        return is_429, is_auth, is_net, short

    def _fetch_paid_orders_sync(self, golden_key: str, user_agent: str) -> list[dict[str, Any]]:
        from app.funpay_session import (  # noqa: PLC0415
            funpay_available,
            funpay_cooldown_left,
            get_fp_account,
            invalidate_fp_account,
            report_funpay_error,
        )

        self._last_scan_warning = ""
        if not funpay_available():
            raise ValueError(
                f"FunPay временно на паузе (сеть/лимит), повтор через {funpay_cooldown_left()} с"
            )

        try:
            account = get_fp_account(golden_key, user_agent)
            if not account.is_initiated:
                account.get()
        except Exception as exc:
            report_funpay_error(exc, "AutoTicket get_fp_account")
            is_429, is_auth, is_net, _ = self._classify_fp_error(exc)
            if is_429:
                raise ValueError(
                    "FunPay временно ограничил запросы (429 Too Many Requests). Подождите 1–2 минуты или проверьте прокси."
                ) from exc
            if is_auth:
                raise ValueError(
                    "FunPay отклонил авторизацию (428/Unauthorized). Проверьте golden_key, User-Agent и прокси."
                ) from exc
            if is_net:
                raise ValueError(
                    "Не удалось подключиться к FunPay (таймаут/сеть). Повторите позже или проверьте прокси."
                ) from exc
            raise ValueError(f"Ошибка подключения к FunPay: {str(exc) or exc.__class__.__name__}") from exc

        all_orders: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        start_from: str | None = None
        seen_cursors: set[str] = set()
        retried_auth = False

        for page_idx in range(40):
            while True:
                try:
                    next_id, sells = account.get_sells(
                        start_from=start_from,
                        include_paid=True,
                        include_closed=False,
                        include_refunded=False,
                        state="paid",
                    )
                    break
                except Exception as exc:
                    report_funpay_error(exc, f"AutoTicket get_sells p{page_idx + 1}")
                    is_429, is_auth, is_net, short_reason = self._classify_fp_error(exc)
                    if is_auth and not retried_auth:
                        retried_auth = True
                        try:
                            invalidate_fp_account(golden_key, user_agent)
                            time.sleep(1.0)
                            account = get_fp_account(golden_key, user_agent, force_refresh=True)
                            continue
                        except Exception as retry_exc:
                            exc = retry_exc
                            is_429, is_auth, is_net, short_reason = self._classify_fp_error(exc)

                    if all_orders:
                        self._last_scan_warning = (
                            f"загружена часть заказов ({len(all_orders)} шт., стр. {page_idx + 1}): "
                            f"FunPay вернул {short_reason}"
                        )
                        return all_orders

                    if is_429:
                        raise ValueError(
                            "FunPay временно ограничил запросы (429 Too Many Requests). Подождите 1–2 минуты или проверьте прокси."
                        ) from exc
                    if is_auth:
                        raise ValueError(
                            "FunPay отклонил запрос заказов (428/сессия). Проверьте golden_key, User-Agent и прокси."
                        ) from exc
                    if is_net:
                        raise ValueError(
                            "Не удалось подключиться к FunPay (таймаут/сеть). Повторите позже или проверьте прокси."
                        ) from exc
                    raise ValueError(
                        f"Ошибка загрузки заказов FunPay: {str(exc) or exc.__class__.__name__}"
                    ) from exc

            if not sells:
                break
            for s in sells:
                oid = str(getattr(s, "id", "") or "").lstrip("#").strip()
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)
                dt = getattr(s, "date", None)
                subcat_name = str(getattr(s, "subcategory_name", "") or "").strip()
                subcat_id = ""
                raw_html = str(getattr(s, "html", "") or "")
                m_sub = re.search(r"/(?:lots|chips)/(\d+)/", raw_html)
                if m_sub:
                    subcat_id = m_sub.group(1)
                ts = dt.timestamp() if isinstance(dt, datetime) else float(dt or 0.0)
                date_iso = (
                    (dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
                    if isinstance(dt, datetime)
                    else ""
                )
                all_orders.append({
                    "order_id": oid,
                    "description": str(getattr(s, "description", "") or ""),
                    "price": float(getattr(s, "price", 0.0) or 0.0),
                    "buyer": str(getattr(s, "buyer_username", "") or ""),
                    "subcategory_name": subcat_name,
                    "subcategory_id": subcat_id,
                    "created_ts": ts,
                    "date_iso": date_iso,
                })
            if not next_id or str(next_id) in seen_cursors or str(next_id) == start_from:
                break
            seen_cursors.add(str(next_id))
            start_from = str(next_id)
            time.sleep(2.0)
        return all_orders

    def _is_order_excluded(self, item: dict[str, Any]) -> str:
        excl_cats = {c.lower() for c in self.config.get("excluded_categories") or []}
        sub_id = str(item.get("subcategory_id") or "").strip().lower()
        sub_name = str(item.get("subcategory_name") or "").strip().lower()
        for ec in excl_cats:
            if not ec:
                continue
            if (sub_id and ec == sub_id) or (sub_name and ec in sub_name):
                return f"категория «{ec}»"

        excl_kw = [k.lower() for k in (self.config.get("excluded_keywords") or []) if str(k).strip()]
        hay = f"{item.get('order_id', '')} {item.get('description', '')} {item.get('buyer', '')}".lower()
        for kw in excl_kw:
            if kw in hay:
                return f"фильтр «{kw}»"
        return ""

    async def scan_overdue_orders(self) -> dict[str, Any]:
        gk, ua, _ = await self._get_fp_auth()
        now = time.time()
        min_age_hours = max(1, int(self.config.get("min_order_age_hours") or 24))
        min_age_sec = min_age_hours * 3600

        raw_orders = await asyncio.to_thread(self._fetch_paid_orders_sync, gk, ua)
        overdue: list[dict[str, Any]] = []
        for it in raw_orders:
            ts = float(it.get("created_ts") or 0.0)
            if ts <= 0:
                continue
            age_sec = now - ts
            if age_sec < min_age_sec:
                continue
            excl_reason = self._is_order_excluded(it)
            overdue.append({
                "order_id": it["order_id"],
                "description": it["description"],
                "price": it["price"],
                "buyer": it["buyer"],
                "subcategory_name": it["subcategory_name"],
                "subcategory_id": it["subcategory_id"],
                "created_ts": ts,
                "date_iso": it["date_iso"],
                "age_hours": round(age_sec / 3600.0, 1),
                "excluded": bool(excl_reason),
                "excluded_reason": excl_reason,
                "url": f"https://funpay.com/orders/{it['order_id']}/",
            })

        # Сортируем от самых старых к более новым
        overdue.sort(key=lambda x: float(x.get("created_ts") or 0.0))
        async with self._lock:
            self.cached_overdue = overdue
            self.config["last_check_at"] = now
            self._persist_all()
        scan_warn = str(getattr(self, "_last_scan_warning", "") or "").strip()
        if scan_warn:
            self._add_log(
                f"Частичная проверка заказов ({scan_warn}): просроченных (>{min_age_hours}ч) — {len(overdue)}",
                "WARN",
            )
        else:
            self._add_log(f"Проверка заказов завершена: просроченных (>{min_age_hours}ч) — {len(overdue)}")
        return self.get_state()

    # --------------------------------------------------------------- Ticket Sending
    async def send_ticket(
        self,
        order_ids: list[str] | None = None,
        *,
        mode: str = "manual",
        respect_cooldown: bool = False,
        message_override: str = "",
    ) -> dict[str, Any]:
        gk, ua, uname = await self._get_fp_auth()
        now = time.time()
        cooldown_sec = max(3600, int(self.config.get("order_cooldown_hours") or 24) * 3600)
        limit = max(1, min(MAX_ORDERS_PER_TICKET, int(self.config.get("auto_send_order_limit") or 5)))

        async with self._lock:
            if order_ids is None:
                candidates = []
                for it in self.cached_overdue:
                    if it.get("excluded"):
                        continue
                    oid = str(it.get("order_id") or "")
                    if not oid:
                        continue
                    if respect_cooldown:
                        sent_ts = float(self.sent_orders.get(oid) or 0.0)
                        if sent_ts and (now - sent_ts) < cooldown_sec:
                            continue
                    candidates.append(oid)
                target_ids = candidates[:limit]
            else:
                target_ids = [
                    str(x or "").lstrip("#").strip()
                    for x in order_ids
                    if str(x or "").lstrip("#").strip()
                ][:MAX_ORDERS_PER_TICKET]

        if not target_ids:
            raise ValueError("Нет подходящих просроченных заказов для отправки тикета")

        tpl = str(message_override or "").strip() or str(self.config.get("message_template") or "")
        rendered_msg = _render_ticket_message(tpl, target_ids, username=self.support_username or uname)

        ticket_id = ""
        ticket_url = ""
        sup_user = ""
        err_msg = ""
        try:
            ticket_id, ticket_url, sup_user = await asyncio.to_thread(
                self._send_ticket_sync,
                gk,
                ua,
                uname,
                target_ids,
                rendered_msg,
            )
        except Exception as exc:
            err_msg = str(exc) or exc.__class__.__name__

        now_done = time.time()
        entry = {
            "id": _uid("tkt"),
            "ticket_id": ticket_id,
            "url": ticket_url,
            "order_ids": target_ids,
            "message": rendered_msg,
            "created_at": now_done,
            "mode": mode,
            "status": "error" if err_msg else "sent",
            "error": err_msg,
        }
        async with self._lock:
            self.tickets_history.insert(0, entry)
            self.tickets_history = self.tickets_history[:200]
            if sup_user:
                self.support_username = sup_user
                self.support_checked_at = now_done
            if not err_msg:
                self.support_error = ""
                for oid in target_ids:
                    self.sent_orders[oid] = now_done
                if mode == "auto":
                    self.config["last_auto_send_at"] = now_done
            else:
                self.support_error = err_msg
                if mode == "auto":
                    self.config["last_auto_send_at"] = now_done
            self._persist_all()

        orders_str = ", ".join(f"#{oid}" for oid in target_ids)
        if err_msg:
            self._add_log(f"Ошибка отправки тикета ({orders_str}): {err_msg}", "ERROR")
            await self.log(f"Ошибка отправки тикета ({orders_str}): {err_msg}", "error")
            await self._notify_tg(
                f"❌ AutoTicket: не удалось создать тикет\nЗаказы: {orders_str}\nПричина: {err_msg}",
                is_error=True,
            )
            if mode == "manual":
                raise ValueError(err_msg)
        else:
            self._add_log(f"Тикет #{ticket_id} отправлен ({len(target_ids)} заказ.: {orders_str})")
            await self.log(f"Тикет #{ticket_id} отправлен ({orders_str})", "info")
            await self._notify_tg(
                f"🎫 AutoTicket: создан тикет #{ticket_id}\nЗаказы ({len(target_ids)}): {orders_str}"
                + (f"\n🔗 {ticket_url}" if ticket_url else ""),
                is_error=False,
            )

        return {"ticket": entry, "state": self.get_state()}

    def clear_order_cooldown(self, order_id: str | None = None) -> dict[str, Any]:
        if order_id:
            self.sent_orders.pop(str(order_id).lstrip("#").strip(), None)
            self._add_log(f"Сброшен кулдаун повтора для заказа #{order_id}")
        else:
            self.sent_orders.clear()
            self._add_log("Сброшен кулдаун повтора для всех заказов")
        self._persist_all()
        return self.get_state()

    def clear_history(self) -> dict[str, Any]:
        self.tickets_history.clear()
        self._persist_all()
        self._add_log("История тикетов очищена")
        return self.get_state()

    # --------------------------------------------------------------- Background Watcher
    async def _watcher_loop(self) -> None:
        while True:
            try:
                if not self.config.get("enabled"):
                    await asyncio.sleep(10)
                    continue

                now = time.time()
                check_sec = max(60, int(self.config.get("check_interval_minutes") or 5) * 60)
                last_chk = float(self.config.get("last_check_at") or 0.0)
                next_allowed = float(getattr(self, "_next_bg_scan_allowed_at", 0.0) or 0.0)
                if now >= next_allowed and (now - last_chk) >= check_sec:
                    try:
                        await self.scan_overdue_orders()
                        self._next_bg_scan_allowed_at = 0.0
                    except Exception as exc:
                        err_text = str(exc) or exc.__class__.__name__
                        fail_now = time.time()
                        is_rate_limit = ("429" in err_text) or ("ограничил" in err_text.lower())
                        cooldown_sec = max(check_sec, 300) if is_rate_limit else check_sec
                        self._next_bg_scan_allowed_at = fail_now + cooldown_sec
                        async with self._lock:
                            self.config["last_check_at"] = fail_now
                            self._persist_all()
                        self._add_log(
                            f"Пропущена проверка заказов (пауза {max(1, round(cooldown_sec / 60))} мин): {err_text}",
                            "WARN",
                        )

                if self.config.get("auto_send_enabled"):
                    auto_sec = max(300, int(self.config.get("auto_send_interval_minutes") or 60) * 60)
                    last_send = float(self.config.get("last_auto_send_at") or 0.0)
                    if (time.time() - last_send) >= auto_sec:
                        try:
                            await self.send_ticket(None, mode="auto", respect_cooldown=True)
                        except ValueError:
                            pass
                        except Exception as exc:
                            self._add_log(f"Ошибка автоотправки тикета: {exc}", "WARN")
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._add_log(f"Ошибка цикла AutoTicket: {exc}", "WARN")
                await asyncio.sleep(30)

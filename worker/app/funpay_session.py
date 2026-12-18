"""Thread-safe cached FunPay session pool preserving all cookies (golden_key, PHPSESSID, golden_seal)."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

import requests
from bs4 import BeautifulSoup

_LOCK = threading.Lock()
_SESSIONS: dict[tuple[str, str], tuple[float, Any]] = {}
_HTTP_SESSIONS: dict[tuple[str, str], dict[str, Any]] = {}
_TTL_SECONDS = 600.0

# Circuit breaker: если funpay.com недоступен с этого VPS, не долбим его каждым
# циклом (иначе все потоки висят в ConnectTimeout и API воркера перестаёт отвечать).
_BREAKER_LOCK = threading.Lock()
_BREAKER_OPEN_UNTIL = 0.0
_BREAKER_LAST_TRIP_AT = 0.0
_BREAKER_TRIES = 0
_BREAKER_BASE_COOLDOWN = 15.0     # первая пауза при сетевом сбое
_BREAKER_MAX_COOLDOWN = 120.0     # максимум 2 минуты вместо 5 минут

# Прокси из настроек приложения (БД). Приоритет выше FUNPAY_PROXY из .env.
_RUNTIME_PROXY = ""
_RUNTIME_PROXY_DISABLED = False
_PROXY_EPOCH = 0


class FunPayUnavailable(RuntimeError):
    """funpay.com недоступен — используйте кэш, не делайте новый запрос."""


def funpay_available() -> bool:
    """Можно ли сейчас пытаться достучаться до FunPay."""
    return time.monotonic() >= _BREAKER_OPEN_UNTIL


def funpay_cooldown_left() -> int:
    """Сколько секунд осталось до следующей попытки (0 — можно пробовать)."""
    left = _BREAKER_OPEN_UNTIL - time.monotonic()
    return max(0, int(left))


def is_rate_limit_error(exc: BaseException) -> bool:
    """Определяет ответ 429 / Too Many Requests / rate limit от FunPay."""
    sc = getattr(exc, "status_code", None)
    if sc is None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            sc = getattr(resp, "status_code", None)
    if sc == 429:
        return True
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(k in msg for k in ("429", "too many requests", "rate limit", "ограничил запросы"))


def _trip_breaker(reason: str = "", base_cooldown: float | None = None) -> int:
    """Открывает breaker с мягкой защитой от одновременной эскалации из нескольких потоков."""
    global _BREAKER_OPEN_UNTIL, _BREAKER_LAST_TRIP_AT, _BREAKER_TRIES
    now_mono = time.monotonic()
    with _BREAKER_LOCK:
        # Если параллельные циклы упали в одну и ту же волну (или пауза уже активна),
        # НЕ накручиваем счётчик попыток и НЕ удваиваем задержку до 2-5 минут.
        if now_mono < _BREAKER_OPEN_UNTIL or (now_mono - _BREAKER_LAST_TRIP_AT) < 12.0:
            rem = max(1, int(_BREAKER_OPEN_UNTIL - now_mono))
            return rem
        _BREAKER_TRIES += 1
        _BREAKER_LAST_TRIP_AT = now_mono
        base = float(base_cooldown) if base_cooldown is not None else _BREAKER_BASE_COOLDOWN
        cooldown = min(
            _BREAKER_MAX_COOLDOWN,
            base * (2 ** (_BREAKER_TRIES - 1)),
        )
        target_until = now_mono + cooldown
        if target_until > _BREAKER_OPEN_UNTIL:
            _BREAKER_OPEN_UNTIL = target_until
        rem = max(1, int(_BREAKER_OPEN_UNTIL - now_mono))
    print(
        f"[FunPay] недоступен ({reason}). Пауза {rem} с "
        f"(попытка #{_BREAKER_TRIES})"
    )
    return rem


def trip_funpay_cooldown(reason: str = "", *, rate_limit: bool = False) -> int:
    """Публично активирует защитную паузу FunPay (при 429 или сетевом сбое)."""
    base = 15.0 if rate_limit else _BREAKER_BASE_COOLDOWN
    return _trip_breaker(reason or ("429 Too Many Requests" if rate_limit else "network error"), base_cooldown=base)


def report_funpay_error(exc: BaseException, reason: str = "") -> tuple[bool, int]:
    """Регистрирует 429 или сетевой сбой в общем circuit breaker. Возвращает (is_429, cooldown_sec)."""
    if is_rate_limit_error(exc):
        rem = _trip_breaker(reason or "429 Too Many Requests", base_cooldown=15.0)
        return True, rem
    if is_network_error(exc):
        rem = _trip_breaker(reason or type(exc).__name__, base_cooldown=_BREAKER_BASE_COOLDOWN)
        return False, rem
    if isinstance(exc, FunPayUnavailable):
        return False, funpay_cooldown_left()
    return False, 0


def _reset_breaker() -> None:
    """FunPay снова отвечает — сбрасываем счётчики."""
    global _BREAKER_OPEN_UNTIL, _BREAKER_LAST_TRIP_AT, _BREAKER_TRIES
    with _BREAKER_LOCK:
        if _BREAKER_TRIES or _BREAKER_OPEN_UNTIL:
            print("[FunPay] соединение восстановлено")
        _BREAKER_OPEN_UNTIL = 0.0
        _BREAKER_LAST_TRIP_AT = 0.0
        _BREAKER_TRIES = 0


def reset_funpay_breaker() -> None:
    _reset_breaker()


def format_fp_error_msg(exc: BaseException, prefix: str = "") -> str:
    """Превращает сырые исключения FunPayAPI/requests (с 429 и заголовками) в понятное сообщение."""
    import re  # noqa: PLC0415

    if is_rate_limit_error(exc):
        msg = "⏳ FunPay временно ограничил запросы (429 Too Many Requests). Подождите 30–60 сек. или включите прокси — кэш лотов уже доступен."
    elif isinstance(exc, FunPayUnavailable):
        rem = funpay_cooldown_left()
        msg = f"⏳ Запросы к FunPay на паузе (~{rem} сек.). Используется кэш."
    elif is_network_error(exc):
        msg = f"🔴 Не удалось связаться с FunPay ({type(exc).__name__}). Проверьте сеть или прокси."
    else:
        raw = re.sub(r"\.\s*Заголовки запроса:.*$", "", str(exc), flags=re.S).strip()
        msg = raw or type(exc).__name__
    return f"{prefix}: {msg}" if prefix else msg


def get_cached_fp_account(golden_key: str, user_agent: str) -> Any | None:
    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        entry = _SESSIONS.get(key)
        if entry is not None:
            ts, acc = entry
            if (now - ts) < _TTL_SECONDS and getattr(acc, "csrf_token", None):
                return acc
    return None


def get_fp_direct_session(golden_key: str, user_agent: str) -> tuple[requests.Session, int | None]:
    """Возвращает тёплую Session или создаёт прямую Session с golden_key без лишнего GET https://funpay.com/."""
    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        cached = _HTTP_SESSIONS.get(key)
        if cached is not None and (now - cached["ts"]) < _TTL_SECONDS:
            return cached["sess"], cached.get("uid")
        cached_acc = _SESSIONS.get(key)
        acc_uid = getattr(cached_acc[1], "id", None) if cached_acc is not None else None

    sess = requests.Session()
    sess.headers.update({"user-agent": user_agent})
    sess.cookies.set("golden_key", golden_key, domain="funpay.com")
    proxies = get_funpay_proxies()
    if proxies:
        sess.proxies.update(proxies)
    return sess, int(acc_uid) if acc_uid else None


def is_network_error(exc: BaseException) -> bool:
    """Сетевые ошибки (funpay.com недоступен) — не повод ретраить авторизацию."""
    return isinstance(
        exc,
        (
            requests.exceptions.ConnectTimeout,
            requests.exceptions.ReadTimeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.ProxyError,
            requests.exceptions.SSLError,
        ),
    )


def normalize_proxy_url(raw: str) -> str:
    """Приводит адрес прокси к виду, понятному requests/httpx.

    Принимает: host:port:user:pass, user:pass@host:port, https://..., socks5://...
    """
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://", "socks5://", "socks4://")):
        # https:// -> http:// : прокси работает через CONNECT-туннель
        if s.startswith("https://"):
            return "http://" + s[len("https://"):]
        return s
    # Формат host:port:login:password (частый у провайдеров)
    parts = s.split(":")
    if len(parts) == 4 and parts[1].isdigit():
        host, port, user, pwd = parts
        return f"http://{user}:{pwd}@{host}:{port}"
    # Формат host:port
    if len(parts) == 2 and parts[1].isdigit():
        return f"http://{s}"
    return f"http://{s}"


def set_runtime_funpay_proxy(url: str, *, enabled: bool | None = None) -> None:
    """Устанавливает или отключает прокси из настроек приложения (БД) без перезапуска воркера."""
    global _RUNTIME_PROXY, _RUNTIME_PROXY_DISABLED, _PROXY_EPOCH
    clean = (url or "").strip()
    is_enabled = bool(clean) if enabled is None else bool(enabled)
    with _BREAKER_LOCK:
        _RUNTIME_PROXY = clean if is_enabled else ""
        _RUNTIME_PROXY_DISABLED = not is_enabled
        _PROXY_EPOCH += 1
    with _LOCK:
        _SESSIONS.clear()
        _HTTP_SESSIONS.clear()
    _reset_breaker()
    state_label = _RUNTIME_PROXY or ("отключён пользователем" if _RUNTIME_PROXY_DISABLED else "не задан")
    print(f"[FunPay] прокси из настроек приложения: {state_label}")


def get_proxy_epoch() -> int:
    return _PROXY_EPOCH


def is_runtime_proxy_disabled() -> bool:
    return _RUNTIME_PROXY_DISABLED


def get_runtime_funpay_proxy() -> str:
    """Текущий прокси из настроек приложения (для отображения в UI)."""
    return _RUNTIME_PROXY


def get_funpay_proxies() -> dict[str, str] | None:
    """Прокси для запросов к FunPay.

    Приоритет: явное отключение в UI -> прокси из UI (БД) -> FUNPAY_PROXY из .env.
    Возвращает None при прямом подключении.
    """
    if _RUNTIME_PROXY_DISABLED:
        return None
    raw = _RUNTIME_PROXY.strip()
    if not raw:
        try:
            from app.config import settings  # noqa: PLC0415

            raw = str(getattr(settings, "funpay_proxy", "") or "").strip()
        except Exception:
            pass
    if not raw:
        raw = os.environ.get("FUNPAY_PROXY", "").strip()
    if not raw:
        return None
    url = normalize_proxy_url(raw)
    return {"http": url, "https": url}


def get_fp_account(golden_key: str, user_agent: str, force_refresh: bool = False) -> Any:
    from FunPayAPI import Account  # noqa: PLC0415

    if not funpay_available() and not force_refresh:
        raise FunPayUnavailable(
            f"funpay.com недоступен, повтор через {funpay_cooldown_left()} с"
        )

    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        if not force_refresh:
            entry = _SESSIONS.get(key)
            if entry is not None:
                ts, acc = entry
                if (now - ts) < _TTL_SECONDS and getattr(acc, "csrf_token", None):
                    return acc

        # Короткий таймаут и прокси: FunPayAPI принимает proxy в конструкторе
        # и прокидывает в requests (requests.get(..., proxies=self.proxy)).
        acc = Account(
            golden_key,
            user_agent=user_agent,
            proxy=get_funpay_proxies(),
        )
        try:
            # В части версий FunPayAPI значение из конструктора не применяется
            acc.requests_timeout = 15
        except Exception:
            pass
        try:
            acc.get()
        except Exception as exc:
            report_funpay_error(exc)
            raise
        _reset_breaker()
        _SESSIONS[key] = (now, acc)
        return acc


def invalidate_fp_account(golden_key: str, user_agent: str) -> None:
    with _LOCK:
        _SESSIONS.pop((golden_key, user_agent), None)
        _HTTP_SESSIONS.pop((golden_key, user_agent), None)


def get_fp_http_session(
    golden_key: str, user_agent: str, force_refresh: bool = False
) -> tuple[requests.Session, str, int | None, str]:
    """
    Возвращает (requests.Session, csrf_token, user_id, username) со всеми реальными cookie FunPay
    (включая golden_seal и PHPSESSID, которые теряются в старом FunPayAPI.method).
    """
    if not funpay_available() and not force_refresh:
        raise FunPayUnavailable(
            f"funpay.com недоступен, повтор через {funpay_cooldown_left()} с"
        )

    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        cached = _HTTP_SESSIONS.get(key)
        if not force_refresh and cached is not None and (now - cached["ts"]) < _TTL_SECONDS:
            return cached["sess"], cached["csrf"], cached["uid"], cached["username"]

        sess = requests.Session()
        sess.headers.update({"user-agent": user_agent})
        sess.cookies.set("golden_key", golden_key, domain="funpay.com")
        proxies = get_funpay_proxies()
        if proxies:
            sess.proxies.update(proxies)
        try:
            resp = sess.get("https://funpay.com/", timeout=15)
            resp.raise_for_status()
        except Exception as exc:
            report_funpay_error(exc)
            raise
        _reset_breaker()
        soup = BeautifulSoup(resp.text, "html.parser")
        body = soup.find("body")
        app_data_raw = body.get("data-app-data") if body else None
        csrf_token = ""
        uid = None
        if app_data_raw:
            try:
                app_data = json.loads(app_data_raw)
                csrf_token = str(app_data.get("csrf-token") or "")
                uid = app_data.get("userId")
            except Exception:
                pass
        if not uid:
            raise ValueError("Не удалось авторизоваться в FunPay (проверьте golden_key)")
        name_el = soup.find("div", {"class": "user-link-name"})
        username = name_el.get_text(" ", strip=True) if name_el else ""
        _HTTP_SESSIONS[key] = {
            "ts": now,
            "sess": sess,
            "csrf": csrf_token,
            "uid": int(uid),
            "username": username,
        }
        return sess, csrf_token, int(uid), username

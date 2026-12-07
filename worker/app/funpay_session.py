"""Thread-safe cached FunPay session pool preserving all cookies (golden_key, PHPSESSID, golden_seal)."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import requests
from bs4 import BeautifulSoup

_LOCK = threading.Lock()
_SESSIONS: dict[tuple[str, str], tuple[float, Any]] = {}
_HTTP_SESSIONS: dict[tuple[str, str], dict[str, Any]] = {}
_TTL_SECONDS = 600.0


def get_fp_account(golden_key: str, user_agent: str, force_refresh: bool = False) -> Any:
    from FunPayAPI import Account  # noqa: PLC0415

    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        if not force_refresh:
            entry = _SESSIONS.get(key)
            if entry is not None:
                ts, acc = entry
                if (now - ts) < _TTL_SECONDS and getattr(acc, "csrf_token", None):
                    return acc

        acc = Account(golden_key, user_agent=user_agent)
        acc.get()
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
    key = (golden_key, user_agent)
    now = time.monotonic()
    with _LOCK:
        cached = _HTTP_SESSIONS.get(key)
        if not force_refresh and cached is not None and (now - cached["ts"]) < _TTL_SECONDS:
            return cached["sess"], cached["csrf"], cached["uid"], cached["username"]

        sess = requests.Session()
        sess.headers.update({"user-agent": user_agent})
        sess.cookies.set("golden_key", golden_key, domain="funpay.com")
        resp = sess.get("https://funpay.com/", timeout=20)
        resp.raise_for_status()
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

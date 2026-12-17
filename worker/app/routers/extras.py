"""Endpoints for Proxies, VPS Encrypted Transfer (Backup/Restore), and Telegram Notifications."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session_factory, get_db
from app.models import AutoDeliveryRule, AutoReplyRule, FunPayAccount, Setting
from app.security import require_worker_auth

router = APIRouter(
    prefix="/api",
    tags=["extras"],
    dependencies=[Depends(require_worker_auth)],
)

PROXIES_KEY = "proxies_json"
TG_CONFIG_KEY = "tg_notify_config"
FUNPAY_PROXY_KEY = "funpay_proxy"


async def _get_setting_json(db: AsyncSession, key: str, default):
    row = await db.get(Setting, key)
    if row is None or not row.value:
        return default
    try:
        return json.loads(row.value)
    except Exception:
        return default


async def _set_setting_json(db: AsyncSession, key: str, value) -> None:
    raw = json.dumps(value, ensure_ascii=False)
    row = await db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=raw))
    else:
        row.value = raw
    await db.commit()


# =============================================================================
# 1. PROXIES
# =============================================================================
def _normalize_proxy(raw: str) -> tuple[str, str]:
    s = raw.strip()
    proto = "HTTP"
    if "://" in s:
        scheme = s.split("://", 1)[0].upper()
        proto = scheme if scheme in ("HTTP", "HTTPS", "SOCKS5", "SOCKS4") else "HTTP"
        return s, proto
    parts = s.split(":")
    if len(parts) == 4:
        ip, port, user, pwd = parts
        return f"http://{user}:{pwd}@{ip}:{port}", "HTTP"
    return f"http://{s}", "HTTP"


class ProxyAddRequest(BaseModel):
    address: str


class ProxyImportRequest(BaseModel):
    text: str


@router.get("/proxies")
async def list_proxies(db: AsyncSession = Depends(get_db)) -> list[dict]:
    return await _get_setting_json(db, PROXIES_KEY, [])


@router.post("/proxies")
async def add_proxy(body: ProxyAddRequest, db: AsyncSession = Depends(get_db)) -> dict:
    raw = body.address.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Пустой адрес прокси")
    url, proto = _normalize_proxy(raw)
    items = await _get_setting_json(db, PROXIES_KEY, [])
    item = {
        "id": uuid.uuid4().hex[:10],
        "address": raw,
        "url": url,
        "protocol": proto,
        "latency_ms": None,
        "status": "unchecked",
        "account": "",
    }
    items.append(item)
    await _set_setting_json(db, PROXIES_KEY, items)
    return item


@router.post("/proxies/import")
async def import_proxies(body: ProxyImportRequest, db: AsyncSession = Depends(get_db)) -> list[dict]:
    lines = [ln.strip() for ln in body.text.splitlines() if ln.strip()]
    items = await _get_setting_json(db, PROXIES_KEY, [])
    existing_addrs = {i.get("address") for i in items}
    for ln in lines:
        if ln in existing_addrs:
            continue
        url, proto = _normalize_proxy(ln)
        items.append(
            {
                "id": uuid.uuid4().hex[:10],
                "address": ln,
                "url": url,
                "protocol": proto,
                "latency_ms": None,
                "status": "unchecked",
                "account": "",
            }
        )
        existing_addrs.add(ln)
    await _set_setting_json(db, PROXIES_KEY, items)
    return items


async def _probe_single_proxy(item: dict) -> dict:
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(proxy=item["url"], timeout=6.0) as client:
            r = await client.get("https://funpay.com/")
            ok = r.status_code < 500
            ms = int((time.perf_counter() - t0) * 1000)
            return {**item, "status": "ok" if ok else "error", "latency_ms": ms}
    except Exception:
        return {**item, "status": "error", "latency_ms": None}


@router.post("/proxies/check-all")
async def check_all_proxies(db: AsyncSession = Depends(get_db)) -> list[dict]:
    items = await _get_setting_json(db, PROXIES_KEY, [])
    if not items:
        return []
    checked = await asyncio.gather(*[_probe_single_proxy(i) for i in items])
    await _set_setting_json(db, PROXIES_KEY, list(checked))
    return list(checked)


@router.delete("/proxies/{proxy_id}")
async def delete_proxy(proxy_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    items = await _get_setting_json(db, PROXIES_KEY, [])
    filtered = [i for i in items if i.get("id") != proxy_id]
    await _set_setting_json(db, PROXIES_KEY, filtered)
    return {"status": "deleted"}


# =============================================================================
# 1b. ПРОКСИ ДЛЯ FUNPAY (пользовательские настройки в приложении)
# =============================================================================
class FunpayProxyRequest(BaseModel):
    address: str = ""  # пустая строка = отключить прокси


class FunpayProxyToggleRequest(BaseModel):
    enabled: bool
    address: str = ""


async def _probe_funpay_proxy(url: str) -> dict:
    """Проверяет прокси: доступность FunPay, внешний IP и страну."""
    from app.funpay_session import normalize_proxy_url  # noqa: PLC0415

    result: dict = {
        "url": url,
        "ok": False,
        "funpay_ok": False,
        "ip": "",
        "country": "",
        "city": "",
        "org": "",
        "latency_ms": None,
        "error": "",
        "warnings": [],
    }
    if not url:
        result["error"] = "Адрес прокси не задан"
        return result

    normalized = normalize_proxy_url(url)
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(proxy=normalized, timeout=20.0) as client:
            # 1. FunPay — главный критерий
            r = await client.get(
                "https://funpay.com/",
                headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ru-RU,ru;q=0.9"},
            )
            result["funpay_ok"] = r.status_code == 200
            result["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                result["error"] = f"FunPay вернул HTTP {r.status_code}"

            # 2. IP и гео
            try:
                geo = await client.get("https://ipinfo.io/json", timeout=15.0)
                info = geo.json()
                result["ip"] = str(info.get("ip") or "")
                result["country"] = str(info.get("country") or "").upper()
                result["city"] = str(info.get("city") or "")
                result["org"] = str(info.get("org") or "")
            except Exception:
                pass
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"[:200]
        return result

    result["ok"] = bool(result["funpay_ok"])

    # Подсказки по качеству прокси
    country = result["country"]
    if not country:
        result["warnings"].append("Не удалось определить страну — проверьте вручную")
    elif country != "RU":
        result["warnings"].append(
            f"Страна {country}, а рекомендуется Россия: у FunPay российская аудитория, "
            "иностранный IP вызывает подозрения"
        )
    org = (result["org"] or "").lower()
    dc_markers = ("hosting", "datacenter", "data center", "server", "cloud", "vps", "llc selectel",
                  "timeweb", "aeza", "hetzner", "ovh", "digitalocean", "amazon", "google")
    if any(m in org for m in dc_markers):
        result["warnings"].append(
            "Похоже на датацентровый прокси — FunPay может блокировать такие IP. "
            "Лучше резидентный (residential)"
        )
    return result


def _has_env_funpay_proxy() -> bool:
    try:
        from app.config import settings  # noqa: PLC0415

        if str(getattr(settings, "funpay_proxy", "") or "").strip():
            return True
    except Exception:
        pass
    return bool(os.environ.get("FUNPAY_PROXY", "").strip())


@router.get("/funpay-proxy")
async def get_funpay_proxy(db: AsyncSession = Depends(get_db)) -> dict:
    """Текущая настройка прокси для FunPay + информация о статусе."""
    from app.funpay_session import (  # noqa: PLC0415
        funpay_available,
        funpay_cooldown_left,
        get_funpay_proxies,
    )

    saved = await _get_setting_json(db, FUNPAY_PROXY_KEY, {})
    if not isinstance(saved, dict):
        saved = {}
    address = str(saved.get("address") or "")
    saved_enabled = saved.get("enabled")
    active = get_funpay_proxies()
    has_env = _has_env_funpay_proxy()
    if saved_enabled is False:
        enabled = False
    else:
        enabled = bool(active) or (bool(address) and saved_enabled is not False)
    return {
        "address": address,
        "enabled": enabled,
        "has_saved": bool(address) or has_env,
        "source": "settings" if address else ("env" if (active or has_env) else "none"),
        "active_url": (active or {}).get("https", "") if active else "",
        "funpay_available": funpay_available(),
        "retry_in_sec": funpay_cooldown_left(),
        "last_check": saved.get("last_check") or {},
    }


@router.put("/funpay-proxy")
async def update_funpay_proxy(
    body: FunpayProxyRequest, db: AsyncSession = Depends(get_db)
) -> dict:
    """Сохранить или отключить прокси для FunPay (без перезапуска воркера)."""
    from app.funpay_session import (  # noqa: PLC0415
        normalize_proxy_url,
        set_runtime_funpay_proxy,
    )

    address = (body.address or "").strip()

    if not address:
        # Полная очистка / отключение
        await _set_setting_json(db, FUNPAY_PROXY_KEY, {})
        set_runtime_funpay_proxy("", enabled=False)
        return {"ok": True, "enabled": False, "address": "", "check": {}}

    check = await _probe_funpay_proxy(address)
    if not check["ok"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Прокси не работает: {check['error'] or 'FunPay недоступен через него'}. "
                "Проверьте адрес, логин и пароль."
            ),
        )

    url = normalize_proxy_url(address)
    await _set_setting_json(
        db, FUNPAY_PROXY_KEY, {"address": address, "url": url, "enabled": True, "last_check": check}
    )
    set_runtime_funpay_proxy(url, enabled=True)
    return {"ok": True, "enabled": True, "address": address, "active_url": url, "check": check}


@router.post("/funpay-proxy/test")
async def test_funpay_proxy(body: FunpayProxyRequest) -> dict:
    """Проверить прокси без сохранения — для кнопки «Проверить» в UI."""
    return await _probe_funpay_proxy((body.address or "").strip())


@router.post("/funpay-proxy/disable")
async def disable_funpay_proxy(db: AsyncSession = Depends(get_db)) -> dict:
    """Выключить прокси без удаления сохранённого адреса (можно снова включить в 1 клик)."""
    from app.funpay_session import set_runtime_funpay_proxy  # noqa: PLC0415

    saved = await _get_setting_json(db, FUNPAY_PROXY_KEY, {})
    if not isinstance(saved, dict):
        saved = {}
    addr = str(saved.get("address") or "")
    await _set_setting_json(
        db,
        FUNPAY_PROXY_KEY,
        {
            "address": addr,
            "url": str(saved.get("url") or ""),
            "enabled": False,
            "last_check": saved.get("last_check") or {},
        },
    )
    set_runtime_funpay_proxy("", enabled=False)
    return {"ok": True, "enabled": False, "address": addr}


@router.post("/funpay-proxy/toggle")
async def toggle_funpay_proxy(
    body: FunpayProxyToggleRequest, db: AsyncSession = Depends(get_db)
) -> dict:
    """Включить или выключить прокси для FunPay без удаления сохранённого адреса."""
    from app.funpay_session import (  # noqa: PLC0415
        normalize_proxy_url,
        set_runtime_funpay_proxy,
    )

    if not body.enabled:
        return await disable_funpay_proxy(db)

    saved = await _get_setting_json(db, FUNPAY_PROXY_KEY, {})
    if not isinstance(saved, dict):
        saved = {}
    addr = (body.address or "").strip() or str(saved.get("address") or "").strip()
    if not addr:
        if _has_env_funpay_proxy():
            await _set_setting_json(db, FUNPAY_PROXY_KEY, {"enabled": True})
            set_runtime_funpay_proxy("", enabled=True)
            return {"ok": True, "enabled": True, "address": "", "source": "env", "check": {}}
        raise HTTPException(status_code=400, detail="Сначала введите адрес прокси")

    check = await _probe_funpay_proxy(addr)
    if not check["ok"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Прокси не работает: {check['error'] or 'FunPay недоступен через него'}. "
                "Проверьте адрес, логин и пароль."
            ),
        )
    url = normalize_proxy_url(addr)
    await _set_setting_json(
        db, FUNPAY_PROXY_KEY, {"address": addr, "url": url, "enabled": True, "last_check": check}
    )
    set_runtime_funpay_proxy(url, enabled=True)
    return {"ok": True, "enabled": True, "address": addr, "active_url": url, "check": check}


@router.delete("/funpay-proxy")
async def clear_funpay_proxy(db: AsyncSession = Depends(get_db)) -> dict:
    """Полностью удалить сохранённый прокси для FunPay."""
    from app.funpay_session import set_runtime_funpay_proxy  # noqa: PLC0415

    await _set_setting_json(db, FUNPAY_PROXY_KEY, {})
    set_runtime_funpay_proxy("", enabled=False)
    return {"ok": True, "enabled": False, "address": ""}


# =============================================================================
# 2. VPS TRANSFER (ENCRYPTED BACKUP / RESTORE)
# =============================================================================
def _derive_keys(password: str, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000, dklen=64)
    return dk[:32], dk[32:]


def _xor_stream(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        take = min(32, len(data) - pos)
        for i in range(take):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += take
        counter += 1
    return bytes(out)


class TransferExportRequest(BaseModel):
    sections: list[str]
    password: str


class TransferImportRequest(BaseModel):
    blob: str
    password: str


@router.post("/transfer/export")
async def export_vps_backup(
    body: TransferExportRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Пароль должен содержать минимум 8 символов")

    payload: dict = {"version": 1, "exported_at": datetime.now(timezone.utc).isoformat()}
    secs = set(body.sections)

    if "accounts" in secs:
        accs = (await db.execute(select(FunPayAccount))).scalars().all()
        payload["accounts"] = [
            {"golden_key": a.golden_key, "user_agent": a.user_agent, "funpay_username": a.funpay_username}
            for a in accs
        ]
    if "proxies" in secs:
        payload["proxies"] = await _get_setting_json(db, PROXIES_KEY, [])
    if "autodelivery" in secs:
        rules = (await db.execute(select(AutoDeliveryRule))).scalars().all()
        payload["autodelivery"] = [
            {"lot_keyword": r.lot_keyword, "delivery_text": r.delivery_text, "is_active": r.is_active}
            for r in rules
        ]
    if "templates" in secs:
        replies = (await db.execute(select(AutoReplyRule))).scalars().all()
        payload["autoreply"] = [
            {"keyword": r.keyword, "response_text": r.response_text, "is_active": r.is_active}
            for r in replies
        ]
    if "telegram" in secs:
        payload["telegram"] = await _get_setting_json(db, TG_CONFIG_KEY, {})
    if "plugins" in secs:
        auto_bump = await db.get(Setting, "auto_bump")
        payload["settings"] = {"auto_bump": auto_bump.value if auto_bump else "false"}

    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    enc_key, mac_key = _derive_keys(body.password, salt)
    cipher = _xor_stream(raw, enc_key, nonce)
    tag = hmac.new(mac_key, salt + nonce + cipher, hashlib.sha256).digest()
    blob = base64.b64encode(salt + nonce + tag + cipher).decode("ascii")
    return {
        "filename": f"target-vps-backup-{datetime.now().strftime('%Y%m%d-%H%M')}.ftbackup",
        "blob": blob,
    }


@router.post("/transfer/import")
async def import_vps_backup(
    body: TransferImportRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        raw_bytes = base64.b64decode(body.blob.strip())
        salt, nonce, tag, cipher = raw_bytes[:16], raw_bytes[16:32], raw_bytes[32:64], raw_bytes[64:]
        enc_key, mac_key = _derive_keys(body.password, salt)
        expected = hmac.new(mac_key, salt + nonce + cipher, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("Неверный пароль или повреждённый файл")
        data = json.loads(_xor_stream(cipher, enc_key, nonce).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Ошибка расшифровки: {exc}") from exc

    restored: list[str] = []
    if "proxies" in data:
        await _set_setting_json(db, PROXIES_KEY, data["proxies"])
        restored.append("Прокси")
    if "telegram" in data:
        await _set_setting_json(db, TG_CONFIG_KEY, data["telegram"])
        restored.append("Telegram")
    if "autodelivery" in data:
        for r in data["autodelivery"]:
            db.add(AutoDeliveryRule(**r))
        await db.commit()
        restored.append("Автовыдача")
    if "autoreply" in data:
        for r in data["autoreply"]:
            db.add(AutoReplyRule(**r))
        await db.commit()
        restored.append("Автоответы")
    if "accounts" in data and data["accounts"]:
        acc_data = data["accounts"][0]
        existing = (
            await db.execute(select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key))
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                FunPayAccount(
                    worker_key=settings.worker_key,
                    golden_key=acc_data["golden_key"],
                    user_agent=acc_data.get("user_agent", ""),
                    funpay_username=acc_data.get("funpay_username", ""),
                    is_active=True,
                )
            )
        else:
            existing.golden_key = acc_data["golden_key"]
            existing.is_active = True
        await db.commit()
        restored.append("Аккаунты FunPay")

    return {"status": "restored", "sections": restored}


# =============================================================================
# 3. TELEGRAM NOTIFICATIONS
# =============================================================================
DEFAULT_TG_CONFIG = {
    "enabled": False,
    "bot_token": "",
    "chat_id": "",
    "proxy_url": "",
    "notify_general": True,
    "notify_messages": True,
    "notify_orders": True,
    "notify_order_status": True,
    "notify_reviews": True,
    "notify_key_errors": False,
    "call_seller_enabled": True,
    "call_seller_template": "{buyer} вызывает продавца в чате FunPay.",
    "quiet_enabled": False,
    "quiet_start": "23",
    "quiet_end": "8",
    "smart_filter": False,
    "bad_reviews_always": True,
    "protect_mode": "none",  # none | password | whitelist
    "protect_password": "",
    "whitelist_ids": [],
}


async def _check_tg_bot(cfg: dict) -> dict:
    tok = (cfg.get("bot_token") or "").strip()
    cid = (cfg.get("chat_id") or "").strip()
    state = {
        "token_valid": False,
        "bot_username": "",
        "recipient_set": bool(cid),
        "bot_running": False,
        "error": "",
    }
    if not tok:
        return state
    try:
        proxy = (cfg.get("proxy_url") or "").strip() or None
        async with httpx.AsyncClient(proxy=proxy, timeout=6.0) as client:
            r = await client.get(f"https://api.telegram.org/bot{tok}/getMe")
            j = r.json()
            if j.get("ok"):
                state["token_valid"] = True
                state["bot_username"] = j["result"].get("username", "")
                state["bot_running"] = bool(cfg.get("enabled") and cid)
            else:
                state["error"] = j.get("description", "Токен не принят Telegram")
    except Exception as exc:
        state["error"] = str(exc)
    return state


@router.get("/telegram-notify")
async def get_tg_notify(db: AsyncSession = Depends(get_db)) -> dict:
    saved = await _get_setting_json(db, TG_CONFIG_KEY, {})
    cfg = {**DEFAULT_TG_CONFIG, **saved}
    status_info = await _check_tg_bot(cfg)
    return {"config": cfg, "status": status_info}


@router.put("/telegram-notify")
async def update_tg_notify(body: dict, db: AsyncSession = Depends(get_db)) -> dict:
    saved = await _get_setting_json(db, TG_CONFIG_KEY, {})
    cfg = {**DEFAULT_TG_CONFIG, **saved, **body}
    await _set_setting_json(db, TG_CONFIG_KEY, cfg)
    status_info = await _check_tg_bot(cfg)
    return {"config": cfg, "status": status_info}


@router.post("/telegram-notify/test")
async def test_tg_notify(db: AsyncSession = Depends(get_db)) -> dict:
    saved = await _get_setting_json(db, TG_CONFIG_KEY, {})
    cfg = {**DEFAULT_TG_CONFIG, **saved}
    tok = (cfg.get("bot_token") or "").strip()
    cid = (cfg.get("chat_id") or "").strip()
    if not tok or not cid:
        raise HTTPException(status_code=400, detail="Сначала укажите и сохраните Токен бота и ID получателя")
    proxy = (cfg.get("proxy_url") or "").strip() or None
    async with httpx.AsyncClient(proxy=proxy, timeout=8.0) as client:
        r = await client.post(
            f"https://api.telegram.org/bot{tok}/sendMessage",
            json={
                "chat_id": cid,
                "text": "Тест уведомлений Target: всё работает.\n\nВведите /help для списка команд управления.",
            },
        )
        j = r.json()
        if not j.get("ok"):
            raise HTTPException(status_code=400, detail=j.get("description", "Ошибка Telegram API"))
    return {"status": "sent"}


@router.get("/logs")
async def fetch_system_logs(
    category: str | None = None,
    level: str | None = None,
    limit: int = 300,
) -> list[dict]:
    from app.sockets import get_logs  # noqa: PLC0415

    return get_logs(category=category, level=level, limit=limit)


@router.delete("/logs")
async def clear_system_logs() -> dict:
    from app.sockets import clear_logs  # noqa: PLC0415

    clear_logs()
    return {"ok": True}


async def send_tg_event(event_type: str, text: str, reply_markup: dict | None = None) -> None:
    """Отправляет уведомление в Telegram-бота из настроек, учитывая фильтры и тихие часы."""
    try:
        async with async_session_factory() as db:
            saved = await _get_setting_json(db, TG_CONFIG_KEY, {})
        cfg = {**DEFAULT_TG_CONFIG, **saved}
        if not cfg.get("enabled"):
            return
        tok = (cfg.get("bot_token") or "").strip()
        cid = (cfg.get("chat_id") or "").strip()
        if not tok or not cid:
            return

        if event_type != "call_seller":
            if not cfg.get("notify_general", True):
                return
            if event_type == "message" and not cfg.get("notify_messages", True):
                return
            if event_type == "order" and not cfg.get("notify_orders", True):
                return
            if event_type == "key_error" and not cfg.get("notify_key_errors", False):
                return
            if cfg.get("quiet_enabled"):
                h = datetime.now().hour
                f = int(cfg.get("quiet_start") or 23)
                t = int(cfg.get("quiet_end") or 8)
                in_quiet = (h >= f or h < t) if f > t else (f <= h < t)
                if in_quiet:
                    return

        proxy = (cfg.get("proxy_url") or "").strip() or None
        payload: dict = {"chat_id": cid, "text": text}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        async with httpx.AsyncClient(proxy=proxy, timeout=6.0) as client:
            await client.post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                json=payload,
            )
    except Exception as exc:
        try:
            from app.sockets import emit_log  # noqa: PLC0415

            await emit_log("warn", f"Telegram: сбой отправки уведомления ({exc})", plugin="Telegram", category="services", dedupe_sec=120)
        except Exception:
            pass

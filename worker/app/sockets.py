from collections import deque
from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

import socketio
from jwt.exceptions import InvalidTokenError

from app.security import decode_access_token, verify_worker_key

sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins="*",
)

_LOGS_PATH = Path(__file__).resolve().parent.parent / "data" / "system_logs.json"
_LOG_BUFFER: deque[dict[str, Any]] = deque(maxlen=400)
_BUFFER_LOADED = False
_DEDUPE_CACHE: dict[tuple[str, str, str], float] = {}

_PLUGIN_HINTS = ("autorobux", "cardinal", "autoraise", "autodelivery", "autoreply", "plugin", "плагин")


def _ensure_loaded() -> None:
    global _BUFFER_LOADED
    if _BUFFER_LOADED:
        return
    _BUFFER_LOADED = True
    try:
        if _LOGS_PATH.is_file():
            raw = json.loads(_LOGS_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(raw, list):
                for item in raw[-400:]:
                    if isinstance(item, dict) and item.get("message"):
                        _LOG_BUFFER.append(item)
    except Exception:
        pass


def _persist_logs() -> None:
    try:
        _LOGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOGS_PATH.write_text(
            json.dumps(list(_LOG_BUFFER), ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def _resolve_category(plugin: str | None, category: str | None) -> str:
    if category in ("plugins", "services"):
        return category
    low = (plugin or "").lower()
    if any(h in low for h in _PLUGIN_HINTS):
        return "plugins"
    return "services"


async def emit_log(
    level: str,
    message: str,
    plugin: str | None = None,
    category: str | None = None,
    account: str | None = None,
    dedupe_sec: float | None = None,
) -> None:
    _ensure_loaded()
    lvl_raw = str(level or "info").lower()
    lvl = "warn" if lvl_raw in ("warn", "warning") else ("error" if lvl_raw in ("error", "err") else "info")
    plugin_label = str(plugin or "Worker")
    msg = str(message or "").strip()
    if not msg:
        return

    now = time.time()
    eff_dedupe = (60.0 if lvl in ("warn", "error") else 3.0) if dedupe_sec is None else float(dedupe_sec)
    if eff_dedupe > 0:
        dkey = (plugin_label, lvl, msg)
        prev = _DEDUPE_CACHE.get(dkey, 0.0)
        if now - prev < eff_dedupe:
            return
        _DEDUPE_CACHE[dkey] = now
        if len(_DEDUPE_CACHE) > 500:
            cutoff = now - 600.0
            for k in [k for k, ts in _DEDUPE_CACHE.items() if ts < cutoff]:
                _DEDUPE_CACHE.pop(k, None)

    entry: dict[str, Any] = {
        "id": f"{int(now * 1000)}-{uuid4().hex[:6]}",
        "ts": round(now, 3),
        "timestamp": datetime.now().strftime("%d.%m %H:%M:%S"),
        "level": lvl,
        "plugin": plugin_label,
        "category": _resolve_category(plugin_label, category),
        "account": str(account or ""),
        "message": msg,
    }
    _LOG_BUFFER.append(entry)
    _persist_logs()
    await sio.emit("log", entry)


def get_logs(
    category: str | None = None,
    level: str | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    _ensure_loaded()
    items = list(_LOG_BUFFER)
    if category in ("plugins", "services"):
        items = [x for x in items if x.get("category") == category]
    if level in ("info", "warn", "error"):
        items = [x for x in items if x.get("level") == level]
    return items[-max(1, min(limit, 400)):]


def clear_logs() -> None:
    _ensure_loaded()
    _LOG_BUFFER.clear()
    _DEDUPE_CACHE.clear()
    _persist_logs()


@sio.event
async def connect(sid: str, environ: dict, auth: dict | None) -> None:
    token = (auth or {}).get("token")
    if not token:
        raise socketio.exceptions.ConnectionRefusedError("Missing token")

    if verify_worker_key(token):
        await sio.save_session(sid, {"sub": "worker_key"})
        return

    try:
        payload = decode_access_token(token)
    except InvalidTokenError as exc:
        raise socketio.exceptions.ConnectionRefusedError("Invalid token") from exc

    await sio.save_session(sid, {"sub": payload.get("sub")})


@sio.event
async def disconnect(sid: str) -> None:
    pass

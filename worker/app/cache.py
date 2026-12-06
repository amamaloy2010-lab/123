"""In-memory snapshot cache for instant FunPay API responses."""

from __future__ import annotations

import time
from typing import Any

_STORE: dict[str, tuple[float, Any]] = {}


def set_cache(key: str, value: Any) -> None:
    _STORE[key] = (time.monotonic(), value)


def get_cache(key: str, max_age_seconds: float = 120.0) -> Any | None:
    entry = _STORE.get(key)
    if entry is None:
        return None
    ts, value = entry
    if (time.monotonic() - ts) > max_age_seconds:
        return None
    return value


def clear_cache(key: str | None = None) -> None:
    if key is None:
        _STORE.clear()
    else:
        _STORE.pop(key, None)

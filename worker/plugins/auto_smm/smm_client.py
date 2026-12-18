"""SMM Panel API v2 client & order/link parsing helpers for AutoSMM."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import requests

URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)


def normalize_api_url(raw: str) -> str:
    url = str(raw or "").strip().rstrip("&?")
    return url


def extract_links(text: str) -> list[str]:
    if not isinstance(text, str) or not text.strip():
        return []
    out: list[str] = []
    for m in URL_RE.findall(text):
        cleaned = m.rstrip(".,;:!?)")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def is_funpay_link(url: str) -> bool:
    return "funpay.com" in str(url or "").lower()


def is_tg_private_link(url: str) -> bool:
    low = str(url or "").lower()
    if "t.me/" not in low and "telegram.me/" not in low:
        return False
    return "/c/" in low or "/+" in low or "joinchat/" in low


def parse_smm_description_tags(text: str) -> tuple[str | None, int | None, int]:
    """Извлекает (api_slot, service_id, multiplier) из описания лота или заказа FunPay.

    Поддерживает формат оригинала AutoSmm (`ID: 365`, `ID2: 120`, `#Quan: 10`),
    а также `#SMM: 365` / `#ID: 365` / `#ID2: 120`.
    """
    raw = str(text or "")
    api_slot: str | None = None
    service_id: int | None = None
    quan = 1

    m_id2 = re.search(r"(?:^|[\s,;(\[])#?id2\s*[:=]\s*(\d+)\b", raw, re.IGNORECASE | re.MULTILINE)
    if m_id2:
        api_slot = "api2"
        service_id = int(m_id2.group(1))
    else:
        m_id1 = re.search(r"(?:^|[\s,;(\[])(?:#?smm|#?id)\s*[:=]\s*(\d+)\b", raw, re.IGNORECASE | re.MULTILINE)
        if m_id1:
            api_slot = "api1"
            service_id = int(m_id1.group(1))

    m_q = re.search(r"#?quan\s*[:=]\s*(\d+)", raw, re.IGNORECASE)
    if m_q:
        try:
            q_val = int(m_q.group(1))
            if q_val >= 1:
                quan = q_val
        except ValueError:
            pass

    return api_slot, service_id, max(1, quan)


def clean_order_desc(desc: str) -> tuple[str, int]:
    raw = str(desc or "").strip()
    amount = 1
    m = re.search(r",\s*(\d+)\s*шт\.?(?=\s*(?:,|$))", raw, re.IGNORECASE)
    if m:
        amount = max(1, int(m.group(1)))
        raw = (raw[: m.start()] + raw[m.end() :]).strip()
        raw = re.sub(r"\s*,\s*,+", ",", raw).strip(" ,")
    return raw, amount


def parse_balance_value(raw: Any) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw or "").replace(",", ".").replace("\xa0", "").replace(" ", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        raise ValueError(f"Некорректный формат баланса: {raw}")
    return float(m.group(0))


def is_noise_message(msg: str, bot_name: str = "") -> bool:
    low = str(msg or "").strip().lower()
    if not low:
        return True
    if bot_name and low == bot_name.strip().lower():
        return True
    # Команды покупателя (например "!рефилл заказ #ABC") никогда не считаем шумом
    if low.startswith(("!", "#")) and any(k in low for k in ("рефилл", "refill", "статус", "инфо", "status", "заказ", "order")):
        return False
    noise = (
        "оплатил заказ",
        "вернул деньги",
        "подтвердил успешное выполнение",
        "не забудьте потом нажать",
        "оставил отзыв",
        "ссылка получена!",
        "что дальше?",
        "ваш заказ создан и отправлен smm",
        "создан и отправлен в работу!",
        "спасибо за ваш заказ #",
        "полностью выполнен!",
        "отменён smm-панелью.",
        "запрос на рефилл отправлен!",
        "отправьте ссылку на ваш",
        "пожалуйста, перейдите по ссылке https://funpay.com/orders/",
    )
    return any(x in low for x in noise)


class SmmApiClient:
    """Асинхронная обёртка над стандартным SMM Panel API v2 (POST form-data с fallback на GET)."""

    def __init__(self, api_url: str, api_key: str, timeout: int = 20) -> None:
        self.api_url = normalize_api_url(api_url)
        self.api_key = str(api_key or "").strip()
        self.timeout = max(5, min(60, int(timeout or 20)))

    @property
    def configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    def _request_sync(self, action: str, params: dict[str, Any] | None = None) -> Any:
        if not self.configured:
            raise ValueError("Не задан API URL или API KEY")
        payload: dict[str, Any] = {"key": self.api_key, "action": action}
        if params:
            payload.update(params)

        headers = {"User-Agent": "FunPayTarget-AutoSMM/1.1"}
        resp = requests.post(self.api_url, data=payload, headers=headers, timeout=self.timeout)
        if resp.status_code in (405, 501):
            resp = requests.get(self.api_url, params=payload, headers=headers, timeout=self.timeout)

        # Некоторые старые панели возвращают JSON ошибки вместе с HTTP 4xx
        try:
            data = resp.json()
        except ValueError:
            resp.raise_for_status()
            raise ValueError(f"Ответ SMM API не является JSON ({resp.status_code}): {resp.text[:160]}")

        if isinstance(data, dict) and data.get("error"):
            raise ValueError(str(data["error"]))
        if resp.status_code >= 400:
            resp.raise_for_status()
        return data

    async def call(self, action: str, params: dict[str, Any] | None = None) -> Any:
        return await asyncio.to_thread(self._request_sync, action, params)

    async def get_balance(self) -> dict[str, Any]:
        data = await self.call("balance")
        if not isinstance(data, dict) or "balance" not in data:
            raise ValueError(f"SMM API не вернул баланс: {data}")
        bal = parse_balance_value(data.get("balance"))
        currency = str(data.get("currency") or "USD").upper()
        return {"balance": round(bal, 4), "currency": currency}

    async def create_order(self, service_id: int, link: str, quantity: int) -> str:
        data = await self.call(
            "add",
            {
                "service": int(service_id),
                "link": str(link),
                "quantity": int(quantity),
            },
        )
        if isinstance(data, dict) and data.get("order") is not None:
            return str(data["order"]).strip()
        raise ValueError(f"Неожиданный ответ SMM API при создании заказа: {data}")

    async def get_order_status(self, smm_order_id: str | int) -> dict[str, Any]:
        data = await self.call("status", {"order": str(smm_order_id)})
        if not isinstance(data, dict):
            raise ValueError(f"Некорректный статус заказа: {data}")
        remains_raw = data.get("remains", 0)
        start_raw = data.get("start_count", 0)
        charge_raw = data.get("charge", 0)
        try:
            remains = max(0, int(float(str(remains_raw or 0).replace(",", "."))))
        except (TypeError, ValueError):
            remains = 0
        try:
            start_count = max(0, int(float(str(start_raw or 0).replace(",", "."))))
        except (TypeError, ValueError):
            start_count = 0
        try:
            charge = float(str(charge_raw or 0).replace(",", "."))
        except (TypeError, ValueError):
            charge = 0.0
        return {
            "status": str(data.get("status") or "Unknown"),
            "charge": round(charge, 6),
            "currency": str(data.get("currency") or "").upper(),
            "start_count": start_count,
            "remains": remains,
        }

    async def refill_order(self, smm_order_id: str | int) -> dict[str, Any]:
        data = await self.call("refill", {"order": str(smm_order_id)})
        return data if isinstance(data, dict) else {"refill": data}

    async def cancel_order(self, smm_order_id: str | int) -> dict[str, Any]:
        data = await self.call("cancel", {"order": str(smm_order_id)})
        return data if isinstance(data, dict) else {"cancel": data}

    async def get_services(self) -> list[dict[str, Any]]:
        data = await self.call("services")
        if not isinstance(data, list):
            raise ValueError("SMM API не вернул список услуг")
        out: list[dict[str, Any]] = []
        for s in data:
            if not isinstance(s, dict):
                continue
            sid = str(s.get("service") or "").strip()
            if not sid:
                continue
            out.append({
                "service": int(sid) if sid.isdigit() else sid,
                "name": str(s.get("name") or ""),
                "category": str(s.get("category") or ""),
                "type": str(s.get("type") or ""),
                "rate": str(s.get("rate") or ""),
                "min": str(s.get("min") or ""),
                "max": str(s.get("max") or ""),
                "refill": bool(s.get("refill")),
                "cancel": bool(s.get("cancel")),
            })
        return out

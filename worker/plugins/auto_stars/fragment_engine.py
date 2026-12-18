"""Fragment & TON Wallet V4R2 payment processor for AutoStars plugin."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import random
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

LOGGER = logging.getLogger("autostars")

REQUIRED_COOKIE_KEYS = ("stel_ssid", "stel_dt", "stel_token", "stel_ton_token")

DEFAULT_DEVICE = json.dumps(
    {
        "platform": "android",
        "appName": "Tonkeeper",
        "appVersion": "5.0.18",
        "maxProtocolVersion": 2,
        "features": ["SendTransaction", {"name": "SendTransaction", "maxMessages": 4}],
    },
    separators=(",", ":"),
)


def tonutils_status() -> tuple[bool, str]:
    try:
        from tonutils.client import TonapiClient  # noqa: F401
        from tonutils.wallet import WalletV4R2  # noqa: F401
        from pytoniq_core import Cell  # noqa: F401

        return True, ""
    except Exception as exc:
        return False, str(exc)


def canonical_ton_address(address: str) -> str:
    value = str(address or "").strip()
    if not value:
        raise ValueError("Пустой TON-адрес.")
    if ":" in value:
        workchain, account = value.split(":", 1)
        if re.fullmatch(r"-?\d+", workchain) and re.fullmatch(r"[0-9a-fA-F]{64}", account):
            return f"{int(workchain)}:{account.lower()}"
    try:
        raw = base64.urlsafe_b64decode(value + "=" * ((4 - len(value) % 4) % 4))
    except Exception as exc:
        raise ValueError("Некорректный TON-адрес.") from exc
    if len(raw) != 36:
        raise ValueError("Некорректный user-friendly TON-адрес.")
    workchain = raw[1] - 256 if raw[1] >= 128 else raw[1]
    return f"{workchain}:{raw[2:34].hex()}"


def parse_fragment_cookies(value: Any) -> dict[str, str]:
    """Парсит cookie из Cookie header, dict или массива Cookie-Editor JSON."""
    if isinstance(value, dict):
        return {str(k).strip(): str(v).strip() for k, v in value.items() if str(k).strip() and str(v).strip()}
    if isinstance(value, list):
        out: dict[str, str] = {}
        for item in value:
            if isinstance(item, dict) and item.get("name") and item.get("value") is not None:
                out[str(item["name"]).strip()] = str(item["value"]).strip()
        return out

    text = str(value or "").strip()
    if not text or text.startswith("YOUR_"):
        return {}

    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            return parse_fragment_cookies(parsed)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Fragment cookie содержит некорректный JSON: {exc}") from exc

    cookies: dict[str, str] = {}
    for part in text.split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            if k.strip() and v.strip():
                cookies[k.strip()] = v.strip()
    return cookies


def normalize_mnemonic(value: Any) -> list[str]:
    """Принимает строку с пробелами/запятыми/переносами или список из 12/24 слов."""
    if isinstance(value, list):
        words = [str(w or "").strip().lower() for w in value if str(w or "").strip()]
    else:
        raw = str(value or "").strip().lower()
        if not raw:
            return []
        words = [w for w in re.split(r"[\s,;]+", raw) if w]
    return words


def validate_fragment_and_payment_cfg(cfg: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    cookies = parse_fragment_cookies(cfg.get("fragment_cookie") or "")
    missing = [k for k in REQUIRED_COOKIE_KEYS if k not in cookies]
    if missing:
        raise RuntimeError(f"В Fragment cookie не хватает обязательных ключей: {', '.join(missing)}")

    words = normalize_mnemonic(cfg.get("mnemonic"))
    if len(words) not in (12, 24) or any(w.startswith("word") for w in words):
        raise RuntimeError("Мнемоническая фраза TON-кошелька должна содержать 12 или 24 реальных слова.")

    api_key = str(cfg.get("api_key") or "").strip()
    if not api_key or api_key.startswith("YOUR_"):
        raise RuntimeError("Не указан API-ключ TonAPI (TonConsole).")

    wallet_addr = str(cfg.get("wallet_address") or "").strip()
    if wallet_addr and not wallet_addr.startswith("YOUR_"):
        canonical_ton_address(wallet_addr)

    dest_addr = str(cfg.get("destination_address") or "").strip()
    if dest_addr and not dest_addr.startswith("YOUR_"):
        canonical_ton_address(dest_addr)

    return cookies, words


class FragmentStarsProcessor:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.timeout = max(5, int(cfg.get("request_timeout") or 12))
        self.min_stars = max(50, int(cfg.get("min_stars") or 50))
        self.max_stars = max(self.min_stars, int(cfg.get("max_stars") or 10_000_000))
        self.rate_limit_delay = max(0.2, float(cfg.get("rate_limit_delay") or 1.0))
        self.retry_attempts = max(1, int(cfg.get("retry_attempts") or 3))
        self._request_lock = asyncio.Lock()
        self._last_request_at = 0.0
        self._hash_cache: str | None = None
        self._hash_cache_at = 0.0
        self._hash_cache_ttl = max(30.0, float(cfg.get("hash_cache_ttl") or 300.0))
        self._last_payment_destination: str | None = None
        self.fragment_page = str(cfg.get("stars_page") or "https://fragment.com/stars/buy").strip()
        self.cookies = parse_fragment_cookies(cfg.get("fragment_cookie") or "")
        self.headers = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://fragment.com",
            "Referer": self.fragment_page,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0",
            "X-Requested-With": "XMLHttpRequest",
            "X-Aj-Referer": self.fragment_page.rsplit("/", 1)[0],
        }

    def _toncenter_url(self) -> str:
        is_test = bool(self.cfg.get("is_testnet", False))
        default_url = "https://testnet.toncenter.com/api/v3/traces" if is_test else "https://toncenter.com/api/v3/traces"
        custom = str(self.cfg.get("toncenter_url") or "").strip().rstrip("/")
        if not custom or "preview.toncenter.com" in custom:
            return default_url
        return custom

    @staticmethod
    def _decode_payload(data: str) -> bytes:
        value = str(data or "").strip()
        value += "=" * (-len(value) % 4)
        return base64.urlsafe_b64decode(value)

    @staticmethod
    def _extract_ref_id(data: bytes) -> str:
        decoded = data.decode("latin1", errors="ignore")
        for pattern in (r"Ref#([A-Za-z0-9_-]+)", r"Ref%23([A-Za-z0-9_-]+)"):
            m = re.search(pattern, decoded)
            if m:
                return m.group(1)
        raise RuntimeError("В payload Fragment отсутствует Ref ID.")

    async def _wait_slot(self) -> None:
        async with self._request_lock:
            loop = asyncio.get_running_loop()
            wait_for = self.rate_limit_delay - (loop.time() - self._last_request_at)
            if wait_for > 0:
                await asyncio.sleep(wait_for)
            self._last_request_at = loop.time()

    def _request_sync(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        page_url: str | None = None,
        fragment_hash: str | None = None,
    ) -> httpx.Response:
        if method == "GET_PAGE":
            hdrs = {
                k: v
                for k, v in self.headers.items()
                if k not in {"Content-Type", "Origin", "X-Requested-With", "X-Aj-Referer"}
            } | {"Referer": self.fragment_page.rsplit("/", 1)[0]}
            with httpx.Client(cookies=self.cookies, timeout=self.timeout, follow_redirects=True) as client:
                return client.get(self.fragment_page, headers=hdrs)
        with httpx.Client(cookies=self.cookies, timeout=self.timeout, follow_redirects=True) as client:
            return client.post(
                f"https://fragment.com/api?hash={fragment_hash}",
                headers={**self.headers, "Referer": page_url or self.fragment_page},
                data=payload or {},
            )

    async def get_fragment_hash(self, force: bool = False) -> str:
        now = time.monotonic()
        if not force and self._hash_cache and (now - self._hash_cache_at) < self._hash_cache_ttl:
            return self._hash_cache
        configured = str(self.cfg.get("fragment_hash") or "").strip()
        try:
            await self._wait_slot()
            resp = await asyncio.to_thread(self._request_sync, "GET_PAGE")
            resp.raise_for_status()
            m = re.search(r"(?:https://fragment\.com)?\\?/api\?hash=([a-f0-9]+)", resp.text)
            if m:
                self._hash_cache = m.group(1)
                self._hash_cache_at = now
                return self._hash_cache
        except Exception as exc:
            if not configured or configured.startswith("YOUR_"):
                raise RuntimeError(f"Не удалось получить актуальный API hash Fragment: {exc}") from exc
            LOGGER.warning("Dynamic Fragment hash failed, using configured fallback: %s", exc)
        if configured and not configured.startswith("YOUR_"):
            self._hash_cache = configured
            self._hash_cache_at = now
            return configured
        raise RuntimeError("Не удалось получить API hash Fragment со страницы покупки Stars.")

    async def _post_async(self, payload: dict[str, Any], page_url: str | None = None) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self.retry_attempts):
            try:
                fhash = await self.get_fragment_hash(force=attempt > 0)
                await self._wait_slot()
                resp = await asyncio.to_thread(
                    self._request_sync,
                    "POST",
                    payload,
                    page_url or self.fragment_page,
                    fhash,
                )
                if resp.status_code == 429:
                    last_error = RuntimeError("Fragment вернул HTTP 429 (rate limit).")
                elif resp.status_code >= 500:
                    last_error = RuntimeError(f"Fragment вернул HTTP {resp.status_code}.")
                else:
                    resp.raise_for_status()
                    try:
                        data = resp.json()
                    except json.JSONDecodeError as exc:
                        raise RuntimeError(f"Fragment вернул некорректный JSON: {resp.text[:400]}") from exc
                    if not isinstance(data, dict):
                        raise RuntimeError("Fragment вернул JSON не в виде объекта.")
                    return data
            except (httpx.HTTPError, RuntimeError) as exc:
                last_error = exc
                if attempt + 1 < self.retry_attempts:
                    await asyncio.sleep(min(8.0, 1.0 + attempt * 2.0))
                    continue
                raise RuntimeError(f"Ошибка запроса Fragment: {last_error}") from exc
        raise RuntimeError(f"Ошибка запроса Fragment: {last_error}")

    async def _wallet_and_account_info(self):
        ok, err = tonutils_status()
        if not ok:
            raise RuntimeError(f"Не установлен модуль tonutils ({err}). Установите зависимости воркера.")
        from tonutils.client import TonapiClient  # noqa: PLC0415
        from tonutils.wallet import WalletV4R2  # noqa: PLC0415

        words = normalize_mnemonic(self.cfg.get("mnemonic"))
        api_key = str(self.cfg.get("api_key") or "").strip()
        is_testnet = bool(self.cfg.get("is_testnet", False))

        def _build():
            client = TonapiClient(api_key=api_key, is_testnet=is_testnet)
            wallet, public_key, _, _ = WalletV4R2.from_mnemonic(client, words)
            boc = wallet.state_init.serialize().to_boc()
            account = {
                "address": wallet.address.to_str(False, False),
                "publicKey": public_key.as_hex,
                "chain": "-239",
                "walletStateInit": base64.b64encode(boc).decode(),
            }
            return wallet, account

        return await asyncio.to_thread(_build)

    async def get_wallet_overview(self) -> dict[str, Any]:
        wallet, _ = await self._wallet_and_account_info()
        addr = wallet.address.to_str()
        bal_nano = int(await wallet.balance())
        bal_ton = round(bal_nano / 1_000_000_000, 4)
        return {"address": addr, "balance_nano": bal_nano, "balance_ton": bal_ton}

    async def search_recipient(self, username: str) -> tuple[bool, str, str]:
        clean = str(username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", clean):
            return False, "", "Некорректный Telegram username (допустимы латиница, цифры и _, длина 5–32)."
        search = await self._post_async(
            {"method": "searchStarsRecipient", "query": clean, "quantity": ""},
            self.fragment_page,
        )
        err_text = str(search.get("error") or "")
        if "assigned to a user" in err_text.casefold():
            return False, "", "Fragment сообщает, что username не привязан к пользователю Telegram."
        found = search.get("found") if isinstance(search.get("found"), dict) else {}
        recipient = str(found.get("recipient") or "")
        if not recipient:
            return False, "", err_text or "Fragment не нашёл получателя."
        return True, recipient, str(found.get("name") or clean)

    async def send_ton_transaction(
        self, destination: str, amount_nano: int, body: Any
    ) -> tuple[str | None, str | None]:
        wallet, _ = await self._wallet_and_account_info()
        balance_nano = int(await wallet.balance())
        reserve_ton = max(0.0, float(self.cfg.get("min_balance_reserve") or 0.05))
        reserve_nano = int((Decimal(str(reserve_ton)) * Decimal("1000000000")).to_integral_value())
        if balance_nano < amount_nano + reserve_nano:
            req_ton = Decimal(amount_nano + reserve_nano) / Decimal("1000000000")
            avail_ton = Decimal(balance_nano) / Decimal("1000000000")
            return None, f"Недостаточно средств на кошельке с учётом резерва. Нужно {req_ton} TON, доступно {avail_ton} TON."
        try:
            amount_ton = amount_nano / 1_000_000_000
            tx_hash = await wallet.transfer(destination=destination, amount=amount_ton, body=body)
        except Exception as exc:
            return None, f"Не удалось однозначно определить результат отправки TON: {exc}"
        norm_hash = getattr(tx_hash, "normalized_hash", None)
        return str(norm_hash or tx_hash), None

    @staticmethod
    def _is_retryable_error(error: object) -> bool:
        text = str(error or "").casefold()
        return any(
            tok in text
            for tok in ("http 429", "http 502", "http 503", "http 504", "timed out", "timeout", "connection reset", "temporarily", "rate limit")
        )

    async def buy(self, username: str, quantity: int) -> tuple[str, str | None, str | None, int, float | None]:
        self._last_payment_destination = None
        if not isinstance(quantity, int) or not (self.min_stars <= quantity <= self.max_stars):
            return "failed", None, f"Количество Stars должно быть от {self.min_stars} до {self.max_stars}.", quantity, None
        clean = str(username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", clean):
            return "failed", None, "Некорректный Telegram username.", quantity, None
        try:
            ok_rec, recipient, rec_err = await self.search_recipient(clean)
            if not ok_rec:
                return "failed", None, rec_err, quantity, None

            await self._post_async(
                {
                    "method": "updateStarsBuyState",
                    "mode": "new",
                    "lv": "false",
                    "dh": str(random.randint(100_000_000, 2_147_483_647)),
                },
                self.fragment_page,
            )
            init = await self._post_async(
                {"method": "initBuyStarsRequest", "recipient": recipient, "quantity": quantity, "payment_method": "ton"},
                self.fragment_page,
            )
            try:
                init_amount = Decimal(str(init.get("amount")))
            except (InvalidOperation, TypeError, ValueError):
                init_amount = Decimal("0")
            req_id = init.get("req_id")
            if not req_id or init_amount <= 0:
                return "failed", None, f"Fragment не вернул корректные req_id/amount: {init}", quantity, None

            _, account = await self._wallet_and_account_info()
            link = await self._post_async(
                {
                    "method": "getBuyStarsLink",
                    "account": json.dumps(account, separators=(",", ":")),
                    "device": str(self.cfg.get("device") or DEFAULT_DEVICE),
                    "transaction": 1,
                    "id": req_id,
                    "show_sender": int(bool(self.cfg.get("show_sender", False))),
                },
                self.fragment_page,
            )
            if link.get("need_verify"):
                return "failed", None, "Fragment требует дополнительную верификацию аккаунта.", quantity, float(init_amount)
            messages = (link.get("transaction") or {}).get("messages") or []
            if not messages:
                return "failed", None, "Fragment не вернул сообщение транзакции.", quantity, float(init_amount)
            msg = messages[0]
            payload = msg.get("payload")
            destination = str(msg.get("address") or "").strip()
            try:
                amount_nano = int(msg.get("amount"))
            except (TypeError, ValueError):
                return "failed", None, "Fragment вернул некорректную сумму транзакции.", quantity, float(init_amount)
            if amount_nano <= 0 or not destination or not payload:
                return "failed", None, "Fragment вернул неполную транзакцию.", quantity, float(init_amount)

            cfg_dest = str(self.cfg.get("destination_address") or "").strip()
            if cfg_dest and not cfg_dest.startswith("YOUR_"):
                if canonical_ton_address(cfg_dest) != canonical_ton_address(destination):
                    return "failed", None, "Адрес платежа Fragment не совпадает с разрешённым destination_address.", quantity, float(init_amount)

            init_nano = int((init_amount * Decimal("1000000000")).to_integral_value())
            if init_nano != amount_nano:
                return "failed", None, "Сумма initBuyStarsRequest не совпадает с готовой TON-транзакцией.", quantity, float(init_amount)

            try:
                decoded_payload = self._decode_payload(payload)
                self._extract_ref_id(decoded_payload)
                from pytoniq_core import Cell  # noqa: PLC0415

                body = Cell.one_from_boc(decoded_payload)
            except Exception as exc:
                return "failed", None, f"Не удалось разобрать payload Fragment: {exc}", quantity, float(init_amount)

            self._last_payment_destination = destination
            tx_hash, tx_err = await self.send_ton_transaction(destination, amount_nano, body)
            if tx_err:
                if tx_err.startswith("Не удалось однозначно определить результат отправки TON:"):
                    return "unknown", None, tx_err, quantity, amount_nano / 1_000_000_000
                return "failed", None, tx_err, quantity, amount_nano / 1_000_000_000
            if not tx_hash:
                return "unknown", None, "TON не вернул hash транзакции.", quantity, amount_nano / 1_000_000_000
            return "sent", tx_hash, None, quantity, amount_nano / 1_000_000_000
        except Exception as exc:
            LOGGER.exception("Fragment purchase error for %s / %s Stars", clean, quantity)
            st = "retryable" if self._is_retryable_error(exc) else "failed"
            return st, None, str(exc), quantity, None

    def _trace_root(self, trace: dict[str, Any]) -> dict[str, Any]:
        nested = trace.get("trace")
        return nested if isinstance(nested, dict) else trace

    def _trace_nodes(self, node: dict[str, Any]):
        yield node
        children = node.get("children") or []
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    yield from self._trace_nodes(child)

    def _trace_transactions(self, trace: dict[str, Any]):
        root = self._trace_root(trace)
        for node in self._trace_nodes(root):
            tx = node.get("transaction")
            if isinstance(tx, dict):
                yield tx

    def _trace_is_finalized_and_successful(
        self,
        trace: dict[str, Any],
        expected_amount: float | None,
        expected_destination: str | None,
    ) -> tuple[bool, bool, str]:
        if not isinstance(trace, dict):
            return False, False, "Некорректная структура trace."
        if trace.get("emulated") is True or trace.get("is_incomplete") is True:
            return False, False, "Trace ещё не финализирован."
        trace_info = trace.get("trace_info") or {}
        try:
            if int(trace_info.get("pending_messages") or 0) > 0:
                return False, False, "У trace остаются ожидающие сообщения."
        except (TypeError, ValueError):
            pass
        txs = list(self._trace_transactions(trace))
        if not txs:
            return False, False, "В trace ещё нет транзакций."

        exp_dest = canonical_ton_address(expected_destination) if expected_destination else None
        exp_nano = (
            int((Decimal(str(expected_amount)) * Decimal("1000000000")).to_integral_value())
            if expected_amount is not None
            else None
        )
        matched_out = False
        for tx in txs:
            if tx.get("emulated") is True:
                return False, False, "В trace присутствует эмулированная транзакция."
            if (tx.get("in_msg") or {}).get("bounced") is True:
                return True, False, "Входящее сообщение было возвращено."
            desc = tx.get("description") or {}
            if desc.get("aborted") is True:
                return True, False, "Транзакция была прервана."
            compute = desc.get("compute_ph") or {}
            if compute and compute.get("skipped") is not True and compute.get("success") is False:
                return True, False, "Compute phase завершилась ошибкой."
            action = desc.get("action") or {}
            if action and action.get("success") is False:
                return True, False, "Action phase завершилась ошибкой."

            for out_msg in tx.get("out_msgs") or []:
                if not isinstance(out_msg, dict):
                    continue
                dest = out_msg.get("destination")
                try:
                    dest_canon = canonical_ton_address(dest) if dest else None
                except ValueError:
                    dest_canon = None
                if exp_dest and dest_canon != exp_dest:
                    continue
                if exp_nano is not None:
                    try:
                        val_nano = int(out_msg.get("value", 0))
                    except (TypeError, ValueError):
                        continue
                    if val_nano != exp_nano:
                        continue
                matched_out = True

        root = self._trace_root(trace)
        for child in root.get("children") or []:
            if not isinstance(child, dict):
                return True, False, "Trace содержит некорректный дочерний узел."
            cf, cs, ce = self._trace_is_finalized_and_successful(child, None, None)
            if not cf:
                return False, False, ce
            if not cs:
                return True, False, ce
        if exp_dest and not matched_out:
            return True, False, "Не найден исходящий платёж на ожидаемый адрес и сумму."
        return True, True, ""

    async def confirm_transaction(
        self,
        tx_hash: str,
        expected_amount: float | None = None,
        expected_destination: str | None = None,
        attempts_override: int | None = None,
    ) -> tuple[str, str | None]:
        endpoint = self._toncenter_url()
        last_error: str | None = None
        attempts = max(1, int(attempts_override if attempts_override is not None else self.cfg.get("confirmation_attempts", 25)))
        delay = max(0.5, float(self.cfg.get("confirmation_delay", 5)))
        for attempt in range(attempts):
            try:
                def _req():
                    with httpx.Client(timeout=self.timeout) as client:
                        return client.get(endpoint, params={"msg_hash": tx_hash, "include_actions": "false", "limit": 10})

                resp = await asyncio.to_thread(_req)
                if resp.status_code == 404:
                    last_error = "Сообщение пока не найдено в индексаторе."
                else:
                    resp.raise_for_status()
                    data = resp.json()
                    traces = data.get("traces", [])
                    if not traces:
                        last_error = "Индексатор пока не вернул trace."
                    else:
                        for trace in traces:
                            finalized, ok, terr = self._trace_is_finalized_and_successful(
                                trace, expected_amount, expected_destination
                            )
                            if finalized and ok:
                                return "success", None
                            if finalized and not ok:
                                return "failed", terr
                            last_error = terr
            except Exception as exc:
                last_error = str(exc)
            if attempt + 1 < attempts:
                await asyncio.sleep(delay)
        return "unknown", last_error or "Транзакция не подтверждена."

    async def preflight(self, test_username: str | None = None) -> dict[str, Any]:
        ok_ton, err_ton = tonutils_status()
        if not ok_ton:
            raise RuntimeError(f"Модуль tonutils не установлен ({err_ton}). Нажмите «Установить tonutils».")
        cookies, _words = validate_fragment_and_payment_cfg(self.cfg)
        wallet_info = await self.get_wallet_overview()
        cfg_wallet = str(self.cfg.get("wallet_address") or "").strip()
        if cfg_wallet and not cfg_wallet.startswith("YOUR_"):
            if canonical_ton_address(cfg_wallet) != canonical_ton_address(wallet_info["address"]):
                raise RuntimeError(f"TON-адрес не совпадает с wallet_address. Фактический адрес: {wallet_info['address']}")
        reserve = max(0.0, float(self.cfg.get("min_balance_reserve") or 0.05))
        fhash = await self.get_fragment_hash(force=True)
        recipient_msg = ""
        tu = str(test_username or self.cfg.get("test_username") or "").strip().lstrip("@")
        if tu:
            ok_rec, _rec, msg = await self.search_recipient(tu)
            if not ok_rec:
                raise RuntimeError(f"Fragment проверка @{tu}: {msg}")
            recipient_msg = f"Получатель @{tu} найден"
        return {
            "ok": True,
            "wallet_address": wallet_info["address"],
            "balance_ton": wallet_info["balance_ton"],
            "low_balance": wallet_info["balance_ton"] <= reserve,
            "fragment_hash": fhash,
            "cookie_keys": sorted(cookies.keys()),
            "recipient_check": recipient_msg,
        }

    async def deliver(self, username: str, quantity: int) -> tuple[str, str | None, str | None, int, float | None]:
        st, tx_hash, err, qty, ton_amt = await self.buy(username, quantity)
        if st == "sent" and tx_hash:
            conf_st, conf_err = await self.confirm_transaction(
                tx_hash,
                ton_amt,
                self._last_payment_destination or self.cfg.get("destination_address"),
            )
            if conf_st == "success":
                return "success", tx_hash, None, qty, ton_amt
            if conf_st == "failed":
                return "failed", tx_hash, conf_err, qty, ton_amt
            return "unknown", tx_hash, conf_err, qty, ton_amt
        if st in ("unknown", "retryable"):
            return st, tx_hash, err, qty, ton_amt
        return "failed", tx_hash, err, qty, ton_amt

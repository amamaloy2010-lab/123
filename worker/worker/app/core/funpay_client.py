import asyncio
import json
import logging
from typing import Any

import aiohttp
import websockets
from websockets.exceptions import WebSocketException

from app.core.plugin_manager import PluginManager

logger = logging.getLogger(__name__)


class FunPayClient:
    # TODO: Проверить и при необходимости заменить на актуальные URL FunPay
    BASE_URL = "https://funpay.com"
    AUTH_CHECK_URL = f"{BASE_URL}/"  # TODO: Реальный URL проверки авторизации
    BUMP_LOTS_URL = f"{BASE_URL}/lots/raise"  # TODO: Реальный эндпоинт поднятия лотов
    WS_URL = "wss://funpay.com/runner/"  # TODO: Реальный WebSocket URL (runner)

    def __init__(
        self,
        golden_key: str,
        plugin_manager: PluginManager | None = None,
    ) -> None:
        self.golden_key = golden_key
        self.plugin_manager = plugin_manager
        self._session: aiohttp.ClientSession | None = None
        self._ws_task: asyncio.Task[None] | None = None
        self._running = False

    async def start(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                cookies={"golden_key": self.golden_key},
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/130.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
                },
            )
        self._running = True

    async def close(self) -> None:
        self._running = False
        if self._ws_task is not None and not self._ws_task.done():
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def check_auth(self) -> bool:
        await self.start()
        assert self._session is not None

        async with self._session.get(self.AUTH_CHECK_URL) as response:
            if response.status != 200:
                return False
            html = await response.text()
            return "logout" in html.lower() or "выйти" in html.lower()

    async def bump_lots(
        self,
        game_id: int,
        node_id: int,
        mock: bool = True,
    ) -> dict[str, Any]:
        await self.start()
        assert self._session is not None

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": f"{self.BASE_URL}/lots/{node_id}/trade",  # TODO: Реальный Referer
        }
        payload = {
            "game_id": str(game_id),
            "node_id": str(node_id),
        }

        if mock:
            logger.info("[MOCK] bump_lots -> %s payload=%s", self.BUMP_LOTS_URL, payload)
            return {
                "status": "mock_ok",
                "url": self.BUMP_LOTS_URL,
                "payload": payload,
            }

        async with self._session.post(
            self.BUMP_LOTS_URL,
            data=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            return await response.json(content_type=None)

    async def listen_messages(self) -> None:
        await self.start()

        ws_headers = {
            "Cookie": f"golden_key={self.golden_key}",
            "Origin": self.BASE_URL,
        }

        while self._running:
            try:
                async with websockets.connect(
                    self.WS_URL,
                    additional_headers=ws_headers,
                    ping_interval=20,
                    ping_timeout=20,
                ) as ws:
                    logger.info("Connected to FunPay WebSocket: %s", self.WS_URL)

                    async for raw_message in ws:
                        if not self._running:
                            break

                        try:
                            parsed = json.loads(raw_message)
                        except (TypeError, json.JSONDecodeError):
                            parsed = {"raw": raw_message}

                        event_data = {
                            "type": "funpay_message",
                            "payload": parsed,
                        }
                        if self.plugin_manager is not None:
                            await self.plugin_manager.on_event(event_data)

            except asyncio.CancelledError:
                break
            except (WebSocketException, OSError) as exc:
                logger.warning("FunPay WebSocket disconnected (%s), reconnecting in 5s...", exc)
                await asyncio.sleep(5)

    def start_listening(self) -> asyncio.Task[None]:
        if self._ws_task is None or self._ws_task.done():
            self._running = True
            self._ws_task = asyncio.create_task(self.listen_messages())
        return self._ws_task

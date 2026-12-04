from typing import Any

from app.core.plugin_base import BasePlugin


class SteamRentalPlugin(BasePlugin):
    RENTAL_REPLY = "Здравствуйте! Вот ссылка на аренду: https://example.com/steam-rental"

    async def on_start(self) -> None:
        await self.log("Плагин аренды Steam запущен")

    async def on_stop(self) -> None:
        await self.log("Плагин аренды Steam остановлен")

    async def on_event(self, data: dict[str, Any]) -> None:
        if data.get("type") != "funpay_message":
            return

        payload = data.get("payload") or {}
        text = str(payload.get("text", "")).strip()
        chat_id = payload.get("chat_id")

        if "аренда" in text.lower():
            await self.log(f"Найдено ключевое слово 'аренда' в чате {chat_id}")
            await self.log(f"Отправлен автоответ в чат {chat_id}: {self.RENTAL_REPLY}")

from collections.abc import Awaitable, Callable
from typing import Any

LogCallback = Callable[[str, str, str], Awaitable[None]]


class BasePlugin:
    def __init__(
        self,
        manifest: dict[str, Any],
        log_callback: LogCallback | None = None,
    ) -> None:
        self.manifest = manifest
        self.name: str = manifest.get("name", self.__class__.__name__)
        self.version: str = manifest.get("version", "0.0.0")
        self._log_callback = log_callback

    async def log(self, message: str, level: str = "info") -> None:
        if self._log_callback is not None:
            await self._log_callback(level, self.name, message)
        else:
            print(f"[{level.upper()}] [{self.name}] {message}")

    async def on_start(self) -> None:
        """Вызывается при запуске плагина."""

    async def on_stop(self) -> None:
        """Вызывается при остановке плагина."""

    async def on_event(self, data: dict[str, Any]) -> None:
        """Вызывается при поступлении события в воркер."""

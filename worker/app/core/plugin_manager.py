import asyncio
import importlib.util
import inspect
import json
import logging
import traceback
from pathlib import Path
from typing import Any

from app.core.plugin_base import BasePlugin
from app.sockets import emit_log

logger = logging.getLogger(__name__)


class PluginManager:
    def __init__(self, plugins_dir: str | Path = "plugins") -> None:
        self.plugins_dir = Path(plugins_dir)
        self.plugins: list[BasePlugin] = []
        self.running_plugins: set[str] = set()
        self.is_licensed: bool = True

    async def _emit_log(self, level: str, plugin_name: str, message: str) -> None:
        log_fn = getattr(logger, level.lower(), logger.info)
        log_fn("[%s] %s", plugin_name, message)
        try:
            await emit_log(level=level, message=message, plugin=plugin_name)
        except Exception as exc:
            logger.error("Failed to emit log to Socket.IO: %s", exc)

    async def _safe_call(self, plugin: BasePlugin, method_name: str, *args: Any) -> bool:
        try:
            method = getattr(plugin, method_name)
            result = method(*args)
            if inspect.isawaitable(result):
                await result
            return True
        except Exception:
            await self._emit_log(
                "error",
                plugin.name,
                f"Error in {method_name}:\n{traceback.format_exc()}",
            )
            return False

    def _find_plugin_class(self, module: Any) -> type[BasePlugin] | None:
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, BasePlugin) and obj is not BasePlugin:
                return obj
        return None

    async def load_plugins(self) -> None:
        self.plugins.clear()
        self.running_plugins.clear()
        self.plugins_dir.mkdir(parents=True, exist_ok=True)

        for entry in sorted(self.plugins_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "__")):
                continue

            manifest_path = entry / "manifest.json"
            plugin_path = entry / "plugin.py"
            if not manifest_path.is_file() or not plugin_path.is_file():
                continue

            plugin_label = entry.name
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                plugin_label = manifest.get("name", entry.name)

                module_name = f"worker_plugins.{entry.name}"
                spec = importlib.util.spec_from_file_location(module_name, plugin_path)
                if spec is None or spec.loader is None:
                    raise ImportError(f"Cannot create module spec for {plugin_path}")

                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                plugin_cls = self._find_plugin_class(module)
                if plugin_cls is None:
                    raise ValueError(f"No BasePlugin subclass found in {plugin_path}")

                self.plugins.append(plugin_cls(manifest, log_callback=self._emit_log))
                await self._emit_log(
                    "info",
                    plugin_label,
                    f"Loaded v{manifest.get('version', '0.0.0')}",
                )
            except Exception:
                await self._emit_log(
                    "error",
                    plugin_label,
                    f"Failed to load plugin:\n{traceback.format_exc()}",
                )

    def _state_file(self) -> Path:
        return self.plugins_dir.parent / "data" / "plugins_state.json"

    def _load_state(self) -> dict[str, bool]:
        import json  # noqa: PLC0415

        sf = self._state_file()
        if sf.exists():
            try:
                raw = json.loads(sf.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return {str(k): bool(v) for k, v in raw.items()}
            except Exception:
                pass
        return {}

    def _save_state(self, name: str, enabled: bool) -> None:
        import json  # noqa: PLC0415

        state = self._load_state()
        state[name] = enabled
        sf = self._state_file()
        try:
            sf.parent.mkdir(parents=True, exist_ok=True)
            sf.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    async def start_all(self) -> None:
        state = self._load_state()
        for plugin in self.plugins:
            if state.get(plugin.name) is False:
                continue
            if await self._safe_call(plugin, "on_start"):
                self.running_plugins.add(plugin.name)

    async def stop_all(self) -> None:
        for plugin in self.plugins:
            await self._safe_call(plugin, "on_stop")
            self.running_plugins.discard(plugin.name)

    def get_plugin(self, name: str) -> BasePlugin | None:
        return next((p for p in self.plugins if p.name == name), None)

    def list_plugins(self) -> list[dict[str, str]]:
        return [
            {
                "name": plugin.name,
                "version": plugin.version,
                "status": "running" if plugin.name in self.running_plugins else "stopped",
                "description": str(plugin.manifest.get("description") or ""),
                "category": str(plugin.manifest.get("category") or ""),
                "access": str(plugin.manifest.get("access") or ""),
            }
            for plugin in self.plugins
        ]

    async def start_plugin(self, name: str) -> dict[str, str] | None:
        plugin = self.get_plugin(name)
        if plugin is None:
            return None
        if await self._safe_call(plugin, "on_start"):
            self.running_plugins.add(plugin.name)
            self._save_state(plugin.name, True)
        return {
            "name": plugin.name,
            "version": plugin.version,
            "status": "running" if plugin.name in self.running_plugins else "stopped",
        }

    async def stop_plugin(self, name: str) -> dict[str, str] | None:
        plugin = self.get_plugin(name)
        if plugin is None:
            return None
        await self._safe_call(plugin, "on_stop")
        self.running_plugins.discard(plugin.name)
        self._save_state(plugin.name, False)
        return {"name": plugin.name, "version": plugin.version, "status": "stopped"}

    async def dispatch_event(self, data: dict[str, Any]) -> None:
        if not self.is_licensed:
            return
        tasks = [
            self._safe_call(plugin, "on_event", data)
            for plugin in self.plugins
            if plugin.name in self.running_plugins
        ]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def on_event(self, data: dict[str, Any]) -> None:
        await self.dispatch_event(data)

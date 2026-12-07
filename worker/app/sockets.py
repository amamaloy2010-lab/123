from typing import Any

import socketio
from jwt.exceptions import InvalidTokenError

from app.security import decode_access_token, verify_worker_key

sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins="*",
)


async def emit_log(level: str, message: str, plugin: str | None = None) -> None:
    payload: dict[str, Any] = {
        "level": level,
        "message": message,
    }
    if plugin:
        payload["plugin"] = plugin
    await sio.emit("log", payload)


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

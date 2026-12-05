import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import io
import logging
from pathlib import Path
import tarfile

import httpx
import socketio
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select

from app.config import settings
from app.core.plugin_manager import PluginManager
from app.database import async_session_factory, engine, init_db
from app.models import FunPayAccount
from app.routers.accounts import router as accounts_router
from app.routers.auth import router as auth_router
from app.routers.funpay import fetch_funpay_profile_sync, router as funpay_router
from app.routers.license import router as license_router
from app.routers.plugins import router as plugins_router
from app.routers.settings import router as settings_router
from app.routers.vps import router as vps_router
from app.sockets import emit_log, sio

logger = logging.getLogger(__name__)
plugin_manager = PluginManager(plugins_dir=settings.plugins_dir)
LICENSE_CHECK_INTERVAL_SECONDS = 600
FUNPAY_SYNC_INTERVAL_SECONDS = 15


async def license_check_loop(fastapi_app: FastAPI) -> None:
    control_base = (
        settings.control_url.rstrip("/")
        if settings.control_url
        else f"http://127.0.0.1:{settings.port}"
    )
    while True:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{control_base}/api/license/check",
                    params={"worker_key": settings.worker_key},
                )
                if resp.status_code == 200:
                    active = bool(resp.json().get("active", True))
                    plugin_manager.is_licensed = active
                    fastapi_app.state.is_licensed = active
                    if not active:
                        logger.warning("Лицензия истекла")
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("License check skipped: %s", exc)

        await asyncio.sleep(LICENSE_CHECK_INTERVAL_SECONDS)


async def funpay_sync_loop() -> None:
    while True:
        await asyncio.sleep(FUNPAY_SYNC_INTERVAL_SECONDS)
        try:
            async with async_session_factory() as db:
                result = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                )
                accounts = result.scalars().all()

                for acc in accounts:
                    try:
                        profile = await asyncio.to_thread(
                            fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
                        )
                        acc.funpay_username = profile["username"]
                        acc.funpay_id = profile["id"]
                        acc.balance = profile["balance"]
                        acc.active_lots_count = profile["active_lots_count"]
                        acc.last_sync = datetime.now(timezone.utc)
                        await db.commit()

                        payload = {
                            "funpay_username": acc.funpay_username,
                            "funpay_id": acc.funpay_id,
                            "balance": acc.balance,
                            "active_lots_count": acc.active_lots_count,
                            "is_active": True,
                            "last_sync": acc.last_sync.isoformat(),
                            "rating": profile.get("rating", ""),
                            "reviews_count": profile.get("reviews_count", 0),
                            "avatar_url": profile.get("avatar_url", ""),
                        }
                        await sio.emit("funpay_update", payload)
                        await sio.emit("funpay_profile_update", payload)
                    except Exception as exc:
                        acc.is_active = False
                        await db.commit()
                        logger.error("FunPay sync failed for %s: %s", acc.funpay_username, exc)
                        await emit_log(
                            "error",
                            "Требуется переавторизация",
                            plugin="FunPay",
                        )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("FunPay sync loop error: %s", exc)


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    await init_db()
    await plugin_manager.load_plugins()
    await plugin_manager.start_all()
    fastapi_app.state.is_licensed = True
    license_task = asyncio.create_task(license_check_loop(fastapi_app))
    funpay_task = asyncio.create_task(funpay_sync_loop())
    try:
        yield
    finally:
        for task in (license_task, funpay_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await plugin_manager.stop_all()
        await engine.dispose()


app = FastAPI(title="My FunPay Target Worker", lifespan=lifespan)
app.state.plugin_manager = plugin_manager

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(funpay_router)
app.include_router(license_router)
app.include_router(settings_router)
app.include_router(plugins_router)
app.include_router(vps_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/install.sh", response_class=PlainTextResponse)
async def get_install_script() -> PlainTextResponse:
    script_path = Path(__file__).resolve().parent.parent / "install.sh"
    return PlainTextResponse(script_path.read_text(encoding="utf-8"))


@app.get("/worker.tar.gz")
async def get_worker_archive() -> Response:
    worker_root = Path(__file__).resolve().parent.parent
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for item in ("app", "plugins", "requirements.txt"):
            target = worker_root / item
            if target.exists():
                tar.add(
                    target,
                    arcname=item,
                    filter=lambda info: None
                    if any(part in info.name for part in ("__pycache__", ".pyc"))
                    else info,
                )
    return Response(content=buf.getvalue(), media_type="application/gzip")


socket_app = socketio.ASGIApp(sio, other_asgi_app=app)

if __name__ == "__main__":
    uvicorn.run(
        "app.main:socket_app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )

from contextlib import asynccontextmanager
import io
from pathlib import Path
import tarfile

import socketio
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response

from app.config import settings
from app.core.plugin_manager import PluginManager
from app.database import engine, init_db
from app.routers.accounts import router as accounts_router
from app.routers.auth import router as auth_router
from app.routers.plugins import router as plugins_router
from app.routers.settings import router as settings_router
from app.routers.vps import router as vps_router
from app.sockets import sio

plugin_manager = PluginManager(plugins_dir=settings.plugins_dir)


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    await init_db()
    await plugin_manager.load_plugins()
    await plugin_manager.start_all()
    try:
        yield
    finally:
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

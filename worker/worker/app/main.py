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

from app.cache import set_cache
from app.config import settings
from app.core.plugin_manager import PluginManager
from app.database import async_session_factory, engine, init_db
from app.models import AutoDeliveryRule, AutoReplyRule, FunPayAccount, OrderRecord, Setting
from app.routers.accounts import router as accounts_router
from app.routers.auth import router as auth_router
from app.routers.chats import (
    _send_chat_message_sync,
    _sync_chats_from_funpay,
    router as chats_router,
)
from app.routers.funpay import fetch_funpay_profile_sync, router as funpay_router
from app.routers.license import router as license_router
from app.routers.lots import _raise_lots_sync, router as lots_router
from app.routers.orders import (
    _deliver_order_sync,
    _fetch_orders_sync,
    router as orders_router,
)
from app.routers.stats import compute_stats_summary, router as stats_router
from app.routers.plugins import router as plugins_router
from app.routers.settings import router as settings_router
from app.routers.vps import router as vps_router
from app.sockets import emit_log, sio

logger = logging.getLogger(__name__)
plugin_manager = PluginManager(plugins_dir=settings.plugins_dir)
LICENSE_CHECK_INTERVAL_SECONDS = 600
FUNPAY_SYNC_INTERVAL_SECONDS = 45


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
    await asyncio.sleep(2)
    while True:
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
                            "total_lots_count": profile.get("total_lots_count", acc.active_lots_count),
                            "active_lots_count": acc.active_lots_count,
                            "global_hidden": profile.get("global_hidden", False),
                            "is_active": True,
                            "last_sync": acc.last_sync.isoformat(),
                            "rating": profile.get("rating", ""),
                            "reviews_count": profile.get("reviews_count", 0),
                            "avatar_url": profile.get("avatar_url", ""),
                            "today_revenue": profile.get("today_revenue", 0.0),
                            "today_orders": profile.get("today_orders", 0),
                            "active_orders_count": profile.get("active_orders_count", 0),
                        }
                        set_cache("profile", payload)
                        await sio.emit("funpay_update", payload)
                        await sio.emit("funpay_profile_update", payload)
                    except Exception as exc:
                        err_name = type(exc).__name__
                        if "Unauthorized" in err_name:
                            acc.is_active = False
                            await db.commit()
                            await emit_log(
                                "error",
                                "Требуется переавторизация",
                                plugin="FunPay",
                            )
                        else:
                            logger.warning("Transient FunPay sync error (%s): %s", err_name, exc)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("FunPay sync loop error: %s", exc)
        await asyncio.sleep(FUNPAY_SYNC_INTERVAL_SECONDS)


async def chats_sync_loop() -> None:
    last_seen: dict[int, str] = {}
    await asyncio.sleep(3)
    while True:
        try:
            async with async_session_factory() as db:
                acc_res = await db.execute(
                    select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                )
                accounts = acc_res.scalars().all()
                rules_res = await db.execute(
                    select(AutoReplyRule).where(AutoReplyRule.is_active.is_(True))
                )
                rules = rules_res.scalars().all()

                for acc in accounts:
                    chats = await asyncio.to_thread(
                        _sync_chats_from_funpay, acc.golden_key, acc.user_agent
                    )
                    set_cache("chats", chats)
                    await sio.emit("chats_update", {"chats": chats})

                    for ch in chats:
                        cid = ch["chat_id"]
                        msg_text = ch["last_message"]
                        if ch["unread"] and last_seen.get(cid) != msg_text:
                            last_seen[cid] = msg_text
                            await sio.emit("chat_message", ch)
                            lower_msg = msg_text.lower()
                            for rule in rules:
                                if rule.keyword.lower() in lower_msg:
                                    await asyncio.to_thread(
                                        _send_chat_message_sync,
                                        acc.golden_key,
                                        acc.user_agent,
                                        cid,
                                        rule.response_text,
                                    )
                                    await emit_log(
                                        "info",
                                        f"Автоответ в чат #{cid} по ключу '{rule.keyword}'",
                                        plugin="AutoReply",
                                    )
                                    break
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("Chats sync skipped: %s", exc)
        await asyncio.sleep(10)


async def lots_sync_loop() -> None:
    await asyncio.sleep(4)
    while True:
        try:
            async with async_session_factory() as db:
                accounts = (
                    await db.execute(
                        select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                    )
                ).scalars().all()
                auto_bump_row = await db.get(Setting, "auto_bump")
                auto_bump_on = auto_bump_row is not None and auto_bump_row.value == "true"

                for acc in accounts:
                    profile = await asyncio.to_thread(
                        fetch_funpay_profile_sync, acc.golden_key, acc.user_agent
                    )
                    acc.active_lots_count = profile["active_lots_count"]
                    acc.last_sync = datetime.now(timezone.utc)
                    await db.commit()

                    lots_payload = {
                        "total_lots_count": profile["total_lots_count"],
                        "active_lots_count": profile["active_lots_count"],
                        "global_hidden": profile["global_hidden"],
                        "lots": profile["lots"],
                    }
                    set_cache("lots", lots_payload)
                    await sio.emit("lots_update", lots_payload)

                    if auto_bump_on:
                        raised = await asyncio.to_thread(
                            _raise_lots_sync, acc.golden_key, acc.user_agent, None
                        )
                        if raised:
                            await emit_log(
                                "info",
                                f"Автоподнятие лотов: категории {raised}",
                                plugin="AutoRaise",
                            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("Lots sync skipped: %s", exc)
        await asyncio.sleep(60)


async def orders_sync_loop() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            async with async_session_factory() as db:
                accounts = (
                    await db.execute(
                        select(FunPayAccount).where(FunPayAccount.is_active.is_(True))
                    )
                ).scalars().all()
                rules = (
                    await db.execute(
                        select(AutoDeliveryRule).where(AutoDeliveryRule.is_active.is_(True))
                    )
                ).scalars().all()

                for acc in accounts:
                    orders = await asyncio.to_thread(
                        _fetch_orders_sync, acc.golden_key, acc.user_agent
                    )
                    set_cache("orders", orders)
                    await sio.emit("orders_update", {"orders": orders})

                    for o in orders:
                        oid = o["order_id"]
                        res = await db.execute(
                            select(OrderRecord).where(OrderRecord.order_id == oid)
                        )
                        rec = res.scalar_one_or_none()
                        if rec is None:
                            rec = OrderRecord(
                                order_id=oid,
                                description=o["description"],
                                price=o["price"],
                                buyer=o["buyer"],
                                buyer_chat_id=o["buyer_chat_id"],
                                status=o["status"],
                                delivered=False,
                                updated_at=datetime.now(timezone.utc),
                            )
                            db.add(rec)
                            await db.commit()
                            await sio.emit("new_order", o)
                            await sio.emit("stats_update", await compute_stats_summary(db, "week"))

                        if not rec.delivered and "PAID" in o["status"].upper():
                            desc_lower = o["description"].lower()
                            for rule in rules:
                                if rule.lot_keyword.lower() in desc_lower:
                                    await asyncio.to_thread(
                                        _deliver_order_sync,
                                        acc.golden_key,
                                        acc.user_agent,
                                        oid,
                                        rule.delivery_text,
                                    )
                                    rec.delivered = True
                                    rec.updated_at = datetime.now(timezone.utc)
                                    await db.commit()
                                    await emit_log(
                                        "info",
                                        f"Автовыдача заказа #{oid} ({rule.lot_keyword})",
                                        plugin="AutoDelivery",
                                    )
                                    break
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("Orders sync skipped: %s", exc)
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    await init_db()
    await plugin_manager.load_plugins()
    await plugin_manager.start_all()
    fastapi_app.state.is_licensed = True
    license_task = asyncio.create_task(license_check_loop(fastapi_app))
    funpay_task = asyncio.create_task(funpay_sync_loop())
    chats_task = asyncio.create_task(chats_sync_loop())
    lots_task = asyncio.create_task(lots_sync_loop())
    orders_task = asyncio.create_task(orders_sync_loop())
    try:
        yield
    finally:
        for task in (license_task, funpay_task, chats_task, lots_task, orders_task):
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
app.include_router(chats_router)
app.include_router(funpay_router)
app.include_router(license_router)
app.include_router(lots_router)
app.include_router(orders_router)
app.include_router(stats_router)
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
    obfuscated_archive = worker_root / "dist" / "worker-obfuscated.tar.gz"
    if obfuscated_archive.is_file():
        return Response(
            content=obfuscated_archive.read_bytes(),
            media_type="application/gzip",
        )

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

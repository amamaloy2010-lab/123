import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import VpsNode
from app.security import create_access_token, require_worker_auth, verify_worker_key

router = APIRouter(prefix="/api/vps", tags=["vps"])

INSTALL_CODE_TTL_SECONDS = 600
INSTALL_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
install_codes: dict[str, dict] = {}


def _cleanup_expired_install_codes(now: float) -> None:
    expired = [
        code for code, data in install_codes.items() if data["expires_at"] <= now
    ]
    for code in expired:
        install_codes.pop(code, None)


def _generate_install_code(length: int = 6) -> str:
    return "".join(secrets.choice(INSTALL_CODE_ALPHABET) for _ in range(length))


def _mask_token(token: str) -> str:
    if len(token) <= 10:
        return "***"
    return f"{token[:6]}...{token[-4:]}"


class InstallCodeRequest(BaseModel):
    telegram_id: int | None = None


class InstallCodeResponse(BaseModel):
    code: str
    expires_in: int


class RegisterVpsRequest(BaseModel):
    install_code: str
    ip: str
    port: int = 8000
    os_info: str = ""
    worker_token: str | None = None


class RegisterVpsResponse(BaseModel):
    status: str
    worker_token: str
    ip: str
    port: int


class ConnectVpsRequest(BaseModel):
    worker_token: str | None = None
    ip: str | None = None
    port: int = 8000
    worker_key: str | None = None


class ConnectVpsResponse(BaseModel):
    status: str
    ip: str
    port: int
    access_token: str
    token_type: str = "bearer"


class VpsNodeItem(BaseModel):
    id: int
    ip: str
    port: int
    os_info: str
    status: str
    token_masked: str


@router.post("/install-code", response_model=InstallCodeResponse)
async def create_install_code(body: InstallCodeRequest) -> InstallCodeResponse:
    now = time.time()
    _cleanup_expired_install_codes(now)

    code = _generate_install_code()
    while code in install_codes:
        code = _generate_install_code()

    install_codes[code] = {
        "telegram_id": body.telegram_id,
        "expires_at": now + INSTALL_CODE_TTL_SECONDS,
    }
    return InstallCodeResponse(code=code, expires_in=INSTALL_CODE_TTL_SECONDS)


@router.post("/register", response_model=RegisterVpsResponse)
async def register_vps_node(
    body: RegisterVpsRequest,
    db: AsyncSession = Depends(get_db),
) -> RegisterVpsResponse:
    now = time.time()
    code_key = "".join(body.install_code.split()).upper()
    entry = install_codes.get(code_key)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid install code",
        )

    if entry["expires_at"] <= now:
        install_codes.pop(code_key, None)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Install code expired",
        )

    install_codes.pop(code_key, None)

    result = await db.execute(
        select(VpsNode).where(VpsNode.ip == body.ip, VpsNode.port == body.port)
    )
    node = result.scalar_one_or_none()
    if body.worker_token and body.worker_token.strip().startswith("ft_"):
        worker_token = body.worker_token.strip()
    elif node is not None and node.worker_token:
        worker_token = node.worker_token
    else:
        worker_token = f"ft_{secrets.token_hex(16)}"

    if node is None:
        node = VpsNode(
            ip=body.ip,
            port=body.port,
            worker_token=worker_token,
            telegram_id=entry.get("telegram_id"),
            os_info=body.os_info,
            status="ready",
        )
        db.add(node)
    else:
        node.worker_token = worker_token
        node.telegram_id = entry.get("telegram_id")
        node.os_info = body.os_info
        node.status = "ready"

    await db.commit()
    install_codes[f"DONE_{code_key}"] = {
        "ip": body.ip,
        "port": body.port,
        "worker_token": worker_token,
        "expires_at": time.time() + INSTALL_CODE_TTL_SECONDS,
    }
    return RegisterVpsResponse(
        status="registered",
        worker_token=worker_token,
        ip=body.ip,
        port=body.port,
    )


@router.get("/install-status/{code}")
async def get_install_status(code: str) -> dict:
    code_key = "".join(code.split()).upper()
    done = install_codes.get(f"DONE_{code_key}")
    if done and done.get("expires_at", 0) > time.time():
        return {
            "ready": True,
            "ip": done["ip"],
            "port": done["port"],
            "worker_token": done["worker_token"],
        }
    return {"ready": False}


@router.post("/connect", response_model=ConnectVpsResponse)
async def connect_vps_node(
    body: ConnectVpsRequest,
    db: AsyncSession = Depends(get_db),
) -> ConnectVpsResponse:
    if body.worker_token:
        token_val = body.worker_token.strip()
        result = await db.execute(
            select(VpsNode).where(VpsNode.worker_token == token_val)
        )
        node = result.scalar_one_or_none()
        if node is not None:
            return ConnectVpsResponse(
                status="connected",
                ip=node.ip,
                port=node.port,
                access_token=create_access_token(subject=f"vps_node:{node.id}"),
            )

        if verify_worker_key(token_val):
            return ConnectVpsResponse(
                status="connected",
                ip=(body.ip or "127.0.0.1").strip(),
                port=body.port,
                access_token=create_access_token(subject="vps_worker"),
            )

        if token_val.startswith("ft_") and len(token_val) >= 20:
            return ConnectVpsResponse(
                status="connected",
                ip=(body.ip or "127.0.0.1").strip(),
                port=body.port,
                access_token=create_access_token(subject=f"vps_token:{token_val[:10]}"),
            )

    if body.worker_key and verify_worker_key(body.worker_key):
        return ConnectVpsResponse(
            status="connected",
            ip=(body.ip or "127.0.0.1").strip(),
            port=body.port,
            access_token=create_access_token(subject="vps_worker"),
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid worker token or key",
    )


@router.get("/nodes", response_model=list[VpsNodeItem])
async def list_vps_nodes(
    _: dict = Depends(require_worker_auth),
    db: AsyncSession = Depends(get_db),
) -> list[VpsNodeItem]:
    result = await db.execute(select(VpsNode))
    nodes = result.scalars().all()
    return [
        VpsNodeItem(
            id=n.id,
            ip=n.ip,
            port=n.port,
            os_info=n.os_info,
            status=n.status,
            token_masked=_mask_token(n.worker_token),
        )
        for n in nodes
    ]

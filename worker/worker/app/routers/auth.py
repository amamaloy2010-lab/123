import secrets
import time

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.config import settings
from app.security import create_access_token, verify_worker_key

router = APIRouter(prefix="/api", tags=["auth"])

CODE_TTL_SECONDS = 300
auth_codes: dict[str, dict] = {}
bot_runtime_state: dict[str, str] = {
    "username": settings.bot_username.lstrip("@").strip(),
}


def _cleanup_expired_codes(now: float) -> None:
    expired = [code for code, data in auth_codes.items() if data["expires_at"] <= now]
    for code in expired:
        auth_codes.pop(code, None)


def get_active_bot_username() -> str:
    return bot_runtime_state.get("username", "").lstrip("@").strip()


class AuthRequest(BaseModel):
    worker_key: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RegisterBotRequest(BaseModel):
    bot_username: str


class BotInfoResponse(BaseModel):
    bot_username: str
    bot_online: bool


class GenerateCodeResponse(BaseModel):
    code: str
    expires_in: int
    bot_username: str
    deep_link: str | None = None


class VerifyCodeRequest(BaseModel):
    code: str
    telegram_id: int | None = None
    telegram_username: str | None = None


class VerifyCodeResponse(BaseModel):
    status: str
    access_token: str
    token_type: str = "bearer"


class CheckStatusResponse(BaseModel):
    status: str
    access_token: str | None = None
    token_type: str | None = None
    telegram_username: str | None = None


@router.post("/auth", response_model=TokenResponse)
async def authenticate_worker(body: AuthRequest) -> TokenResponse:
    if not verify_worker_key(body.worker_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid worker key",
        )

    return TokenResponse(access_token=create_access_token(subject="vps_worker"))


@router.post("/auth/register-bot", response_model=BotInfoResponse)
async def register_bot(body: RegisterBotRequest) -> BotInfoResponse:
    username = body.bot_username.lstrip("@").strip()
    bot_runtime_state["username"] = username
    return BotInfoResponse(bot_username=username, bot_online=bool(username))


@router.get("/auth/bot-info", response_model=BotInfoResponse)
async def get_bot_info() -> BotInfoResponse:
    username = get_active_bot_username()
    return BotInfoResponse(bot_username=username, bot_online=bool(username))


@router.post("/auth/generate-code", response_model=GenerateCodeResponse)
async def generate_auth_code() -> GenerateCodeResponse:
    now = time.time()
    _cleanup_expired_codes(now)

    code = f"{secrets.randbelow(1_000_000):06d}"
    while code in auth_codes:
        code = f"{secrets.randbelow(1_000_000):06d}"

    auth_codes[code] = {
        "status": "pending",
        "expires_at": now + CODE_TTL_SECONDS,
        "access_token": None,
        "telegram_id": None,
        "telegram_username": None,
    }

    username = get_active_bot_username()
    deep_link = f"https://t.me/{username}?start=auth_{code}" if username else None
    return GenerateCodeResponse(
        code=code,
        expires_in=CODE_TTL_SECONDS,
        bot_username=username,
        deep_link=deep_link,
    )


@router.post("/auth/verify-code", response_model=VerifyCodeResponse)
async def verify_auth_code(body: VerifyCodeRequest) -> VerifyCodeResponse:
    now = time.time()
    cleaned_code = "".join(body.code.split())
    entry = auth_codes.get(cleaned_code)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Code not found",
        )

    if entry["expires_at"] <= now:
        auth_codes.pop(cleaned_code, None)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Code expired",
        )

    if entry["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Code already used",
        )

    subject = (
        f"tg:{body.telegram_id}" if body.telegram_id is not None else "telegram_auth"
    )
    token = create_access_token(subject=subject)
    entry["status"] = "verified"
    entry["access_token"] = token
    entry["telegram_id"] = body.telegram_id
    entry["telegram_username"] = body.telegram_username

    return VerifyCodeResponse(status="verified", access_token=token)


@router.post("/auth/cancel-code")
async def cancel_auth_code(body: VerifyCodeRequest) -> dict[str, str]:
    cleaned_code = "".join(body.code.split())
    entry = auth_codes.get(cleaned_code)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Code not found",
        )

    entry["status"] = "cancelled"
    return {"status": "cancelled"}


@router.get("/auth/check-status/{code}", response_model=CheckStatusResponse)
async def check_auth_code_status(code: str) -> CheckStatusResponse:
    now = time.time()
    cleaned_code = "".join(code.split())
    entry = auth_codes.get(cleaned_code)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Code not found",
        )

    if entry["expires_at"] <= now:
        auth_codes.pop(cleaned_code, None)
        return CheckStatusResponse(status="expired")

    if entry["status"] == "cancelled":
        auth_codes.pop(cleaned_code, None)
        return CheckStatusResponse(status="cancelled")

    if entry["status"] == "verified":
        token = entry["access_token"]
        tg_username = entry.get("telegram_username")
        auth_codes.pop(cleaned_code, None)
        return CheckStatusResponse(
            status="verified",
            access_token=token,
            token_type="bearer",
            telegram_username=tg_username,
        )

    return CheckStatusResponse(status="pending")

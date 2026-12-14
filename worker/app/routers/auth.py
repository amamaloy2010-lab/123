import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import Setting, VpsNode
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
async def verify_auth_code(
    body: VerifyCodeRequest,
    db: AsyncSession = Depends(get_db),
) -> VerifyCodeResponse:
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

    if body.telegram_id is not None:
        try:
            row = await db.get(Setting, "linked_tg_accounts")
            items: list[dict] = []
            if row and row.value:
                parsed = json.loads(row.value)
                if isinstance(parsed, list):
                    items = parsed
            items = [x for x in items if int(x.get("telegram_id") or 0) != int(body.telegram_id)]
            items.append({
                "telegram_id": int(body.telegram_id),
                "telegram_username": body.telegram_username or "",
                "linked_at": now,
            })
            val = json.dumps(items, ensure_ascii=False)
            if row:
                row.value = val
            else:
                db.add(Setting(key="linked_tg_accounts", value=val))
            await db.commit()
        except Exception:
            pass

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


async def _is_telegram_linked(db: AsyncSession, tg_id: int) -> bool:
    if not tg_id:
        return False
    row = await db.get(Setting, "linked_tg_accounts")
    if row and row.value:
        try:
            items = json.loads(row.value)
            if isinstance(items, list) and any(int(x.get("telegram_id") or 0) == int(tg_id) for x in items):
                return True
        except Exception:
            pass
    vps = (await db.execute(select(VpsNode).where(VpsNode.telegram_id == int(tg_id)))).scalar_one_or_none()
    if vps is not None:
        return True
    tg_row = await db.get(Setting, "tg_notify_config")
    if tg_row and tg_row.value:
        try:
            wl = (json.loads(tg_row.value) or {}).get("whitelist_ids") or []
            if any(str(x).strip() == str(tg_id) for x in wl):
                return True
        except Exception:
            pass
    return False


async def _collect_bot_tokens(db: AsyncSession) -> list[str]:
    tokens: list[str] = []
    env_tok = os.environ.get("BOT_TOKEN", "").strip()
    if env_tok:
        tokens.append(env_tok)
    tg_row = await db.get(Setting, "tg_notify_config")
    if tg_row and tg_row.value:
        try:
            tok = str((json.loads(tg_row.value) or {}).get("bot_token") or "").strip()
            if tok and tok not in tokens:
                tokens.append(tok)
        except Exception:
            pass
    return tokens


def _verify_telegram_init_data(init_data: str, bot_tokens: list[str]) -> tuple[dict | None, bool]:
    pairs = parse_qsl(init_data or "", keep_blank_values=True)
    if not pairs:
        return None, False
    data_map = {k: v for k, v in pairs}
    recv_hash = data_map.pop("hash", "")
    user_obj = None
    if "user" in data_map:
        try:
            user_obj = json.loads(data_map["user"])
        except Exception:
            user_obj = None
    if not user_obj or not user_obj.get("id"):
        return None, False
    if not bot_tokens:
        return user_obj, True
    if not recv_hash:
        return user_obj, False
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(data_map.items()))
    for tok in bot_tokens:
        secret = hmac.new(b"WebAppData", tok.encode("utf-8"), hashlib.sha256).digest()
        calc = hmac.new(secret, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if hmac.compare_digest(calc, recv_hash):
            return user_obj, True
    return user_obj, False


class MiniAppLoginRequest(BaseModel):
    init_data: str


@router.get("/auth/miniapp-check")
async def miniapp_check(
    telegram_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Проверяет, привязан ли Telegram-аккаунт к этому Worker/VPS (для показа кнопки Mini App в боте)."""
    linked = await _is_telegram_linked(db, telegram_id)
    return {
        "linked": linked,
        "telegram_id": telegram_id,
        "miniapp_path": "/miniapp/",
    }


@router.post("/auth/miniapp-login")
async def miniapp_login(
    body: MiniAppLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Авторизует Telegram Mini App по initData, если Telegram аккаунт привязан к Worker/VPS."""
    tokens = await _collect_bot_tokens(db)
    user_obj, sig_ok = _verify_telegram_init_data(body.init_data, tokens)
    if not user_obj:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Некорректные данные Telegram Mini App")
    if not sig_ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Подпись Telegram initData не прошла проверку")

    tg_id = int(user_obj["id"])
    if not await _is_telegram_linked(db, tg_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Этот Telegram аккаунт не привязан. Сначала войдите в ПК-приложение и привяжите Telegram.",
        )

    access_token = create_access_token(subject=f"tg:{tg_id}")
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "telegram_id": tg_id,
        "telegram_username": user_obj.get("username") or user_obj.get("first_name") or "",
    }

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.models import AutoReplyRule, ChatCache, FunPayAccount
from app.security import require_worker_auth
from app.sockets import sio

router = APIRouter(
    prefix="/api/chats",
    tags=["chats"],
    dependencies=[Depends(require_worker_auth)],
)


class ChatItem(BaseModel):
    chat_id: int
    name: str
    last_message: str
    unread: bool


class ChatMessageItem(BaseModel):
    id: str
    author: str
    text: str
    by_bot: bool = False


class SendMessageRequest(BaseModel):
    text: str


class AutoReplyRuleRequest(BaseModel):
    keyword: str
    response_text: str
    is_active: bool = True


class AutoReplyRuleResponse(BaseModel):
    id: int
    keyword: str
    response_text: str
    is_active: bool


async def _get_active_fp_account(db: AsyncSession) -> FunPayAccount:
    result = await db.execute(
        select(FunPayAccount).where(FunPayAccount.worker_key == settings.worker_key)
    )
    acc = result.scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Активный аккаунт FunPay не подключён",
        )
    return acc


def _sync_chats_from_funpay(golden_key: str, user_agent: str) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    chats = account.request_chats() or []
    return [
        {
            "chat_id": int(getattr(c, "id", 0)),
            "name": str(getattr(c, "name", "") or ""),
            "last_message": str(getattr(c, "last_message_text", "") or ""),
            "unread": bool(getattr(c, "unread", False)),
        }
        for c in chats[:40]
        if getattr(c, "id", None)
    ]


def _fetch_chat_history_sync(golden_key: str, user_agent: str, chat_id: int) -> list[dict]:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    messages = account.get_chat_history(chat_id) or []
    return [
        {
            "id": str(getattr(m, "id", "")),
            "author": str(getattr(m, "author", "") or ""),
            "text": str(getattr(m, "text", "") or ""),
            "by_bot": bool(getattr(m, "author_id", None) == account.id),
        }
        for m in messages
    ]


def _send_chat_message_sync(golden_key: str, user_agent: str, chat_id: int, text: str) -> None:
    from FunPayAPI import Account  # noqa: PLC0415

    account = Account(golden_key, user_agent=user_agent)
    account.get()
    account.send_message(chat_id, text)


@router.get("", response_model=list[ChatItem])
async def list_chats(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> list[ChatItem]:
    if not refresh:
        cached = get_cache("chats", max_age_seconds=30.0)
        if cached is not None:
            return [ChatItem(**item) for item in cached]

    acc = await _get_active_fp_account(db)
    raw_chats = await asyncio.to_thread(
        _sync_chats_from_funpay, acc.golden_key, acc.user_agent
    )
    now = datetime.now(timezone.utc)

    for item in raw_chats:
        res = await db.execute(
            select(ChatCache).where(ChatCache.chat_id == item["chat_id"])
        )
        cached = res.scalar_one_or_none()
        if cached is None:
            db.add(
                ChatCache(
                    chat_id=item["chat_id"],
                    name=item["name"],
                    last_message=item["last_message"],
                    unread=item["unread"],
                    updated_at=now,
                )
            )
        else:
            cached.name = item["name"]
            cached.last_message = item["last_message"]
            cached.unread = item["unread"]
            cached.updated_at = now

    await db.commit()
    set_cache("chats", raw_chats)
    return [ChatItem(**item) for item in raw_chats]


@router.get("/{chat_id}/messages", response_model=list[ChatMessageItem])
async def get_chat_messages(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[ChatMessageItem]:
    acc = await _get_active_fp_account(db)
    messages = await asyncio.to_thread(
        _fetch_chat_history_sync, acc.golden_key, acc.user_agent, chat_id
    )
    return [ChatMessageItem(**m) for m in messages]


@router.post("/{chat_id}/send")
async def send_chat_message(
    chat_id: int,
    body: SendMessageRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    text = body.text.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Текст сообщения не может быть пустым",
        )

    acc = await _get_active_fp_account(db)
    await asyncio.to_thread(
        _send_chat_message_sync, acc.golden_key, acc.user_agent, chat_id, text
    )
    await sio.emit(
        "chat_message",
        {"chat_id": chat_id, "author": acc.funpay_username, "text": text, "by_bot": True},
    )
    return {"status": "sent"}


@router.get("/autoreply/rules", response_model=list[AutoReplyRuleResponse])
async def list_autoreply_rules(
    db: AsyncSession = Depends(get_db),
) -> list[AutoReplyRuleResponse]:
    res = await db.execute(select(AutoReplyRule))
    return [
        AutoReplyRuleResponse(
            id=r.id,
            keyword=r.keyword,
            response_text=r.response_text,
            is_active=r.is_active,
        )
        for r in res.scalars().all()
    ]


@router.post("/autoreply/rules", response_model=AutoReplyRuleResponse)
async def create_autoreply_rule(
    body: AutoReplyRuleRequest,
    db: AsyncSession = Depends(get_db),
) -> AutoReplyRuleResponse:
    rule = AutoReplyRule(
        keyword=body.keyword.strip(),
        response_text=body.response_text.strip(),
        is_active=body.is_active,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return AutoReplyRuleResponse(
        id=rule.id,
        keyword=rule.keyword,
        response_text=rule.response_text,
        is_active=rule.is_active,
    )


@router.delete("/autoreply/rules/{rule_id}")
async def delete_autoreply_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    rule = await db.get(AutoReplyRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Правило не найдено")
    await db.delete(rule)
    await db.commit()
    return {"status": "deleted"}

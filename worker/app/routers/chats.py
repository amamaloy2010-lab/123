import asyncio
from datetime import datetime, timezone
import re
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import get_cache, set_cache
from app.config import settings
from app.database import get_db
from app.funpay_session import (
    FunPayUnavailable,
    get_fp_account,
    get_fp_direct_session,
    get_fp_http_session,
    invalidate_fp_account,
)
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
    image_link: str | None = None
    by_bot: bool = False
    date_label: str = ""
    time: str = ""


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


def _parse_runner_chat_bookmarks(html_str: str) -> list[dict]:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(html_str or "", "html.parser")
    parsed: list[dict] = []
    for el in soup.find_all("a", {"class": "contact-item"})[:50]:
        raw_id = el.get("data-id")
        if not raw_id or not str(raw_id).isdigit():
            continue
        name_el = el.find("div", {"class": "media-user-name"})
        msg_el = el.find("div", {"class": "contact-item-message"})
        classes = [c.lower() for c in (el.get("class") or [])]
        parsed.append(
            {
                "chat_id": int(raw_id),
                "name": name_el.get_text(" ", strip=True) if name_el else f"Чат #{raw_id}",
                "last_message": msg_el.get_text(" ", strip=True) if msg_el else "",
                "unread": "unread" in classes,
                "last_msg_id": str(el.get("data-node-msg") or ""),
            }
        )
    return parsed


def _parse_chat_msg_items(
    items: list[Any],
    uid: int | None,
    uname: str | None,
) -> list[dict]:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    result: list[dict] = []
    last_author = "Собеседник"
    last_by_bot = False
    last_date_label = ""
    last_time = ""
    my_id_str = f"/{uid}/" if uid else ""
    my_name = (uname or "").lower()

    for raw_item in items:
        item = raw_item
        if isinstance(raw_item, dict):
            html_part = str(raw_item.get("html") or "")
            if not html_part:
                continue
            item = BeautifulSoup(html_part, "html.parser").find("div", {"class": "chat-msg-item"}) or BeautifulSoup(html_part, "html.parser")
            mid = str(raw_item.get("id") or item.get("id") or "").replace("message-", "") or str(len(result) + 1)
        else:
            mid = str(item.get("id") or "").replace("message-", "") or str(len(result) + 1)

        date_sep = item.find("div", {"class": "chat-message-list-date"})
        if date_sep:
            last_date_label = date_sep.get_text(" ", strip=True)

        msg_time_el = item.find(["div", "span"], {"class": "chat-msg-date"})
        if msg_time_el:
            raw_title = str(msg_time_el.get("title") or "")
            raw_txt = msg_time_el.get_text(" ", strip=True)
            m_t = re.search(r"(\d{1,2}:\d{2})", raw_title) or re.search(r"(\d{1,2}:\d{2})", raw_txt)
            if m_t:
                t_val = m_t.group(1)
                last_time = t_val if len(t_val) == 5 else f"0{t_val}"
        msg_time = last_time

        head = item.find("div", {"class": "media-user-name"})
        if head:
            author_link = head.find("a", {"class": "chat-msg-author-link"})
            if author_link:
                last_author = author_link.get_text(" ", strip=True)
                href = str(author_link.get("href") or "")
                last_by_bot = bool(my_id_str and my_id_str in href) or (
                    bool(my_name) and last_author.lower() == my_name
                )
            else:
                head_copy = BeautifulSoup(str(head), "html.parser")
                for rm in head_copy.find_all(["div", "span"], {"class": ["chat-msg-date"]}):
                    rm.decompose()
                raw_author = head_copy.get_text(" ", strip=True)
                last_author = raw_author or "FunPay"
                last_by_bot = bool(my_name) and last_author.lower() == my_name

        img_el = item.find("a", {"class": "chat-img-link"}) or item.find("img", {"class": "chat-img"})
        img_url = None
        if img_el:
            img_url = img_el.get("href") or img_el.get("src")
            if img_url and str(img_url).startswith("/"):
                img_url = f"https://funpay.com{img_url}"

        text_el = item.find("div", {"class": "chat-msg-text"}) or item.find("div", {"class": "chat-msg-body"})
        msg_text = text_el.get_text(" ", strip=True) if text_el else ""
        if not msg_text and img_url:
            msg_text = "[Изображение]"

        result.append(
            {
                "id": mid,
                "author": last_author,
                "text": msg_text,
                "image_link": str(img_url) if img_url else None,
                "by_bot": last_by_bot,
                "date_label": last_date_label,
                "time": msg_time,
            }
        )
    return result


def _sync_chats_from_funpay(golden_key: str, user_agent: str) -> list[dict]:
    import json  # noqa: PLC0415

    try:
        sess, csrf, uid, uname = get_fp_http_session(golden_key, user_agent)
    except FunPayUnavailable:
        sess, uid = get_fp_direct_session(golden_key, user_agent)
        csrf, uname = "", ""
    # 1. Быстрый AJAX-запрос через /runner/ (без скачивания тяжёлого HTML /chat/)
    if csrf and uid:
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
            "referer": "https://funpay.com/",
        }
        payload = {
            "objects": json.dumps([{"type": "chat_bookmarks", "id": uid, "tag": "00000000", "data": False}]),
            "request": False,
            "csrf_token": csrf,
        }
        r = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=15)
        if r.status_code in (401, 403):
            sess, csrf, uid, uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
            payload["csrf_token"] = csrf
            r = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=15)
        if r.status_code == 200:
            j = r.json() or {}
            for obj in j.get("objects") or []:
                if obj.get("type") == "chat_bookmarks" and isinstance(obj.get("data"), dict):
                    html_str = str(obj["data"].get("html") or "")
                    if html_str:
                        return _parse_runner_chat_bookmarks(html_str)
        elif r.status_code == 429:
            r.raise_for_status()

    # 2. Fallback на /chat/, если /runner/ не отдал chat_bookmarks
    resp = sess.get("https://funpay.com/chat/", timeout=15)
    if resp.status_code in (401, 403):
        sess, _csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
        resp = sess.get("https://funpay.com/chat/", timeout=15)
    resp.raise_for_status()
    return _parse_runner_chat_bookmarks(resp.text)


def _fetch_chat_history_sync(golden_key: str, user_agent: str, chat_id: int) -> list[dict]:
    import json  # noqa: PLC0415
    from bs4 import BeautifulSoup  # noqa: PLC0415

    sess, csrf, uid, uname = get_fp_http_session(golden_key, user_agent)
    # 1. Быстрый AJAX-запрос истории через /runner/ (chat_node) вместо полного HTML /chat/?node=...
    if csrf:
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
            "referer": f"https://funpay.com/chat/?node={chat_id}",
        }
        payload = {
            "objects": json.dumps([
                {
                    "type": "chat_node",
                    "id": chat_id,
                    "tag": "00000000",
                    "data": {"node": chat_id, "last_message": -1, "content": ""},
                }
            ]),
            "request": False,
            "csrf_token": csrf,
        }
        r = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=15)
        if r.status_code in (401, 403):
            sess, csrf, uid, uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
            payload["csrf_token"] = csrf
            r = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=15)
        if r.status_code == 200:
            j = r.json() or {}
            objs = j.get("objects") or []
            if objs and isinstance(objs[0].get("data"), dict):
                raw_msgs = objs[0]["data"].get("messages") or []
                if raw_msgs:
                    return _parse_chat_msg_items(raw_msgs, uid, uname)
                return []
        elif r.status_code == 429:
            r.raise_for_status()

    # 2. Fallback на HTML-страницу /chat/?node={chat_id}
    resp = sess.get(f"https://funpay.com/chat/?node={chat_id}", timeout=15)
    if resp.status_code in (401, 403):
        sess, _csrf, uid, uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
        resp = sess.get(f"https://funpay.com/chat/?node={chat_id}", timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    return _parse_chat_msg_items(soup.find_all("div", {"class": "chat-msg-item"}), uid, uname)


def _send_chat_message_sync(
    golden_key: str,
    user_agent: str,
    chat_id: int,
    text: str,
    image_id: int | None = None,
) -> None:
    import json  # noqa: PLC0415

    try:
        sess, csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent)
    except FunPayUnavailable:
        sess, _ = get_fp_direct_session(golden_key, user_agent)
        csrf = ""
        try:
            r_chat = sess.get(f"https://funpay.com/chat/?node={chat_id}", timeout=15)
            m_csrf = re.search(r'"csrf-token"\s*:\s*"([^"]+)"', r_chat.text)
            if m_csrf:
                csrf = m_csrf.group(1)
        except Exception:
            pass
    chat_url = f"https://funpay.com/chat/?node={chat_id}"
    data_payload: dict[str, object] = {
        "node": chat_id,
        "last_message": -1,
        "content": "" if image_id is not None else text,
    }
    if image_id is not None:
        data_payload["image_id"] = int(image_id)
    req_obj = {
        "action": "chat_message",
        "data": data_payload,
    }
    objs = [
        {
            "type": "chat_node",
            "id": chat_id,
            "tag": "00000000",
            "data": {"node": chat_id, "last_message": -1, "content": ""},
        }
    ]
    headers = {
        "accept": "*/*",
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
        "origin": "https://funpay.com",
        "referer": chat_url,
    }
    payload = {
        "objects": json.dumps(objs),
        "request": json.dumps(req_obj),
        "csrf_token": csrf,
    }
    resp = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=20)
    if resp.status_code == 400 or resp.status_code == 403:
        sess, csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
        payload["csrf_token"] = csrf
        resp = sess.post("https://funpay.com/runner/", headers=headers, data=payload, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    action_resp = data.get("response")
    if isinstance(action_resp, dict) and action_resp.get("error"):
        raise ValueError(str(action_resp["error"]))


def _upload_chat_image_sync(
    golden_key: str,
    user_agent: str,
    filename: str,
    data_bytes: bytes,
    content_type: str = "image/png",
) -> int:
    sess, _csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent)
    headers = {
        "accept": "*/*",
        "x-requested-with": "XMLHttpRequest",
        "origin": "https://funpay.com",
        "referer": "https://funpay.com/chat/",
    }
    files = {"file": (filename or "image.png", data_bytes, content_type or "image/png")}
    resp = sess.post(
        "https://funpay.com/file/addChatImage",
        headers=headers,
        files=files,
        data={"file_id": "0"},
        timeout=25,
    )
    if resp.status_code in (401, 403):
        sess, _csrf, _uid, _uname = get_fp_http_session(golden_key, user_agent, force_refresh=True)
        resp = sess.post(
            "https://funpay.com/file/addChatImage",
            headers=headers,
            files=files,
            data={"file_id": "0"},
            timeout=25,
        )
    if resp.status_code == 400:
        msg = ""
        try:
            msg = str(resp.json().get("msg") or "")
        except Exception:
            pass
        raise ValueError(msg or "FunPay отклонил загрузку изображения")
    resp.raise_for_status()
    file_id = resp.json().get("fileId")
    if not file_id:
        raise ValueError("FunPay не вернул ID загруженного изображения")
    return int(file_id)


def _find_chat_by_username_sync(golden_key: str, user_agent: str, username: str) -> int | None:
    target = username.strip().lower()
    if not target:
        return None
    cached = get_cache("chats") or []
    for c in cached:
        if isinstance(c, dict) and str(c.get("name") or "").strip().lower() == target and c.get("chat_id"):
            return int(c["chat_id"])
    try:
        chats = _sync_chats_from_funpay(golden_key, user_agent)
        for c in chats:
            if c["name"].strip().lower() == target:
                return c["chat_id"]
    except Exception:
        pass
    try:
        account = get_fp_account(golden_key, user_agent)
        chat = account.get_chat_by_name(username, make_request=True)
        return int(getattr(chat, "id", 0)) or None
    except Exception:
        return None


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
    cids = [item["chat_id"] for item in raw_chats]
    existing_map: dict[int, ChatCache] = {}
    if cids:
        rows = (await db.execute(select(ChatCache).where(ChatCache.chat_id.in_(cids)))).scalars().all()
        existing_map = {r.chat_id: r for r in rows}

    for item in raw_chats:
        cached = existing_map.get(item["chat_id"])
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
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
) -> list[ChatMessageItem]:
    if not refresh:
        cached = get_cache(f"chat_msgs_{chat_id}", max_age_seconds=25.0)
        if isinstance(cached, list):
            return [ChatMessageItem(**m) for m in cached]

    acc = await _get_active_fp_account(db)
    messages = await asyncio.to_thread(
        _fetch_chat_history_sync, acc.golden_key, acc.user_agent, chat_id
    )
    set_cache(f"chat_msgs_{chat_id}", messages)
    return [ChatMessageItem(**m) for m in messages]


@router.get("/by-user/{username}")
async def get_chat_by_username(
    username: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    acc = await _get_active_fp_account(db)
    chat_id = await asyncio.to_thread(
        _find_chat_by_username_sync, acc.golden_key, acc.user_agent, username
    )
    if chat_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Чат с пользователем не найден",
        )
    return {"chat_id": chat_id, "username": username}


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


@router.post("/upload-image")
async def upload_chat_image(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> dict:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл пустой")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл больше 8 МБ")
    acc = await _get_active_fp_account(db)
    try:
        image_id = await asyncio.to_thread(
            _upload_chat_image_sync,
            acc.golden_key,
            acc.user_agent,
            file.filename or "image.png",
            raw,
            file.content_type or "image/png",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"image_id": image_id, "placeholder": f"$photo={image_id}"}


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


def _fetch_fp_image_sync(golden_key: str, user_agent: str, url: str) -> tuple[bytes, str]:
    sess, *_ = get_fp_http_session(golden_key, user_agent)
    resp = sess.get(url, headers={"Referer": "https://funpay.com/"}, timeout=15)
    resp.raise_for_status()
    ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
    return resp.content, ctype


@router.get("/image-proxy")
async def proxy_chat_image(url: str, db: AsyncSession = Depends(get_db)) -> Response:
    from urllib.parse import urlparse  # noqa: PLC0415

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not (
        host.endswith("funpay.com") or host.endswith("sfunpay.com")
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Недопустимый URL изображения")
    result = await db.execute(select(FunPayAccount).where(FunPayAccount.is_active.is_(True)))
    acc = result.scalar_one_or_none()
    gk = acc.golden_key if acc else ""
    ua = acc.user_agent if acc else ""
    try:
        data, ctype = await asyncio.to_thread(_fetch_fp_image_sync, gk, ua, url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Не удалось загрузить изображение: {exc}") from exc
    return Response(content=data, media_type=ctype)

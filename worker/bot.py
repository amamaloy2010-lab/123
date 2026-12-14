import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://funpay-target-api.onrender.com").rstrip("/")
MSK_TZ = timezone(timedelta(hours=3))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

dp = Dispatcher()
_bot_username_cache: str = ""
_registered_with_backend: bool = False
_public_version_cache: str = ""
_public_version_ts: float = 0.0


async def _refresh_public_version() -> str:
    global _public_version_cache, _public_version_ts
    import time  # noqa: PLC0415

    now = time.monotonic()
    if _public_version_cache and now - _public_version_ts < 60.0:
        return _public_version_cache
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{BACKEND_URL}/health")
            if resp.status_code == 200:
                ver = str((resp.json() or {}).get("version") or "").strip()
                if ver:
                    _public_version_cache = ver
                    _public_version_ts = now
    except httpx.RequestError:
        pass
    return _public_version_cache


def _miniapp_url() -> str:
    if PUBLIC_URL.startswith("https://"):
        base = f"{PUBLIC_URL.rstrip('/')}/miniapp/"
        return f"{base}?v={_public_version_cache}" if _public_version_cache else base
    return ""


def main_menu_keyboard(include_miniapp: bool = False) -> InlineKeyboardMarkup:
    rows = []
    mini_url = _miniapp_url() if include_miniapp else ""
    if mini_url:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📱 Открыть панель (Mini App)",
                    web_app=WebAppInfo(url=mini_url),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🖥 Установить Worker на VPS",
                callback_data="vps_menu",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _check_miniapp_linked(tg_id: int) -> bool:
    if not tg_id:
        return False
    await _refresh_public_version()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{BACKEND_URL}/api/auth/miniapp-check",
                params={"telegram_id": tg_id},
            )
            if resp.status_code == 200:
                return bool(resp.json().get("linked"))
    except httpx.RequestError:
        pass
    return False


async def _sync_user_menu_button(bot: Bot, chat_id: int, linked: bool) -> None:
    mini_url = _miniapp_url()
    if not linked or not mini_url:
        return
    try:
        await bot.set_chat_menu_button(
            chat_id=chat_id,
            menu_button=MenuButtonWebApp(
                text="📱 Панель",
                web_app=WebAppInfo(url=mini_url),
            ),
        )
    except Exception as exc:
        logger.debug("set_chat_menu_button skipped for %s: %s", chat_id, exc)


def auth_confirm_keyboard(code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить",
                    callback_data=f"confirm_auth:{code}",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=f"cancel_auth:{code}",
                ),
            ]
        ]
    )


def vps_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚡ Сгенерировать код установки",
                    callback_data="vps_gen_code",
                )
            ],
            [
                InlineKeyboardButton(
                    text="← Назад",
                    callback_data="main_menu",
                )
            ],
        ]
    )


def vps_code_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Получить новый код",
                    callback_data="vps_gen_code",
                )
            ],
            [
                InlineKeyboardButton(
                    text="← Назад",
                    callback_data="vps_menu",
                )
            ],
        ]
    )


async def _register_bot_username(username: str) -> None:
    global _registered_with_backend
    if not username or _registered_with_backend:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{BACKEND_URL}/api/auth/register-bot",
                json={"bot_username": username},
            )
            if resp.status_code == 200:
                _registered_with_backend = True
                logger.info("Registered bot @%s with backend", username)
    except httpx.RequestError:
        logger.debug("Backend not reachable yet during register-bot")


def _auth_confirm_text(code: str) -> str:
    now_msk = datetime.now(MSK_TZ).strftime("%d.%m.%Y %H:%M:%S МСК")
    return (
        "🔐 <b>Подтвердите вход в My FunPay Target</b>\n\n"
        "Куда входят: <b>приложение My FunPay Target (Desktop)</b>\n"
        f"Код: <code>{code}</code> — сверьте с кодом на своём экране\n"
        f"Когда запрошен: {now_msk}\n"
        "Устройство: Windows · Target Desktop\n\n"
        "После подтверждения это устройство получит доступ к управлению "
        "вашими воркерами, аккаунтами FunPay и плагинами.\n\n"
        "⚠️ <b>Если вы не начинали вход сами — нажмите «Отмена»</b>, "
        "никому не пересылайте коды и ссылки входа."
    )


def _vps_intro_text() -> str:
    return (
        "<b>Worker на VPS</b>\n\n"
        "Сервер нужен, чтобы <b>My FunPay Target</b> работал 24/7 без вашего ПК.\n\n"
        "<b>Минимум:</b> Ubuntu 22.04+ или Debian 11+, 1 GB RAM.\n\n"
        "Нажмите кнопку ниже, чтобы получить одноразовый код установки "
        "(действует 10 минут)."
    )


def _welcome_text() -> str:
    return (
        "<b>My FunPay Target</b>\n\n"
        "Выберите действие. Если у вас есть код входа из приложения — "
        "просто отправьте его сюда."
    )


async def _send_auth_confirmation(message: Message, raw_code: str) -> None:
    cleaned = "".join(raw_code.split())
    if not cleaned.isdigit() or len(cleaned) != 6:
        await message.answer("❌ Отправьте 6-значный числовой код из приложения.")
        return

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{BACKEND_URL}/api/auth/check-status/{cleaned}")
    except httpx.RequestError:
        await message.answer(
            f"⚠️ Сервер недоступен (<code>{BACKEND_URL}</code>). Попробуйте позже."
        )
        return

    if resp.status_code != 200 or resp.json().get("status") != "pending":
        await message.answer("❌ Код не найден или уже истёк. Запросите новый в приложении.")
        return

    await message.answer(
        _auth_confirm_text(cleaned),
        reply_markup=auth_confirm_keyboard(cleaned),
    )


@dp.startup()
async def on_startup(bot: Bot) -> None:
    global _bot_username_cache
    me = await bot.get_me()
    _bot_username_cache = me.username or ""
    logger.info("Bot started as @%s", _bot_username_cache)
    await _register_bot_username(_bot_username_cache)


@dp.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject) -> None:
    await _register_bot_username(_bot_username_cache)
    args = (command.args or "").strip()

    if args.startswith("auth_"):
        code = args[len("auth_") :].strip()
        await _send_auth_confirmation(message, code)
        return

    if args == "vps":
        await message.answer(_vps_intro_text(), reply_markup=vps_menu_keyboard())
        return

    uid = message.from_user.id if message.from_user else 0
    linked = await _check_miniapp_linked(uid)
    if linked and message.bot and uid:
        await _sync_user_menu_button(message.bot, uid, True)
    await message.answer(_welcome_text(), reply_markup=main_menu_keyboard(include_miniapp=linked))


@dp.message(Command("app", "panel", "miniapp"))
async def cmd_miniapp(message: Message) -> None:
    uid = message.from_user.id if message.from_user else 0
    linked = await _check_miniapp_linked(uid)
    mini_url = _miniapp_url()
    if not linked or not mini_url:
        await message.answer(
            "🔗 Сначала войдите через этот Telegram-аккаунт в ПК-приложении <b>FunPay Target</b> — "
            "после привязки здесь сразу появится кнопка Mini App."
        )
        return
    if message.bot and uid:
        await _sync_user_menu_button(message.bot, uid, True)
    await message.answer(
        "📱 Нажмите кнопку ниже, чтобы открыть панель управления (полностью синхронизирована с ПК):",
        reply_markup=main_menu_keyboard(include_miniapp=True),
    )


@dp.message(Command("vps"))
async def cmd_vps(message: Message) -> None:
    await _register_bot_username(_bot_username_cache)
    await message.answer(_vps_intro_text(), reply_markup=vps_menu_keyboard())


@dp.message(Command("pay"))
async def cmd_pay(message: Message) -> None:
    user = message.from_user
    if user is None:
        return

    worker_key = f"tg_{user.id}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{BACKEND_URL}/api/license/activate",
                json={
                    "worker_key": worker_key,
                    "days": 30,
                    "user_telegram_id": user.id,
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError:
        await message.answer("⚠️ Не удалось активировать подписку. Сервер недоступен.")
        return

    expires_raw = str(data.get("expires_at", ""))[:10]
    await message.answer(
        f"✅ Оплата прошла (Тестовый режим). Подписка активна до <code>{expires_raw}</code>"
    )


@dp.message(Command("status"))
async def cmd_status(message: Message) -> None:
    user = message.from_user
    if user is None:
        return

    worker_key = f"tg_{user.id}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{BACKEND_URL}/api/license/check",
                params={"worker_key": worker_key, "telegram_id": user.id},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError:
        await message.answer("⚠️ Не удалось проверить статус. Сервер недоступен.")
        return

    active = data.get("active", False)
    expires_raw = str(data.get("expires_at") or "—")[:10]
    msg = data.get("message", "")
    if active:
        await message.answer(
            f"🟢 <b>Подписка активна</b>\n"
            f"Режим: <code>{msg}</code>\n"
            f"Действует до: <code>{expires_raw}</code>"
        )
    else:
        await message.answer(
            "🔴 <b>Подписка не активна</b>\n"
            "Используйте /pay для тестовой активации на 30 дней."
        )


@dp.callback_query(F.data.startswith("confirm_auth:"))
async def cb_confirm_auth(callback: CallbackQuery) -> None:
    code = callback.data.split(":", 1)[1]
    user = callback.from_user

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{BACKEND_URL}/api/auth/verify-code",
                json={
                    "code": code,
                    "telegram_id": user.id,
                    "telegram_username": user.username,
                },
            )
    except httpx.RequestError:
        await callback.answer("Сервер недоступен", show_alert=True)
        return

    if resp.status_code == 200:
        await callback.answer("Вход подтверждён!")
        if callback.bot and user:
            await _sync_user_menu_button(callback.bot, user.id, True)
        if callback.message:
            await callback.message.edit_text(
                "✅ <b>Вход подтверждён!</b>\n\n"
                "Возвращайтесь в приложение <b>My FunPay Target</b> — "
                "экран обновится автоматически.\n\n"
                "📱 Также вы можете управлять ботом и плагинами прямо с телефона через <b>Mini App</b> ниже:",
                reply_markup=main_menu_keyboard(include_miniapp=True),
            )
    else:
        await callback.answer("Код истёк или уже использован", show_alert=True)
        if callback.message:
            await callback.message.edit_text(
                "❌ Неверный или устаревший код. Запросите новый код в приложении."
            )


@dp.callback_query(F.data.startswith("cancel_auth:"))
async def cb_cancel_auth(callback: CallbackQuery) -> None:
    code = callback.data.split(":", 1)[1]
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{BACKEND_URL}/api/auth/cancel-code",
                json={"code": code},
            )
    except httpx.RequestError:
        pass

    await callback.answer("Вход отменён")
    if callback.message:
        await callback.message.edit_text(
            "❌ <b>Вход отменён.</b>\n\n"
            "Если это были не вы, устройство не получит доступ."
        )


@dp.callback_query(F.data == "main_menu")
async def cb_main_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    uid = callback.from_user.id if callback.from_user else 0
    linked = await _check_miniapp_linked(uid)
    if linked and callback.bot and uid:
        await _sync_user_menu_button(callback.bot, uid, True)
    if callback.message:
        await callback.message.edit_text(
            _welcome_text(),
            reply_markup=main_menu_keyboard(include_miniapp=linked),
        )


@dp.callback_query(F.data == "vps_menu")
async def cb_vps_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            _vps_intro_text(),
            reply_markup=vps_menu_keyboard(),
        )


@dp.callback_query(F.data == "vps_gen_code")
async def cb_vps_gen_code(callback: CallbackQuery) -> None:
    await _register_bot_username(_bot_username_cache)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{BACKEND_URL}/api/vps/install-code",
                json={"telegram_id": callback.from_user.id},
            )
            resp.raise_for_status()
            code = resp.json()["code"]
    except httpx.HTTPError:
        await callback.answer("Не удалось связаться с сервером", show_alert=True)
        return

    await callback.answer("Код установки создан")
    text = (
        "<b>Код для установки</b>\n\n"
        "1. Подключитесь к VPS по SSH.\n"
        "2. Выполните одну команду (код уже встроен, вводить ничего не нужно):\n"
        f"<pre>curl -fsSL {PUBLIC_URL}/install.sh | sudo bash -s -- --code {code}</pre>\n"
        f"Код <code>{code}</code> действует 10 минут. Если истёк — нажмите «Получить новый код»."
    )
    if callback.message:
        await callback.message.edit_text(text, reply_markup=vps_code_keyboard())


@dp.message(F.text)
async def handle_code(message: Message) -> None:
    await _register_bot_username(_bot_username_cache)
    await _send_auth_confirmation(message, message.text or "")


async def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN == "your_telegram_bot_token_here":
        raise RuntimeError(
            "Укажите реальный BOT_TOKEN от @BotFather в файле worker/.env"
        )

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

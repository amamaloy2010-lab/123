import asyncio
import json
import os
from pathlib import Path
import webbrowser

import flet as ft
import httpx

API_BASE_URL = os.getenv("TARGET_API_URL", "https://funpay-target-api.onrender.com").rstrip("/")
SESSION_FILE = Path.home() / ".funpay_target_session.json"

BG_MAIN = "#09090B"
BG_RAIL = "#0D0D0F"
BG_CARD = "#111114"
BG_ELEVATED = "#18181B"
BORDER_SUBTLE = "#232329"
ACCENT_INDIGO = "#22C55E"
ACCENT_CYAN = "#38BDF8"
ACCENT_EMERALD = "#22C55E"
ACCENT_AMBER = "#F59E0B"
ACCENT_ROSE = "#EF4444"
TEXT_PRIMARY = "#FAFAFA"
TEXT_SECONDARY = "#A1A1AA"
TEXT_MUTED = "#71717A"


async def main(page: ft.Page) -> None:
    page.title = "My FunPay Target"
    page.bgcolor = BG_MAIN
    page.theme_mode = ft.ThemeMode.DARK
    page.window.width = 1200
    page.window.height = 780
    page.padding = 0

    clipboard = ft.Clipboard()

    state = {
        "stage": "auth",  # "auth" | "worker" | "welcome" | "dashboard"
        "nav": "home",    # "home" | "orders" | "messages" | "plugins" | "accounts" | "settings"
        "acc_tab": "overview",  # "overview" | "lots" | "chats" | "orders" | "logs" | "settings"
        "tg_verified": False,
        "tg_username": None,
        "worker_connected": False,
        "worker_url": API_BASE_URL,
        "token": None,
        "backend_online": False,
        "bot_username": "",
        "code": "",
        "deep_link": None,
        "expires_in": 300,
        "worker_mode": "token",  # "token" | "direct"
        "poll_task": None,
        "timer_task": None,
        "sio_task": None,
        "sync_task": None,
        "funpay_profile": None,
        "funpay_golden_key": None,
        "funpay_rebind": False,
        "selected_chat_id": None,
        "stats_period": "week",
        "stats_data": None,
        "live_logs": [],
        "lots_cache": None,
        "orders_cache": None,
        "chats_cache": None,
        "plugins_cache": None,
        "accounts_cache": None,
        "auto_bump_cache": False,
        "license_active_cache": True,
        "dash_shell": None,
        "dash_sidebar_box": None,
        "dash_body_col": None,
    }

    def cancel_tasks() -> None:
        current = asyncio.current_task()
        for key in ("poll_task", "timer_task", "sio_task", "sync_task"):
            task = state.get(key)
            if task is not None and task is not current and not task.done():
                task.cancel()
            state[key] = None

    def save_session() -> None:
        try:
            SESSION_FILE.write_text(
                json.dumps(
                    {
                        "tg_verified": state["tg_verified"],
                        "tg_username": state["tg_username"],
                        "worker_connected": state["worker_connected"],
                        "worker_url": state["worker_url"],
                        "token": state["token"],
                        "funpay_golden_key": state["funpay_golden_key"],
                        "funpay_profile": state["funpay_profile"],
                        "lots_cache": state["lots_cache"],
                        "chats_cache": state["chats_cache"],
                        "orders_cache": state["orders_cache"],
                        "stats_data": state["stats_data"],
                    }
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def load_session() -> None:
        try:
            if not SESSION_FILE.is_file():
                return
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            state["tg_verified"] = bool(data.get("tg_verified", False))
            state["tg_username"] = data.get("tg_username")
            state["worker_connected"] = bool(data.get("worker_connected", False))
            if data.get("worker_url"):
                state["worker_url"] = data["worker_url"]
            state["token"] = data.get("token")
            state["funpay_golden_key"] = data.get("funpay_golden_key")
            state["funpay_profile"] = data.get("funpay_profile")
            if data.get("lots_cache") is not None:
                state["lots_cache"] = data["lots_cache"]
            if data.get("chats_cache") is not None:
                state["chats_cache"] = data["chats_cache"]
            if data.get("orders_cache") is not None:
                state["orders_cache"] = data["orders_cache"]
            if data.get("stats_data") is not None:
                state["stats_data"] = data["stats_data"]
        except Exception:
            pass

    def clear_session() -> None:
        try:
            SESSION_FILE.unlink(missing_ok=True)
        except Exception:
            pass

    http_client = httpx.AsyncClient(
        timeout=15.0,
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )

    def format_time(seconds: int) -> str:
        seconds = max(0, seconds)
        mins, secs = divmod(seconds, 60)
        return f"{mins}:{secs:02d}"

    async def refresh_api_status() -> None:
        online = False
        bot_name = ""
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                h = await client.get(f"{API_BASE_URL}/health")
                online = h.status_code == 200
                if online:
                    b = await client.get(f"{API_BASE_URL}/api/auth/bot-info")
                    if b.status_code == 200:
                        bot_name = b.json().get("bot_username", "")
        except httpx.RequestError:
            online = False

        state["backend_online"] = online
        if bot_name:
            state["bot_username"] = bot_name

    # =========================================================================
    # ONBOARDING SHELL (STEPS 1-2)
    # =========================================================================
    def build_onboarding_rail() -> ft.Container:
        def step_row(num: str, title: str, sub: str, target_stage: str, done: bool) -> ft.Container:
            is_active = state["stage"] == target_stage
            badge_bg = (
                ACCENT_EMERALD if done else (ACCENT_INDIGO if is_active else BG_ELEVATED)
            )
            badge_border = (
                ACCENT_EMERALD if done else (ACCENT_INDIGO if is_active else BORDER_SUBTLE)
            )
            badge_inner = (
                ft.Icon(ft.Icons.CHECK, size=14, color=TEXT_PRIMARY)
                if done
                else ft.Text(
                    num,
                    size=11,
                    weight=ft.FontWeight.BOLD,
                    color=TEXT_PRIMARY if is_active else TEXT_SECONDARY,
                )
            )

            can_click = (
                (target_stage == "auth" and not state["tg_verified"])
                or (target_stage == "worker" and state["tg_verified"])
            )

            async def on_click(_: ft.ControlEvent) -> None:
                if not can_click or state["stage"] == target_stage:
                    return
                if target_stage == "auth":
                    await render_auth_stage()
                elif target_stage == "worker":
                    await render_worker_stage()

            return ft.Container(
                bgcolor=BG_ELEVATED if is_active else "transparent",
                border=ft.Border.all(1, ACCENT_INDIGO if is_active else "transparent"),
                border_radius=12,
                padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                on_click=on_click if can_click else None,
                content=ft.Row(
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=28,
                            height=28,
                            border_radius=8,
                            bgcolor=badge_bg,
                            border=ft.Border.all(1, badge_border),
                            alignment=ft.Alignment.CENTER,
                            content=badge_inner,
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    title,
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                    color=TEXT_PRIMARY if (is_active or done) else TEXT_SECONDARY,
                                ),
                                ft.Text(sub, size=11, color=TEXT_MUTED),
                            ],
                        ),
                    ],
                ),
            )

        bot_label = (
            f"@{state['bot_username']}" if state["bot_username"] else "Бот не подключён"
        )
        bot_dot = ACCENT_CYAN if state["bot_username"] else ACCENT_AMBER
        api_dot = ACCENT_EMERALD if state["backend_online"] else ACCENT_ROSE
        api_label = "Render API • онлайн" if state["backend_online"] else "Render API • офлайн"

        return ft.Container(
            width=270,
            bgcolor=BG_RAIL,
            border=ft.Border.only(right=ft.BorderSide(1, BORDER_SUBTLE)),
            padding=ft.Padding.symmetric(horizontal=18, vertical=24),
            content=ft.Column(
                expand=True,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Column(
                        spacing=28,
                        controls=[
                            ft.Row(
                                spacing=12,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        width=38,
                                        height=38,
                                        border_radius=10,
                                        bgcolor=ACCENT_INDIGO,
                                        alignment=ft.Alignment.CENTER,
                                        content=ft.Icon(
                                            ft.Icons.TRACK_CHANGES,
                                            color=TEXT_PRIMARY,
                                            size=20,
                                        ),
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        controls=[
                                            ft.Text(
                                                "My FunPay Target",
                                                size=15,
                                                weight=ft.FontWeight.BOLD,
                                                color=TEXT_PRIMARY,
                                            ),
                                            ft.Text(
                                                "Desktop Client",
                                                size=11,
                                                color=TEXT_MUTED,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Column(
                                spacing=8,
                                controls=[
                                    ft.Text(
                                        "ПОДКЛЮЧЕНИЕ",
                                        size=10,
                                        weight=ft.FontWeight.W_600,
                                        color=TEXT_MUTED,
                                    ),
                                    step_row(
                                        "01",
                                        "Вход в Telegram",
                                        "Подтверждение в боте",
                                        "auth",
                                        state["tg_verified"],
                                    ),
                                    step_row(
                                        "02",
                                        "Подключение Worker",
                                        "VPS токен ft_...",
                                        "worker",
                                        state["worker_connected"],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=12,
                        padding=14,
                        content=ft.Column(
                            spacing=8,
                            controls=[
                                ft.Text(
                                    "СИСТЕМА",
                                    size=10,
                                    weight=ft.FontWeight.W_600,
                                    color=TEXT_MUTED,
                                ),
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Container(width=8, height=8, border_radius=4, bgcolor=api_dot),
                                        ft.Text(api_label, size=11, color=TEXT_SECONDARY),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Container(width=8, height=8, border_radius=4, bgcolor=bot_dot),
                                        ft.Text(bot_label, size=11, color=TEXT_SECONDARY),
                                    ],
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )

    def render_onboarding_shell(card: ft.Control) -> None:
        page.controls.clear()
        page.add(
            ft.Row(
                expand=True,
                spacing=0,
                controls=[
                    build_onboarding_rail(),
                    ft.Container(
                        expand=True,
                        bgcolor=BG_MAIN,
                        padding=ft.Padding.symmetric(horizontal=36, vertical=28),
                        alignment=ft.Alignment.CENTER,
                        content=ft.Column(
                            expand=True,
                            scroll=ft.ScrollMode.AUTO,
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[card],
                        ),
                    ),
                ],
            )
        )
        page.update()


    # =========================================================================
    # STAGE 1: TELEGRAM AUTH (5 MIN TTL + CONFIRM/CANCEL SUPPORT)
    # =========================================================================
    async def render_auth_stage() -> None:
        cancel_tasks()
        state["stage"] = "auth"
        await refresh_api_status()

        pill_dot = ft.Container(width=8, height=8, border_radius=4, bgcolor=ACCENT_AMBER)
        pill_text = ft.Text(
            "Ожидание подтверждения",
            size=12,
            weight=ft.FontWeight.W_500,
            color=ACCENT_AMBER,
        )
        subtitle_text = ft.Text(
            (
                f"Откройте бота @{state['bot_username']} и подтвердите код входа."
                if state["bot_username"]
                else "Запустите Telegram-бота (bot.py) и подтвердите код входа."
            ),
            size=13,
            color=TEXT_SECONDARY,
        )
        timer_text = ft.Text("Истекает через 5:00", size=13, color=TEXT_SECONDARY)
        error_text = ft.Text("", size=12, color=ACCENT_ROSE, visible=False)

        digit_labels = [
            ft.Text(
                "•",
                size=24,
                weight=ft.FontWeight.BOLD,
                color=TEXT_PRIMARY,
                font_family="monospace",
            )
            for _ in range(6)
        ]
        digit_tiles = ft.Row(
            spacing=10,
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=52,
                    height=62,
                    bgcolor=BG_MAIN,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    alignment=ft.Alignment.CENTER,
                    content=lbl,
                )
                for lbl in digit_labels
            ],
        )

        copy_btn = ft.OutlinedButton(
            content="Скопировать",
            icon=ft.Icons.COPY,
            style=ft.ButtonStyle(
                color=TEXT_PRIMARY,
                side=ft.BorderSide(1, BORDER_SUBTLE),
                shape=ft.RoundedRectangleBorder(radius=8),
            ),
        )

        async def copy_code(_: ft.ControlEvent) -> None:
            if not state["code"]:
                return
            await clipboard.set(state["code"])
            copy_btn.content = "Скопировано!"
            copy_btn.update()
            await asyncio.sleep(1.5)
            copy_btn.content = "Скопировать"
            copy_btn.update()

        copy_btn.on_click = copy_code

        def open_telegram_bot(_: ft.ControlEvent) -> None:
            if state["deep_link"]:
                webbrowser.open(state["deep_link"])
                return
            if state["bot_username"]:
                webbrowser.open(f"https://t.me/{state['bot_username']}")
                return
            error_text.value = (
                "Бот не активен: укажите BOT_TOKEN в worker/.env и запустите bot.py."
            )
            error_text.visible = True
            page.update()


        async def countdown_loop() -> None:
            try:
                while state["expires_in"] > 0:
                    await asyncio.sleep(1)
                    state["expires_in"] -= 1
                    timer_text.value = f"Истекает через {format_time(state['expires_in'])}"
                    timer_text.update()
                pill_text.value = "Код истёк"
                pill_text.color = ACCENT_ROSE
                pill_dot.bgcolor = ACCENT_ROSE
                page.update()

            except asyncio.CancelledError:
                pass

        async def poll_status_loop(code: str) -> None:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    while True:
                        await asyncio.sleep(1)
                        try:
                            resp = await client.get(
                                f"{API_BASE_URL}/api/auth/check-status/{code}"
                            )
                            if resp.status_code == 200:
                                data = resp.json()
                                status_val = data.get("status")
                                if status_val == "verified" and data.get("access_token"):
                                    state["token"] = data["access_token"]
                                    state["tg_verified"] = True
                                    state["tg_username"] = data.get("telegram_username")
                                    save_session()
                                    await render_worker_stage()
                                    return
                                if status_val == "cancelled":
                                    cancel_tasks()
                                    pill_text.value = "Вход отменён"
                                    pill_text.color = ACCENT_ROSE
                                    pill_dot.bgcolor = ACCENT_ROSE
                                    error_text.value = (
                                        "Вход отменён в Telegram. Нажмите «Обновить код», чтобы попробовать снова."
                                    )
                                    error_text.visible = True
                                    page.update()

                                    return
                                if status_val == "expired":
                                    timer_text.value = "Код истёк"
                                    timer_text.update()
                                    return
                        except httpx.RequestError:
                            pass
            except asyncio.CancelledError:
                pass

        async def request_new_code(_: ft.ControlEvent | None = None) -> None:
            cancel_tasks()
            error_text.visible = False
            pill_text.value = "Ожидание подтверждения"
            pill_text.color = ACCENT_AMBER
            pill_dot.bgcolor = ACCENT_AMBER
            for lbl in digit_labels:
                lbl.value = "•"
            page.update()


            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(f"{API_BASE_URL}/api/auth/generate-code")
                    resp.raise_for_status()
                    data = resp.json()
            except Exception:
                state["backend_online"] = False
                pill_text.value = "Сервер недоступен"
                pill_text.color = ACCENT_ROSE
                pill_dot.bgcolor = ACCENT_ROSE
                error_text.value = "Не удалось получить код: проверьте запуск сервера API."
                error_text.visible = True
                page.update()

                return

            state["backend_online"] = True
            code = str(data["code"])
            state["code"] = code
            state["expires_in"] = int(data.get("expires_in", 300))
            state["bot_username"] = data.get("bot_username") or state["bot_username"]
            state["deep_link"] = data.get("deep_link")

            if state["bot_username"]:
                subtitle_text.value = (
                    f"Откройте бота @{state['bot_username']} и подтвердите код входа."
                )

            for i, ch in enumerate(code[:6]):
                digit_labels[i].value = ch

            timer_text.value = f"Истекает через {format_time(state['expires_in'])}"
            page.update()


            state["timer_task"] = asyncio.create_task(countdown_loop())
            state["poll_task"] = asyncio.create_task(poll_status_loop(code))

        card = ft.Container(
            width=540,
            bgcolor=BG_CARD,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=16,
            padding=30,
            content=ft.Column(
                spacing=20,
                controls=[
                    ft.Container(
                        bgcolor="#1F1A10",
                        border=ft.Border.all(1, "#3B2F13"),
                        border_radius=20,
                        padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                        content=ft.Row(
                            tight=True,
                            spacing=8,
                            controls=[pill_dot, pill_text],
                        ),
                    ),
                    ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(
                                "Вход через Telegram",
                                size=24,
                                weight=ft.FontWeight.BOLD,
                                color=TEXT_PRIMARY,
                            ),
                            subtitle_text,
                        ],
                    ),
                    ft.Container(
                        bgcolor=BG_ELEVATED,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=20,
                        content=ft.Column(
                            spacing=16,
                            controls=[
                                digit_tiles,
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        timer_text,
                                        ft.Row(
                                            spacing=8,
                                            controls=[
                                                copy_btn,
                                                ft.TextButton(
                                                    content="Обновить код",
                                                    icon=ft.Icons.REFRESH,
                                                    on_click=request_new_code,
                                                    style=ft.ButtonStyle(color=TEXT_SECONDARY),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    ),
                    error_text,
                    ft.Button(
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Icon(ft.Icons.OPEN_IN_NEW, color=TEXT_PRIMARY, size=18),
                                ft.Text(
                                    "Открыть Telegram-бота",
                                    color=TEXT_PRIMARY,
                                    weight=ft.FontWeight.W_600,
                                    size=14,
                                ),
                            ],
                        ),
                        bgcolor=ACCENT_INDIGO,
                        height=48,
                        width=float("inf"),
                        on_click=open_telegram_bot,
                        style=ft.ButtonStyle(
                            shape=ft.RoundedRectangleBorder(radius=10),
                        ),
                    ),
                    ft.Divider(height=1, color=BORDER_SUBTLE),
                    ft.Column(
                        spacing=4,
                        controls=[
                            ft.Text(
                                "1. Нажмите «Открыть Telegram-бота» — код передастся автоматически.",
                                size=11,
                                color=TEXT_MUTED,
                            ),
                            ft.Text(
                                "2. Сверьте код и нажмите «Подтвердить» в диалоге с ботом.",
                                size=11,
                                color=TEXT_MUTED,
                            ),
                            ft.Text(
                                "3. Приложение само перейдёт к подключению VPS Worker.",
                                size=11,
                                color=TEXT_MUTED,
                            ),
                        ],
                    ),
                ],
            ),
        )

        render_onboarding_shell(card)
        await request_new_code()

    # =========================================================================
    # STAGE 2: CONNECT VPS WORKER
    # =========================================================================
    async def render_worker_stage() -> None:
        cancel_tasks()
        state["stage"] = "worker"
        await refresh_api_status()

        token_field = ft.TextField(
            label="Токен подключения (ft_...)",
            hint_text="ft_00438277c281bb9a...",
            password=True,
            can_reveal_password=True,
            bgcolor=BG_MAIN,
            border_color=BORDER_SUBTLE,
            focused_border_color=ACCENT_INDIGO,
            color=TEXT_PRIMARY,
        )
        ip_field = ft.TextField(
            label="IP-адрес VPS",
            hint_text="194.87.52.2",
            bgcolor=BG_MAIN,
            border_color=BORDER_SUBTLE,
            focused_border_color=ACCENT_INDIGO,
            color=TEXT_PRIMARY,
        )
        port_field = ft.TextField(
            label="Порт",
            value="8000",
            bgcolor=BG_MAIN,
            border_color=BORDER_SUBTLE,
            focused_border_color=ACCENT_INDIGO,
            color=TEXT_PRIMARY,
        )
        key_field = ft.TextField(
            label="Токен / ключ воркера",
            hint_text="ft_... или WORKER_KEY",
            password=True,
            can_reveal_password=True,
            bgcolor=BG_MAIN,
            border_color=BORDER_SUBTLE,
            focused_border_color=ACCENT_INDIGO,
            color=TEXT_PRIMARY,
        )
        connect_err = ft.Text("", size=12, color=ACCENT_ROSE, visible=False)

        token_panel = ft.Column(
            spacing=16,
            visible=(state["worker_mode"] == "token"),
            controls=[
                token_field,
                ft.Container(
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Text(
                                "Где взять токен ft_...",
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=TEXT_PRIMARY,
                            ),
                            ft.Text(
                                "1. Откройте бота и отправьте команду /vps.",
                                size=12,
                                color=TEXT_SECONDARY,
                            ),
                            ft.Text(
                                "2. Установите Worker на свой VPS по инструкции бота.",
                                size=12,
                                color=TEXT_SECONDARY,
                            ),
                            ft.Text(
                                "3. Скопируйте выданный токен ft_... и вставьте в поле выше.",
                                size=12,
                                color=TEXT_SECONDARY,
                            ),
                            ft.OutlinedButton(
                                content="Открыть бота → /vps",
                                icon=ft.Icons.OPEN_IN_NEW,
                                on_click=lambda _: webbrowser.open(
                                    f"https://t.me/{state['bot_username']}?start=vps"
                                    if state["bot_username"]
                                    else "https://t.me"
                                ),
                                style=ft.ButtonStyle(
                                    color=ACCENT_CYAN,
                                    side=ft.BorderSide(1, BORDER_SUBTLE),
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                ),
                            ),
                        ],
                    ),
                ),
            ],
        )

        direct_panel = ft.Column(
            spacing=14,
            visible=(state["worker_mode"] == "direct"),
            controls=[
                ft.Row(
                    spacing=12,
                    controls=[
                        ft.Container(expand=2, content=ip_field),
                        ft.Container(expand=1, content=port_field),
                    ],
                ),
                key_field,
            ],
        )

        btn_mode_token = ft.Button(
            content="По токену VPS",
            bgcolor=ACCENT_INDIGO if state["worker_mode"] == "token" else BG_ELEVATED,
            color=TEXT_PRIMARY if state["worker_mode"] == "token" else TEXT_SECONDARY,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
        )
        btn_mode_direct = ft.Button(
            content="Прямое подключение (IP + Токен)",
            bgcolor=ACCENT_INDIGO if state["worker_mode"] == "direct" else BG_ELEVATED,
            color=TEXT_PRIMARY if state["worker_mode"] == "direct" else TEXT_SECONDARY,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
        )

        def switch_worker_mode(mode: str) -> None:
            state["worker_mode"] = mode
            connect_err.visible = False
            is_token = mode == "token"
            token_panel.visible = is_token
            direct_panel.visible = not is_token
            btn_mode_token.bgcolor = ACCENT_INDIGO if is_token else BG_ELEVATED
            btn_mode_token.color = TEXT_PRIMARY if is_token else TEXT_SECONDARY
            btn_mode_direct.bgcolor = ACCENT_INDIGO if not is_token else BG_ELEVATED
            btn_mode_direct.color = TEXT_PRIMARY if not is_token else TEXT_SECONDARY
            page.update()


        btn_mode_token.on_click = lambda _: switch_worker_mode("token")
        btn_mode_direct.on_click = lambda _: switch_worker_mode("direct")

        async def handle_connect(_: ft.ControlEvent) -> None:
            connect_err.visible = False
            page.update()


            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    if state["worker_mode"] == "token":
                        tok = (token_field.value or "").strip()
                        resp = await client.post(
                            f"{API_BASE_URL}/api/vps/connect",
                            json={"worker_token": tok},
                        )
                        if resp.status_code == 200:
                            data = resp.json()
                            candidate_url = f"http://{data['ip']}:{data['port']}"
                            # Если VPS за NAT и прямой порт недоступен, работаем через Render API
                            state["worker_url"] = API_BASE_URL
                            try:
                                chk = await client.get(f"{candidate_url}/health", timeout=2.5)
                                if chk.status_code == 200:
                                    state["worker_url"] = candidate_url
                            except Exception:
                                pass
                            state["token"] = data["access_token"]
                            state["worker_connected"] = True
                            save_session()
                            await render_welcome_stage()
                            return
                    else:
                        ip_val = (ip_field.value or "").strip()
                        port_val = (port_field.value or "8000").strip()
                        if not ip_val:
                            connect_err.value = "Укажите IP-адрес VPS."
                            connect_err.visible = True
                            page.update()

                            return

                        target_url = f"http://{ip_val}:{port_val}"
                        resp = await client.post(
                            f"{target_url}/api/auth",
                            json={"worker_key": (key_field.value or "").strip()},
                        )
                        if resp.status_code == 200 and resp.json().get("access_token"):
                            state["worker_url"] = target_url
                            state["token"] = resp.json()["access_token"]
                            state["worker_connected"] = True
                            await render_welcome_stage()
                            return
            except Exception:
                pass

            connect_err.value = "Неверный токен или VPS Worker недоступен."
            connect_err.visible = True
            page.update()


        card = ft.Container(
            width=540,
            bgcolor=BG_CARD,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=16,
            padding=30,
            content=ft.Column(
                spacing=20,
                controls=[
                    ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(
                                "Подключите Worker на VPS",
                                size=24,
                                weight=ft.FontWeight.BOLD,
                                color=TEXT_PRIMARY,
                            ),
                            ft.Text(
                                "Worker обрабатывает заказы и держит плагины в сети 24/7.",
                                size=13,
                                color=TEXT_SECONDARY,
                            ),
                        ],
                    ),
                    ft.Row(spacing=10, controls=[btn_mode_token, btn_mode_direct]),
                    token_panel,
                    direct_panel,
                    connect_err,
                    ft.Button(
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Icon(ft.Icons.DNS, color=TEXT_PRIMARY, size=18),
                                ft.Text(
                                    "Подключиться к VPS",
                                    color=TEXT_PRIMARY,
                                    weight=ft.FontWeight.W_600,
                                    size=14,
                                ),
                            ],
                        ),
                        bgcolor=ACCENT_INDIGO,
                        height=48,
                        width=float("inf"),
                        on_click=handle_connect,
                        style=ft.ButtonStyle(
                            shape=ft.RoundedRectangleBorder(radius=10),
                        ),
                    ),
                ],
            ),
        )

        render_onboarding_shell(card)

    # =========================================================================
    # STAGE 3: WELCOME MODAL
    # =========================================================================
    async def render_welcome_stage() -> None:
        cancel_tasks()
        state["stage"] = "welcome"

        def feature_tile(icon: ft.IconData, title: str, desc: str) -> ft.Container:
            return ft.Container(
                expand=True,
                bgcolor=BG_ELEVATED,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=12,
                padding=16,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Icon(icon, color=ACCENT_INDIGO, size=22),
                        ft.Text(
                            title,
                            size=13,
                            weight=ft.FontWeight.W_600,
                            color=TEXT_PRIMARY,
                        ),
                        ft.Text(desc, size=11, color=TEXT_SECONDARY),
                    ],
                ),
            )

        async def start_work(_: ft.ControlEvent) -> None:
            state["nav"] = "home"
            await render_dashboard_stage()

        modal = ft.Container(
            width=640,
            bgcolor=BG_CARD,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=18,
            padding=32,
            content=ft.Column(
                spacing=22,
                controls=[
                    ft.Row(
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=40,
                                height=40,
                                border_radius=10,
                                bgcolor=ACCENT_INDIGO,
                                alignment=ft.Alignment.CENTER,
                                content=ft.Icon(
                                    ft.Icons.TRACK_CHANGES, color=TEXT_PRIMARY, size=22
                                ),
                            ),
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(
                                        "Добро пожаловать в My FunPay Target",
                                        size=22,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "Единая панель управления заказами, аккаунтами и плагинами 24/7.",
                                        size=13,
                                        color=TEXT_SECONDARY,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            feature_tile(
                                ft.Icons.BOLT,
                                "Автоподнятие и автовыдача",
                                "Поддерживайте лоты в топе и мгновенно выдавайте товары.",
                            ),
                            feature_tile(
                                ft.Icons.CLOUD_DONE,
                                "Работа на VPS 24/7",
                                "Воркер продолжает работу даже при выключенном ПК.",
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            feature_tile(
                                ft.Icons.EXTENSION,
                                "Модульные плагины",
                                "Подключайте Python-плагины без перезапуска всей системы.",
                            ),
                            feature_tile(
                                ft.Icons.NOTIFICATIONS_ACTIVE,
                                "Живой контроль",
                                "Мгновенные логи, статусы и управление в реальном времени.",
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.END,
                        controls=[
                            ft.Button(
                                content=ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Text(
                                            "Начать работу",
                                            color=TEXT_PRIMARY,
                                            weight=ft.FontWeight.W_600,
                                        ),
                                        ft.Icon(
                                            ft.Icons.ARROW_FORWARD,
                                            color=TEXT_PRIMARY,
                                            size=18,
                                        ),
                                    ],
                                ),
                                bgcolor=ACCENT_INDIGO,
                                height=44,
                                on_click=start_work,
                                style=ft.ButtonStyle(
                                    shape=ft.RoundedRectangleBorder(radius=10),
                                    padding=ft.Padding.symmetric(horizontal=22, vertical=12),
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

        page.controls.clear()
        page.add(
            ft.Container(
                expand=True,
                bgcolor=BG_MAIN,
                alignment=ft.Alignment.CENTER,
                content=modal,
            )
        )
        page.update()


    # =========================================================================
    # STAGE 4: FULL DASHBOARD (INSTANT CACHE + PARALLEL SYNC)
    # =========================================================================
    async def refresh_dashboard_data() -> None:
        headers = {"Authorization": f"Bearer {state['token']}"} if state["token"] else {}
        base_url = state["worker_url"]
        period = state.get("stats_period", "7d")

        async def _fetch(key: str, url: str, params: dict | None = None) -> tuple[str, httpx.Response | None]:
            try:
                resp = await http_client.get(url, params=params, headers=headers)
                return key, resp
            except Exception:
                return key, None

        tasks = [
            _fetch("license", f"{base_url}/api/license/check"),
            _fetch("auto_bump", f"{base_url}/api/settings/auto_bump"),
            _fetch("plugins", f"{base_url}/api/plugins"),
            _fetch("profile", f"{base_url}/api/funpay/profile"),
            _fetch("lots", f"{base_url}/api/lots"),
            _fetch("chats", f"{base_url}/api/chats"),
            _fetch("orders", f"{base_url}/api/orders"),
            _fetch("stats", f"{base_url}/api/stats/summary", {"period": period}),
        ]
        need_rebind = False
        try:
            for fut in asyncio.as_completed(tasks):
                key, resp = await fut
                if resp is None:
                    continue
                if resp.status_code == 200:
                    data = resp.json()
                    if key == "license":
                        state["license_active_cache"] = bool(data.get("active", True))
                    elif key == "auto_bump":
                        state["auto_bump_cache"] = data.get("value") == "true"
                    elif key == "plugins":
                        state["plugins_cache"] = data
                    elif key == "lots":
                        state["lots_cache"] = data
                    elif key == "chats":
                        state["chats_cache"] = data
                    elif key == "orders":
                        state["orders_cache"] = data
                    elif key == "stats":
                        state["stats_data"] = data
                    elif key == "profile":
                        state["funpay_profile"] = data
                elif key == "profile" and resp.status_code == 404 and state.get("funpay_golden_key"):
                    need_rebind = True

            if need_rebind and state.get("funpay_golden_key"):
                re_resp = await http_client.post(
                    f"{base_url}/api/funpay/connect",
                    json={"golden_key": state["funpay_golden_key"]},
                    headers=headers,
                )
                if re_resp.status_code == 200:
                    state["funpay_profile"] = re_resp.json()
                    for fut in asyncio.as_completed([
                        _fetch("lots", f"{base_url}/api/lots"),
                        _fetch("chats", f"{base_url}/api/chats"),
                        _fetch("orders", f"{base_url}/api/orders"),
                        _fetch("stats", f"{base_url}/api/stats/summary", {"period": period}),
                    ]):
                        k2, r2 = await fut
                        if r2 is not None and r2.status_code == 200:
                            d2 = r2.json()
                            if k2 == "lots":
                                state["lots_cache"] = d2
                            elif k2 == "chats":
                                state["chats_cache"] = d2
                            elif k2 == "orders":
                                state["orders_cache"] = d2
                            elif k2 == "stats":
                                state["stats_data"] = d2
            save_session()
        except Exception:
            pass

    async def render_dashboard_stage(fetch_fresh: bool = False) -> None:
        state["stage"] = "dashboard"

        headers = {"Authorization": f"Bearer {state['token']}"} if state["token"] else {}
        base_url = state["worker_url"]

        if fetch_fresh:
            await refresh_dashboard_data()
        elif state["plugins_cache"] is None:
            asyncio.create_task(refresh_dashboard_data())

        auto_bump_enabled = state["auto_bump_cache"]
        plugins_list: list[dict] = state["plugins_cache"] or []
        accounts_list: list[dict] = state["accounts_cache"] or []
        license_active = state["license_active_cache"]
        dash_error = ""

        async def handle_logout(_: ft.ControlEvent) -> None:
            state["token"] = None
            state["worker_connected"] = False
            state["tg_verified"] = False
            state["tg_username"] = None
            state["dash_shell"] = None
            clear_session()
            await render_auth_stage()

        def build_sidebar() -> ft.Container:
            nav_main = [
                ("home", "Главная", ft.Icons.DASHBOARD),
                ("orders", "Заказы", ft.Icons.RECEIPT_LONG),
                ("messages", "Сообщения", ft.Icons.CHAT_BUBBLE_OUTLINE),
                ("plugins", "Плагины", ft.Icons.EXTENSION),
                ("accounts", "Аккаунты", ft.Icons.PERSON_OUTLINE),
                ("settings", "Настройки", ft.Icons.SETTINGS_OUTLINED),
            ]
            nav_tools = [
                ("lots", "Лоты", ft.Icons.INVENTORY_2_OUTLINED),
                ("stats", "Финансы", ft.Icons.BAR_CHART),
            ]

            def nav_btn(key: str, label: str, icon: ft.IconData) -> ft.Container:
                active = state["nav"] == key

                async def on_nav(_: ft.ControlEvent) -> None:
                    state["nav"] = key
                    await render_dashboard_stage()

                return ft.Container(
                    bgcolor="#13251B" if active else "transparent",
                    border=ft.Border.all(
                        1, "#1F3D2B" if active else "transparent"
                    ),
                    border_radius=8,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=9),
                    on_click=on_nav,
                    content=ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                icon,
                                size=17,
                                color=ACCENT_EMERALD if active else TEXT_SECONDARY,
                            ),
                            ft.Text(
                                label,
                                size=13,
                                weight=ft.FontWeight.W_600 if active else ft.FontWeight.W_400,
                                color=ACCENT_EMERALD if active else TEXT_SECONDARY,
                            ),
                        ],
                    ),
                )

            return ft.Container(
                width=225,
                bgcolor=BG_RAIL,
                border=ft.Border.only(right=ft.BorderSide(1, BORDER_SUBTLE)),
                padding=ft.Padding.symmetric(horizontal=12, vertical=16),
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Column(
                            spacing=16,
                            controls=[
                                ft.Row(
                                    spacing=10,
                                    controls=[
                                        ft.Container(
                                            width=32,
                                            height=32,
                                            border_radius=8,
                                            bgcolor="#FFFFFF",
                                            alignment=ft.Alignment.CENTER,
                                            content=ft.Text("T", size=17, weight=ft.FontWeight.BOLD, color="#09090B"),
                                        ),
                                        ft.Column(
                                            spacing=0,
                                            controls=[
                                                ft.Text("Target", size=14, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                                ft.Text("Общая панель", size=10, color=TEXT_MUTED),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Column(
                                    spacing=2,
                                    controls=[nav_btn(k, lbl, ic) for k, lbl, ic in nav_main],
                                ),
                                ft.Column(
                                    spacing=2,
                                    controls=[
                                        ft.Container(
                                            padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                                            content=ft.Text("Инструменты", size=11, color=TEXT_MUTED),
                                        ),
                                        *[nav_btn(k, lbl, ic) for k, lbl, ic in nav_tools],
                                    ],
                                ),
                            ],
                        ),
                        ft.Column(
                            spacing=8,
                            controls=[
                                ft.Container(
                                    bgcolor=BG_CARD,
                                    border=ft.Border.all(1, BORDER_SUBTLE),
                                    border_radius=10,
                                    padding=12,
                                    content=ft.Column(
                                        spacing=4,
                                        controls=[
                                            ft.Text(
                                                "VPS WORKER",
                                                size=10,
                                                weight=ft.FontWeight.W_600,
                                                color=TEXT_MUTED,
                                            ),
                                            ft.Text(
                                                base_url.replace("http://", ""),
                                                size=11,
                                                color=ACCENT_EMERALD,
                                            ),
                                        ],
                                    ),
                                ),
                                ft.OutlinedButton(
                                    content="Выход",
                                    icon=ft.Icons.LOGOUT,
                                    width=float("inf"),
                                    on_click=handle_logout,
                                    style=ft.ButtonStyle(
                                        color=ACCENT_ROSE,
                                        side=ft.BorderSide(1, BORDER_SUBTLE),
                                        shape=ft.RoundedRectangleBorder(radius=10),
                                    ),
                                ),
                            ],
                        ),
                    ],
                ),
            )

        async def toggle_auto_bump(e: ft.ControlEvent) -> None:
            new_val = bool(e.control.value)
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.post(
                        f"{base_url}/api/settings",
                        json={"key": "auto_bump", "value": str(new_val).lower()},
                        headers=headers,
                    )
                    resp.raise_for_status()
            except Exception:
                e.control.value = not new_val
                page.update()


        def kpi_card(title: str, value: str, sub: str, accent: str = TEXT_PRIMARY) -> ft.Container:
            return ft.Container(
                expand=True,
                bgcolor=BG_CARD,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=12,
                padding=16,
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Text(title, size=12, color=TEXT_SECONDARY),
                        ft.Text(
                            value,
                            size=24,
                            weight=ft.FontWeight.BOLD,
                            color=accent,
                        ),
                        ft.Text(sub, size=11, color=TEXT_MUTED),
                    ],
                ),
            )

        # --- CONTENT VIEWS ---
        if state["nav"] == "home":
            async def go_plugins(_: ft.ControlEvent) -> None:
                state["nav"] = "plugins"
                await render_dashboard_stage()

            async def go_accounts(_: ft.ControlEvent) -> None:
                state["nav"] = "accounts"
                await render_dashboard_stage()

            running_cnt = sum(1 for p in plugins_list if p.get("status") == "running")

            body = ft.Column(
                spacing=18,
                controls=[
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=22,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=6,
                                    controls=[
                                        ft.Row(
                                            spacing=10,
                                            controls=[
                                                ft.Text(
                                                    "Главная My FunPay Target",
                                                    size=20,
                                                    weight=ft.FontWeight.BOLD,
                                                    color=TEXT_PRIMARY,
                                                ),
                                                ft.Container(
                                                    bgcolor="#0F291E",
                                                    border=ft.Border.all(1, "#1C4532"),
                                                    border_radius=12,
                                                    padding=ft.Padding.symmetric(
                                                        horizontal=10, vertical=3
                                                    ),
                                                    content=ft.Text(
                                                        "Worker активен",
                                                        size=11,
                                                        color=ACCENT_EMERALD,
                                                    ),
                                                ),
                                            ],
                                        ),
                                        ft.Text(
                                            "Заказы, диалоги, плагины и аккаунты FunPay в одном окне.",
                                            size=13,
                                            color=TEXT_SECONDARY,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=12,
                                    controls=[
                                        ft.Button(
                                            content="Открыть плагины →",
                                            bgcolor=ACCENT_INDIGO,
                                            color=TEXT_PRIMARY,
                                            on_click=go_plugins,
                                            style=ft.ButtonStyle(
                                                shape=ft.RoundedRectangleBorder(radius=9),
                                            ),
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            controls=[
                                                ft.Text(
                                                    "Автоподнятие",
                                                    size=12,
                                                    color=TEXT_SECONDARY,
                                                ),
                                                ft.Switch(
                                                    value=auto_bump_enabled,
                                                    active_color=TEXT_PRIMARY,
                                                    active_track_color=ACCENT_INDIGO,
                                                    on_change=toggle_auto_bump,
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            kpi_card("Ждут выдачи", "0", "Оплаченные заказы"),
                            kpi_card("Непрочитанные чаты", "0", "Новые сообщения"),
                            kpi_card(
                                "Подключённые аккаунты",
                                str(len(accounts_list)),
                                "FunPay аккаунты",
                                ACCENT_CYAN if accounts_list else TEXT_PRIMARY,
                            ),
                            kpi_card(
                                "Активные плагины",
                                f"{running_cnt}/{len(plugins_list)}",
                                "Загружено на VPS",
                                ACCENT_EMERALD if running_cnt else TEXT_PRIMARY,
                            ),
                        ],
                    ),
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=20,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            "Площадка FunPay",
                                            size=15,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Text(
                                            (
                                                f"Подключено аккаунтов: {len(accounts_list)}"
                                                if accounts_list
                                                else "Добавьте golden_key вашего аккаунта FunPay для запуска автоматизации."
                                            ),
                                            size=12,
                                            color=TEXT_SECONDARY,
                                        ),
                                    ],
                                ),
                                ft.OutlinedButton(
                                    content="Управление аккаунтами →",
                                    on_click=go_accounts,
                                    style=ft.ButtonStyle(
                                        color=ACCENT_CYAN,
                                        side=ft.BorderSide(1, BORDER_SUBTLE),
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                    ),
                                ),
                            ],
                        ),
                    ),
                ],
            )

        elif state["nav"] == "plugins":
            zip_path_field = ft.TextField(
                label="Путь к .zip плагину",
                hint_text=r"C:\path\to\my_plugin.zip",
                bgcolor=BG_MAIN,
                border_color=BORDER_SUBTLE,
                focused_border_color=ACCENT_INDIGO,
                color=TEXT_PRIMARY,
                expand=True,
            )

            async def upload_zip(_: ft.ControlEvent) -> None:
                p = (zip_path_field.value or "").strip().strip('"')
                if not p or not os.path.isfile(p):
                    return
                try:
                    async with httpx.AsyncClient(timeout=20.0) as client:
                        with open(p, "rb") as fh:
                            await client.post(
                                f"{base_url}/api/plugins/upload",
                                files={"file": (os.path.basename(p), fh, "application/zip")},
                                headers=headers,
                            )
                except Exception:
                    pass
                await render_dashboard_stage()

            plugin_rows = []
            for item in plugins_list:
                is_running = item.get("status") == "running"
                p_name = item["name"]

                async def on_plugin_btn(
                    _: ft.ControlEvent, name: str = p_name, running: bool = is_running
                ) -> None:
                    action = "stop" if running else "start"
                    try:
                        async with httpx.AsyncClient(timeout=5.0) as client:
                            await client.post(
                                f"{base_url}/api/plugins/{name}/{action}",
                                headers=headers,
                            )
                    except Exception:
                        pass
                    await render_dashboard_stage()

                async def on_delete_plugin(_: ft.ControlEvent, name: str = p_name) -> None:
                    try:
                        async with httpx.AsyncClient(timeout=5.0) as client:
                            await client.delete(
                                f"{base_url}/api/plugins/{name}", headers=headers
                            )
                    except Exception:
                        pass
                    await render_dashboard_stage()

                plugin_rows.append(
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=12,
                        padding=16,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            f"{p_name}  v{item.get('version', '1.0.0')}",
                                            size=15,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Text(
                                            "Работает" if is_running else "Остановлен",
                                            size=12,
                                            color=ACCENT_EMERALD if is_running else TEXT_MUTED,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Button(
                                            content="Остановить" if is_running else "Запустить",
                                            icon=ft.Icons.STOP if is_running else ft.Icons.PLAY_ARROW,
                                            bgcolor=ACCENT_ROSE if is_running else ACCENT_EMERALD,
                                            color=TEXT_PRIMARY,
                                            on_click=on_plugin_btn,
                                            style=ft.ButtonStyle(
                                                shape=ft.RoundedRectangleBorder(radius=8),
                                            ),
                                        ),
                                        ft.OutlinedButton(
                                            content="Удалить",
                                            on_click=on_delete_plugin,
                                            style=ft.ButtonStyle(
                                                color=ACCENT_ROSE,
                                                side=ft.BorderSide(1, BORDER_SUBTLE),
                                                shape=ft.RoundedRectangleBorder(radius=8),
                                            ),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

            logs_view = ft.Container(
                bgcolor="#07090E",
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=12,
                padding=14,
                height=180,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    spacing=4,
                    controls=[
                        ft.Text(line, size=11, font_family="monospace", color=TEXT_SECONDARY)
                        for line in (state.get("live_logs") or ["Ожидание логов плагинов..."])[-40:]
                    ],
                ),
            )

            body = ft.Column(
                spacing=14,
                controls=[
                    ft.Text(
                        "Плагины",
                        size=22,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            zip_path_field,
                            ft.Button(
                                content="Загрузить .zip",
                                bgcolor=ACCENT_INDIGO,
                                color=TEXT_PRIMARY,
                                height=48,
                                on_click=upload_zip,
                                style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)),
                            ),
                        ],
                    ),
                    *plugin_rows,
                    ft.Text("Логи плагинов (Live)", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                    logs_view,
                ],
            )

        elif state["nav"] == "accounts":
            fp_profile = state.get("funpay_profile")

            if fp_profile is not None and not state.get("funpay_rebind"):
                is_ok = bool(fp_profile.get("is_active", True))
                status_dot = ft.Container(
                    width=10,
                    height=10,
                    border_radius=5,
                    bgcolor=ACCENT_EMERALD if is_ok else ACCENT_ROSE,
                )
                status_lbl = ft.Text(
                    "Активен" if is_ok else "Ключ протух — требуется переавторизация",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=ACCENT_EMERALD if is_ok else ACCENT_ROSE,
                )
                username_txt = ft.Text(
                    fp_profile.get("funpay_username") or "—",
                    size=20,
                    weight=ft.FontWeight.BOLD,
                    color=TEXT_PRIMARY,
                )
                id_txt = ft.Text(
                    f"ID: {fp_profile.get('funpay_id') or '—'}",
                    size=12,
                    color=TEXT_SECONDARY,
                )
                balance_txt = ft.Text(
                    f"{fp_profile.get('balance', 0.0):.2f} ₽",
                    size=24,
                    weight=ft.FontWeight.BOLD,
                    color=ACCENT_EMERALD,
                )
                lots_txt = ft.Text(
                    str(fp_profile.get("active_lots_count", 0)),
                    size=24,
                    weight=ft.FontWeight.BOLD,
                    color=ACCENT_CYAN,
                )
                sync_txt = ft.Text(
                    f"Последняя синхронизация: {fp_profile.get('last_sync') or '—'}",
                    size=11,
                    color=TEXT_MUTED,
                )

                async def refresh_funpay(_: ft.ControlEvent) -> None:
                    try:
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            r = await client.get(
                                f"{base_url}/api/funpay/profile", headers=headers
                            )
                            if r.status_code == 200:
                                state["funpay_profile"] = r.json()
                    except Exception:
                        pass
                    await render_dashboard_stage()

                async def switch_to_rebind(_: ft.ControlEvent) -> None:
                    state["funpay_rebind"] = True
                    await render_dashboard_stage()

                def metric_cell(label: str, val: str, color: str = TEXT_PRIMARY) -> ft.Container:
                    return ft.Container(
                        expand=True,
                        padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                        border=ft.Border.only(right=ft.BorderSide(1, BORDER_SUBTLE)),
                        content=ft.Column(
                            spacing=4,
                            controls=[
                                ft.Text(label, size=11, color=TEXT_MUTED),
                                ft.Text(val, size=18, weight=ft.FontWeight.BOLD, color=color),
                            ],
                        ),
                    )

                def acc_subtab(tab_key: str, label: str, icon: ft.IconData) -> ft.Container:
                    is_t = state.get("acc_tab", "overview") == tab_key

                    async def on_tab(_: ft.ControlEvent) -> None:
                        state["acc_tab"] = tab_key
                        await render_dashboard_stage()

                    return ft.Container(
                        padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                        border=ft.Border.only(
                            bottom=ft.BorderSide(2, ACCENT_EMERALD if is_t else "transparent")
                        ),
                        on_click=on_tab,
                        content=ft.Row(
                            spacing=6,
                            controls=[
                                ft.Icon(icon, size=15, color=TEXT_PRIMARY if is_t else TEXT_MUTED),
                                ft.Text(
                                    label,
                                    size=12,
                                    weight=ft.FontWeight.W_600 if is_t else ft.FontWeight.W_400,
                                    color=TEXT_PRIMARY if is_t else TEXT_MUTED,
                                ),
                            ],
                        ),
                    )

                avatar_url = fp_profile.get("avatar_url") or ""
                avatar_widget = (
                    ft.Image(src=avatar_url, width=48, height=48, border_radius=24, fit=ft.BoxFit.COVER)
                    if avatar_url
                    else ft.Container(
                        width=48,
                        height=48,
                        border_radius=24,
                        bgcolor=ACCENT_INDIGO,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text(
                            (fp_profile.get("funpay_username") or "F")[0].upper(),
                            size=20,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                    )
                )

                cur_tab = state.get("acc_tab", "overview")
                if cur_tab == "overview":
                    async def make_setting_switch(setting_key: str, initial: bool) -> ft.Switch:
                        async def on_chg(e: ft.ControlEvent) -> None:
                            try:
                                async with httpx.AsyncClient(timeout=5.0) as client:
                                    await client.post(
                                        f"{base_url}/api/settings",
                                        json={"key": setting_key, "value": str(bool(e.control.value)).lower()},
                                        headers=headers,
                                    )
                            except Exception:
                                e.control.value = not bool(e.control.value)
                                page.update()

                        return ft.Switch(
                            value=initial,
                            active_color=TEXT_PRIMARY,
                            active_track_color=ACCENT_EMERALD,
                            on_change=on_chg,
                        )

                    sw_bump = await make_setting_switch("auto_bump", auto_bump_enabled)
                    sw_confirm = await make_setting_switch("auto_confirm_reply", False)
                    sw_review = await make_setting_switch("auto_review_reply", False)

                    def auto_row(icon: ft.IconData, title: str, desc: str, sw: ft.Switch) -> ft.Container:
                        return ft.Container(
                            bgcolor=BG_ELEVATED,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=10,
                            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Row(
                                        spacing=12,
                                        controls=[
                                            ft.Icon(icon, size=18, color=TEXT_SECONDARY),
                                            ft.Column(
                                                spacing=2,
                                                controls=[
                                                    ft.Text(title, size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                                    ft.Text(desc, size=11, color=TEXT_MUTED),
                                                ],
                                            ),
                                        ],
                                    ),
                                    sw,
                                ],
                            ),
                        )

                    tab_content = ft.Row(
                        spacing=16,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Container(
                                expand=3,
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=14,
                                padding=18,
                                content=ft.Column(
                                    spacing=10,
                                    controls=[
                                        ft.Text("Автоматизация", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        ft.Text("Что Target делает за вас на этом аккаунте", size=11, color=TEXT_MUTED),
                                        auto_row(ft.Icons.ARROW_UPWARD, "Автоподнятие лотов", "Подъём по расписанию", sw_bump),
                                        auto_row(ft.Icons.CHAT_BUBBLE_OUTLINE, "Ответ при подтверждении", "Сообщение после завершения заказа", sw_confirm),
                                        auto_row(ft.Icons.STAR_BORDER, "Ответ на отзыв", "Автоответ на отзыв покупателя", sw_review),
                                    ],
                                ),
                            ),
                            ft.Container(
                                expand=2,
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=14,
                                padding=18,
                                content=ft.Column(
                                    spacing=12,
                                    controls=[
                                        ft.Text("Подключение", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        sync_txt,
                                        ft.Divider(height=1, color=BORDER_SUBTLE),
                                        ft.Row(
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                            controls=[
                                                ft.Text("Статус", size=12, color=TEXT_SECONDARY),
                                                ft.Row(spacing=6, controls=[status_dot, status_lbl]),
                                            ],
                                        ),
                                        ft.Row(
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                            controls=[
                                                ft.Text("Голден кей", size=12, color=TEXT_SECONDARY),
                                                ft.OutlinedButton(
                                                    content="Обновить ключ",
                                                    on_click=switch_to_rebind,
                                                    style=ft.ButtonStyle(
                                                        color=TEXT_PRIMARY,
                                                        side=ft.BorderSide(1, BORDER_SUBTLE),
                                                        shape=ft.RoundedRectangleBorder(radius=8),
                                                    ),
                                                ),
                                            ],
                                        ),
                                        ft.Row(
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                            controls=[
                                                ft.Text("Активных лотов", size=12, color=TEXT_SECONDARY),
                                                ft.Text(str(fp_profile.get("active_lots_count", 0)), size=12, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                            ],
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    )
                elif cur_tab == "lots":
                    lots_data = state["lots_cache"] or {}
                    lots_items: list[dict] = lots_data.get("lots", [])

                    async def _bg_acc_lots() -> None:
                        try:
                            async with httpx.AsyncClient(timeout=20.0) as client:
                                lr = await client.get(f"{base_url}/api/lots", headers=headers)
                                if lr.status_code == 200:
                                    state["lots_cache"] = lr.json()
                                    if state["stage"] == "dashboard" and state["nav"] == "accounts" and state.get("acc_tab") == "lots":
                                        await render_dashboard_stage(fetch_fresh=False)
                        except Exception:
                            pass

                    if state["lots_cache"] is None:
                        asyncio.create_task(_bg_acc_lots())
                    tab_content = ft.Column(
                        spacing=8,
                        controls=[
                            ft.Container(
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=10,
                                padding=14,
                                content=ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Column(
                                            spacing=2,
                                            expand=True,
                                            controls=[
                                                ft.Text(
                                                    f"#{l.get('id')} • {l.get('description') or l.get('title') or 'Лот'}",
                                                    size=13,
                                                    weight=ft.FontWeight.W_600,
                                                    color=TEXT_PRIMARY,
                                                ),
                                                ft.Row(
                                                    spacing=8,
                                                    controls=[
                                                        ft.Text(
                                                            l.get("subcategory") or "FunPay",
                                                            size=11,
                                                            color=TEXT_MUTED,
                                                        ),
                                                        ft.Text(
                                                            "Активен" if l.get("active", True) else "Неактивен",
                                                            size=11,
                                                            color=ACCENT_EMERALD if l.get("active", True) else ACCENT_ROSE,
                                                        ),
                                                        ft.Text(
                                                            "Автовыдача" if l.get("auto_delivery") else "Ручная",
                                                            size=11,
                                                            color=ACCENT_CYAN if l.get("auto_delivery") else TEXT_MUTED,
                                                        ),
                                                    ],
                                                ),
                                            ],
                                        ),
                                        ft.Text(f"{l.get('price', 0.0):.2f} ₽", size=14, weight=ft.FontWeight.BOLD, color=ACCENT_EMERALD),
                                    ],
                                ),
                            )
                            for l in lots_items
                        ]
                        or [ft.Text("Загрузка лотов..." if state["lots_cache"] is None else "Активные лоты не найдены.", size=13, color=TEXT_MUTED)],
                    )
                elif cur_tab == "chats":
                    chats_items: list[dict] = state["chats_cache"] or []

                    async def _bg_acc_chats() -> None:
                        try:
                            async with httpx.AsyncClient(timeout=20.0) as client:
                                cr = await client.get(f"{base_url}/api/chats", headers=headers)
                                if cr.status_code == 200:
                                    state["chats_cache"] = cr.json()
                                    if state["stage"] == "dashboard" and state["nav"] == "accounts" and state.get("acc_tab") == "chats":
                                        await render_dashboard_stage(fetch_fresh=False)
                        except Exception:
                            pass

                    if state["chats_cache"] is None:
                        asyncio.create_task(_bg_acc_chats())
                    tab_content = ft.Column(
                        spacing=8,
                        controls=[
                            ft.Container(
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, ACCENT_INDIGO if ch.get("unread") else BORDER_SUBTLE),
                                border_radius=10,
                                padding=14,
                                content=ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Column(
                                            spacing=2,
                                            expand=True,
                                            controls=[
                                                ft.Text(ch.get("name") or "Чат", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                                ft.Text(ch.get("last_message") or "", size=12, color=TEXT_SECONDARY),
                                            ],
                                        ),
                                        ft.Container(
                                            visible=bool(ch.get("unread")),
                                            bgcolor=ACCENT_INDIGO,
                                            border_radius=8,
                                            padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                                            content=ft.Text("Новое", size=10, color=TEXT_PRIMARY),
                                        ),
                                    ],
                                ),
                            )
                            for ch in chats_items
                        ]
                        or [ft.Text("Загрузка чатов..." if state["chats_cache"] is None else "Чатов пока нет.", size=13, color=TEXT_MUTED)],
                    )
                elif cur_tab == "orders":
                    orders_items: list[dict] = state["orders_cache"] or []

                    async def _bg_acc_orders() -> None:
                        try:
                            async with httpx.AsyncClient(timeout=20.0) as client:
                                orr = await client.get(f"{base_url}/api/orders", headers=headers)
                                if orr.status_code == 200:
                                    state["orders_cache"] = orr.json()
                                    if state["stage"] == "dashboard" and state["nav"] == "accounts" and state.get("acc_tab") == "orders":
                                        await render_dashboard_stage(fetch_fresh=False)
                        except Exception:
                            pass

                    if state["orders_cache"] is None:
                        asyncio.create_task(_bg_acc_orders())
                    tab_content = ft.Column(
                        spacing=8,
                        controls=[
                            ft.Container(
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=10,
                                padding=14,
                                content=ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Column(
                                            spacing=2,
                                            expand=True,
                                            controls=[
                                                ft.Text(f"#{o.get('order_id') or o.get('id')} • {o.get('description')}", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                                ft.Text(f"{o.get('buyer')} • {o.get('date')}", size=11, color=TEXT_MUTED),
                                            ],
                                        ),
                                        ft.Text(f"{o.get('price', 0.0):.2f} ₽", size=14, weight=ft.FontWeight.BOLD, color=ACCENT_EMERALD),
                                    ],
                                ),
                            )
                            for o in orders_items
                        ]
                        or [ft.Text("Загрузка заказов..." if state["orders_cache"] is None else "Заказов пока нет.", size=13, color=TEXT_MUTED)],
                    )
                elif cur_tab == "settings":
                    new_gk = ft.TextField(
                        label="Новый Голден кей",
                        hint_text="Вставьте новый golden_key",
                        password=True,
                        can_reveal_password=True,
                        bgcolor=BG_MAIN,
                        border_color=BORDER_SUBTLE,
                        focused_border_color=ACCENT_INDIGO,
                        color=TEXT_PRIMARY,
                    )
                    proxy_field = ft.TextField(
                        label="Адрес прокси (необязательно)",
                        hint_text="185.12.44.10:8000:login:pass или socks5://login:pass@host:port",
                        bgcolor=BG_MAIN,
                        border_color=BORDER_SUBTLE,
                        focused_border_color=ACCENT_INDIGO,
                        color=TEXT_PRIMARY,
                    )

                    async def update_gk(_: ft.ControlEvent) -> None:
                        val = (new_gk.value or "").strip()
                        if not val:
                            return
                        try:
                            async with httpx.AsyncClient(timeout=45.0) as client:
                                r = await client.post(
                                    f"{base_url}/api/funpay/connect",
                                    json={"golden_key": val},
                                    headers=headers,
                                )
                                if r.status_code == 200:
                                    state["funpay_profile"] = r.json()
                                    state["funpay_golden_key"] = val
                                    save_session()
                        except Exception:
                            pass
                        await render_dashboard_stage()

                    sw_s_bump = ft.Switch(value=auto_bump_enabled, active_color=TEXT_PRIMARY, active_track_color=ACCENT_EMERALD)
                    sw_s_confirm = ft.Switch(value=False, active_color=TEXT_PRIMARY, active_track_color=ACCENT_EMERALD)
                    sw_s_review = ft.Switch(value=False, active_color=TEXT_PRIMARY, active_track_color=ACCENT_EMERALD)
                    sw_s_chat = ft.Switch(value=False, active_color=TEXT_PRIMARY, active_track_color=ACCENT_EMERALD)
                    sw_s_remind = ft.Switch(value=False, active_color=TEXT_PRIMARY, active_track_color=ACCENT_EMERALD)

                    async def save_all_acc_settings(_: ft.ControlEvent) -> None:
                        pairs = [
                            ("auto_bump", sw_s_bump.value),
                            ("auto_confirm_reply", sw_s_confirm.value),
                            ("auto_review_reply", sw_s_review.value),
                            ("after_review_chat", sw_s_chat.value),
                            ("remind_review", sw_s_remind.value),
                        ]
                        try:
                            async with httpx.AsyncClient(timeout=10.0) as client:
                                for k, v in pairs:
                                    await client.post(
                                        f"{base_url}/api/settings",
                                        json={"key": k, "value": str(bool(v)).lower()},
                                        headers=headers,
                                    )
                                state["auto_bump_cache"] = bool(sw_s_bump.value)
                        except Exception:
                            pass
                        await render_dashboard_stage()

                    def setting_toggle_card(title: str, desc: str, sw: ft.Switch) -> ft.Container:
                        return ft.Container(
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=12,
                            padding=ft.Padding.symmetric(horizontal=18, vertical=14),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Column(
                                        spacing=2,
                                        controls=[
                                            ft.Text(title, size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                            ft.Text(desc, size=11, color=TEXT_MUTED),
                                        ],
                                    ),
                                    sw,
                                ],
                            ),
                        )

                    tab_content = ft.Column(
                        spacing=14,
                        controls=[
                            ft.Text("Настройки автоматизации", size=16, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Container(
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=12,
                                padding=18,
                                content=ft.Column(
                                    spacing=10,
                                    controls=[
                                        ft.Text("Подключение FunPay", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        new_gk,
                                        ft.OutlinedButton(
                                            content="Обновить ключ",
                                            on_click=update_gk,
                                            style=ft.ButtonStyle(
                                                color=TEXT_PRIMARY,
                                                side=ft.BorderSide(1, BORDER_SUBTLE),
                                                shape=ft.RoundedRectangleBorder(radius=8),
                                            ),
                                        ),
                                    ],
                                ),
                            ),
                            ft.Container(
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=12,
                                padding=18,
                                content=ft.Column(
                                    spacing=10,
                                    controls=[
                                        ft.Text("Прокси аккаунта FunPay", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        proxy_field,
                                    ],
                                ),
                            ),
                            setting_toggle_card("Автоподнятие лотов", "Автоматически поднимать все лоты по расписанию", sw_s_bump),
                            setting_toggle_card("Ответ при подтверждении", "Отправить сообщение после подтверждения заказа", sw_s_confirm),
                            setting_toggle_card("Ответ на отзывы", "Отвечать на новые отзывы с оценкой 4–5 звёзд", sw_s_review),
                            setting_toggle_card("Сообщение в чат", "Отправить покупателю сообщение после нового отзыва", sw_s_chat),
                            setting_toggle_card("Напоминание оставить отзыв", "Напомнить после подтверждения заказа, если отзыва ещё нет", sw_s_remind),
                            ft.Button(
                                content="Сохранить настройки",
                                bgcolor="#FFFFFF",
                                color="#0A0A0A",
                                height=44,
                                width=float("inf"),
                                on_click=save_all_acc_settings,
                                style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)),
                            ),
                        ],
                    )
                else:
                    tab_content = ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=12,
                        padding=18,
                        content=ft.Text("Синхронизация с воркером активна (каждые 10–15 секунд).", size=13, color=TEXT_SECONDARY),
                    )

                body = ft.Column(
                    spacing=16,
                    controls=[
                        ft.Container(
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=14,
                            padding=20,
                            content=ft.Column(
                                spacing=16,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Row(
                                                spacing=14,
                                                controls=[
                                                    avatar_widget,
                                                    ft.Column(
                                                        spacing=3,
                                                        controls=[
                                                            username_txt,
                                                            ft.Row(
                                                                spacing=8,
                                                                controls=[
                                                                    ft.Container(
                                                                        bgcolor="#0F291E" if is_ok else "#3B1117",
                                                                        border=ft.Border.all(1, "#1C4532" if is_ok else ACCENT_ROSE),
                                                                        border_radius=10,
                                                                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                                                                        content=ft.Text(
                                                                            "• Работает" if is_ok else "• Ошибка",
                                                                            size=11,
                                                                            color=ACCENT_EMERALD if is_ok else ACCENT_ROSE,
                                                                        ),
                                                                    ),
                                                                    id_txt,
                                                                    ft.Text("RUB", size=11, color=TEXT_MUTED),
                                                                ],
                                                            ),
                                                        ],
                                                    ),
                                                ],
                                            ),
                                            ft.Row(
                                                spacing=8,
                                                controls=[
                                                    ft.OutlinedButton(
                                                        content="Обновить",
                                                        icon=ft.Icons.REFRESH,
                                                        on_click=refresh_funpay,
                                                        style=ft.ButtonStyle(
                                                            color=TEXT_PRIMARY,
                                                            side=ft.BorderSide(1, BORDER_SUBTLE),
                                                            shape=ft.RoundedRectangleBorder(radius=8),
                                                        ),
                                                    ),
                                                    ft.Button(
                                                        content="+ Новый ключ",
                                                        bgcolor=ACCENT_INDIGO,
                                                        color=TEXT_PRIMARY,
                                                        on_click=switch_to_rebind,
                                                        style=ft.ButtonStyle(
                                                            shape=ft.RoundedRectangleBorder(radius=8),
                                                        ),
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    ft.Container(
                                        bgcolor=BG_MAIN,
                                        border=ft.Border.all(1, BORDER_SUBTLE),
                                        border_radius=10,
                                        content=ft.Row(
                                            spacing=0,
                                            controls=[
                                                metric_cell("Баланс", f"{fp_profile.get('balance', 0.0):.2f} ₽", TEXT_PRIMARY),
                                                metric_cell(
                                                    "Сегодня",
                                                    f"{fp_profile.get('today_revenue', 0.0):.2f} ₽"
                                                    if fp_profile.get("today_orders", 0) > 0
                                                    else "Нет продаж",
                                                    TEXT_PRIMARY,
                                                ),
                                                metric_cell("Заказов в работе", str(fp_profile.get("active_orders_count", 0)), TEXT_PRIMARY),
                                                metric_cell("Рейтинг", fp_profile.get("rating") or "—", TEXT_PRIMARY),
                                                metric_cell("Отзывы", str(fp_profile.get("reviews_count", 0)), TEXT_PRIMARY),
                                            ],
                                        ),
                                    ),
                                    ft.Container(
                                        bgcolor="#2B1D0E" if fp_profile.get("global_hidden") else "#0F291E",
                                        border=ft.Border.all(
                                            1, ACCENT_AMBER if fp_profile.get("global_hidden") else "#1C4532"
                                        ),
                                        border_radius=10,
                                        padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                                        content=ft.Text(
                                            (
                                                f"Всего лотов: {fp_profile.get('total_lots_count', fp_profile.get('active_lots_count', 0))}, "
                                                f"из них активных: {fp_profile.get('active_lots_count', 0)}. "
                                                "Текущий статус аккаунта: глобальное скрытие (покупатели не могут найти)"
                                                if fp_profile.get("global_hidden")
                                                else f"Всего лотов: {fp_profile.get('total_lots_count', fp_profile.get('active_lots_count', 0))}, "
                                                f"из них активных: {fp_profile.get('active_lots_count', 0)}. "
                                                "Текущий статус аккаунта: предложения видны покупателям"
                                            ),
                                            size=12,
                                            color=ACCENT_AMBER if fp_profile.get("global_hidden") else ACCENT_EMERALD,
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        ft.Container(
                            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER_SUBTLE)),
                            content=ft.Row(
                                spacing=6,
                                controls=[
                                    acc_subtab("overview", "Обзор", ft.Icons.ANALYTICS_OUTLINED),
                                    acc_subtab("lots", "Лоты", ft.Icons.INVENTORY_2_OUTLINED),
                                    acc_subtab("chats", "Чаты", ft.Icons.CHAT_BUBBLE_OUTLINE),
                                    acc_subtab("orders", "Заказы", ft.Icons.RECEIPT_LONG_OUTLINED),
                                    acc_subtab("logs", "Логи", ft.Icons.TERMINAL),
                                    acc_subtab("settings", "Настройки", ft.Icons.SETTINGS_OUTLINED),
                                ],
                            ),
                        ),
                        tab_content,
                    ],
                )
            else:
                gk_field = ft.TextField(
                    label="golden_key",
                    value=state.get("gk_draft", ""),
                    hint_text="Вставьте cookie golden_key из браузера",
                    password=True,
                    can_reveal_password=True,
                    bgcolor=BG_MAIN,
                    border_color=BORDER_SUBTLE,
                    focused_border_color=ACCENT_INDIGO,
                    color=TEXT_PRIMARY,
                    on_change=lambda e: state.__setitem__("gk_draft", e.control.value),
                )
                bind_err = ft.Text("", size=12, color=ACCENT_ROSE, visible=False)

                async def connect_funpay(_: ft.ControlEvent) -> None:
                    val = (gk_field.value or "").strip()
                    if not val:
                        bind_err.value = "Введите golden_key"
                        bind_err.visible = True
                        page.update()

                        return
                    bind_err.visible = False
                    page.update()

                    try:
                        async with httpx.AsyncClient(timeout=45.0) as client:
                            r = await client.post(
                                f"{base_url}/api/funpay/connect",
                                json={"golden_key": val},
                                headers=headers,
                            )
                            if r.status_code == 200:
                                state["funpay_profile"] = r.json()
                                state["funpay_golden_key"] = val
                                state["funpay_rebind"] = False
                                save_session()
                                asyncio.create_task(refresh_dashboard_data())
                                await render_dashboard_stage()
                                return
                            detail = r.json().get("detail", f"HTTP {r.status_code}")
                            bind_err.value = str(detail)
                    except httpx.ReadTimeout:
                        bind_err.value = "FunPay отвечает слишком долго (таймаут 45с), попробуйте ещё раз"
                    except Exception as exc:
                        bind_err.value = f"Сервер воркера недоступен ({type(exc).__name__})"
                    bind_err.visible = True
                    page.update()


                body = ft.Column(
                    spacing=16,
                    controls=[
                        ft.Text(
                            "Привязка FunPay",
                            size=22,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                        ft.Container(
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=14,
                            padding=22,
                            content=ft.Column(
                                spacing=14,
                                controls=[
                                    ft.Container(
                                        bgcolor=BG_ELEVATED,
                                        border=ft.Border.all(1, BORDER_SUBTLE),
                                        border_radius=12,
                                        padding=16,
                                        content=ft.Column(
                                            spacing=6,
                                            controls=[
                                                ft.Text("Где взять golden_key", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                                ft.Text("1. Войдите в нужный аккаунт на funpay.com.", size=12, color=TEXT_SECONDARY),
                                                ft.Text("2. Нажмите F12 → Application → Cookies → funpay.com.", size=12, color=TEXT_SECONDARY),
                                                ft.Text("3. Скопируйте значение golden_key и вставьте ниже.", size=12, color=TEXT_SECONDARY),
                                                ft.OutlinedButton(
                                                    content="Открыть FunPay в браузере",
                                                    icon=ft.Icons.OPEN_IN_NEW,
                                                    on_click=lambda _: webbrowser.open("https://funpay.com"),
                                                    style=ft.ButtonStyle(
                                                        color=ACCENT_CYAN,
                                                        side=ft.BorderSide(1, BORDER_SUBTLE),
                                                        shape=ft.RoundedRectangleBorder(radius=8),
                                                    ),
                                                ),
                                            ],
                                        ),
                                    ),
                                    gk_field,
                                    bind_err,
                                    ft.Button(
                                        content="Привязать аккаунт",
                                        bgcolor=ACCENT_INDIGO,
                                        color=TEXT_PRIMARY,
                                        height=46,
                                        on_click=connect_funpay,
                                        style=ft.ButtonStyle(
                                            shape=ft.RoundedRectangleBorder(radius=10),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                    ],
                )

        elif state["nav"] == "settings":
            body = ft.Column(
                spacing=16,
                controls=[
                    ft.Text(
                        "Настройки",
                        size=22,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=20,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            "Автоподнятие лотов",
                                            size=15,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Text(
                                            "Сохраняется в базе данных VPS-воркера",
                                            size=12,
                                            color=TEXT_SECONDARY,
                                        ),
                                    ],
                                ),
                                ft.Switch(
                                    value=auto_bump_enabled,
                                    active_color=TEXT_PRIMARY,
                                    active_track_color=ACCENT_INDIGO,
                                    on_change=toggle_auto_bump,
                                ),
                            ],
                        ),
                    ),
                ],
            )
        elif state["nav"] == "lots":
            lots_payload: dict = state["lots_cache"] or {"total_lots_count": 0, "active_lots_count": 0, "global_hidden": False, "lots": []}

            async def _bg_fetch_lots() -> None:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        lr = await client.get(f"{base_url}/api/lots", headers=headers)
                        if lr.status_code == 200:
                            state["lots_cache"] = lr.json()
                            if state["stage"] == "dashboard" and state["nav"] == "lots":
                                await render_dashboard_stage(fetch_fresh=False)
                except Exception:
                    pass

            if state["lots_cache"] is None:
                asyncio.create_task(_bg_fetch_lots())

            async def toggle_global_hide(e: ft.ControlEvent) -> None:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        await client.post(
                            f"{base_url}/api/lots/global-hide",
                            json={"hidden": bool(e.control.value)},
                            headers=headers,
                        )
                except Exception:
                    pass
                await render_dashboard_stage()

            async def raise_all_lots(_: ft.ControlEvent) -> None:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        await client.post(f"{base_url}/api/lots/raise", json={}, headers=headers)
                except Exception:
                    pass
                await render_dashboard_stage()

            lot_rows = []
            for lot in lots_payload.get("lots", []):
                lid = int(lot["id"])
                is_act = bool(lot.get("active", True))
                price_field = ft.TextField(
                    value=str(lot.get("price", 0.0)),
                    width=95,
                    height=38,
                    bgcolor=BG_MAIN,
                    border_color=BORDER_SUBTLE,
                    color=TEXT_PRIMARY,
                    text_size=12,
                )

                async def on_lot_toggle(e: ft.ControlEvent, lot_id: int = lid) -> None:
                    try:
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            await client.post(
                                f"{base_url}/api/lots/{lot_id}/toggle",
                                json={"active": bool(e.control.value)},
                                headers=headers,
                            )
                    except Exception:
                        pass
                    await render_dashboard_stage()

                async def on_save_price(_: ft.ControlEvent, lot_id: int = lid, pf: ft.TextField = price_field) -> None:
                    try:
                        val = float((pf.value or "0").replace(",", "."))
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            await client.patch(
                                f"{base_url}/api/lots/{lot_id}/price",
                                json={"price": val},
                                headers=headers,
                            )
                    except Exception:
                        pass
                    await render_dashboard_stage()

                lot_rows.append(
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=12,
                        padding=14,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=3,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            f"#{lid} • {lot.get('description') or 'Лот'}",
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Row(
                                            spacing=8,
                                            controls=[
                                                ft.Text(lot.get("subcategory") or "FunPay", size=11, color=TEXT_MUTED),
                                                ft.Text(
                                                    "Автовыдача" if lot.get("auto_delivery") else "Ручная",
                                                    size=11,
                                                    color=ACCENT_CYAN if lot.get("auto_delivery") else TEXT_MUTED,
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        price_field,
                                        ft.OutlinedButton(
                                            content="₽",
                                            on_click=on_save_price,
                                            style=ft.ButtonStyle(
                                                color=ACCENT_EMERALD,
                                                side=ft.BorderSide(1, BORDER_SUBTLE),
                                                shape=ft.RoundedRectangleBorder(radius=8),
                                            ),
                                        ),
                                        ft.Switch(
                                            value=is_act,
                                            active_color=TEXT_PRIMARY,
                                            active_track_color=ACCENT_EMERALD,
                                            on_change=on_lot_toggle,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

            body = ft.Column(
                spacing=14,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text("Лоты", size=22, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                    ft.Text(
                                        f"Всего: {lots_payload.get('total_lots_count', 0)} • Активных: {lots_payload.get('active_lots_count', 0)}",
                                        size=12,
                                        color=TEXT_SECONDARY,
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=12,
                                controls=[
                                    ft.Row(
                                        spacing=6,
                                        controls=[
                                            ft.Text("Скрыть все", size=12, color=TEXT_SECONDARY),
                                            ft.Switch(
                                                value=bool(lots_payload.get("global_hidden")),
                                                active_color=TEXT_PRIMARY,
                                                active_track_color=ACCENT_AMBER,
                                                on_change=toggle_global_hide,
                                            ),
                                        ],
                                    ),
                                    ft.Button(
                                        content="Поднять все",
                                        icon=ft.Icons.ARROW_UPWARD,
                                        bgcolor=ACCENT_INDIGO,
                                        color=TEXT_PRIMARY,
                                        on_click=raise_all_lots,
                                        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    *(lot_rows or [ft.Text("Лоты не найдены или FunPay не подключён.", size=13, color=TEXT_MUTED)]),
                ],
            )
        elif state["nav"] == "stats":
            period = state.get("stats_period", "week")
            stats_data = state.get("stats_data") or {}

            async def _bg_fetch_stats() -> None:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        sr = await client.get(f"{base_url}/api/stats/summary", params={"period": period}, headers=headers)
                        if sr.status_code == 200:
                            state["stats_data"] = sr.json()
                            if state["stage"] == "dashboard" and state["nav"] == "stats":
                                await render_dashboard_stage(fetch_fresh=False)
                except Exception:
                    pass

            if not stats_data or stats_data.get("period") != period:
                asyncio.create_task(_bg_fetch_stats())

            chart_rows = stats_data.get("revenue_chart", [])
            max_rev = max([float(c.get("revenue", 0.0)) for c in chart_rows] + [1.0])

            def period_btn(p_key: str, lbl: str) -> ft.Button:
                act = period == p_key

                async def set_p(_: ft.ControlEvent) -> None:
                    state["stats_period"] = p_key
                    await render_dashboard_stage()

                return ft.Button(
                    content=lbl,
                    bgcolor=ACCENT_INDIGO if act else BG_ELEVATED,
                    color=TEXT_PRIMARY if act else TEXT_SECONDARY,
                    on_click=set_p,
                    style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
                )

            bars = ft.Row(
                alignment=ft.MainAxisAlignment.START,
                vertical_alignment=ft.CrossAxisAlignment.END,
                spacing=12,
                controls=[
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.Text(f"{c['revenue']:.0f}₽", size=10, color=ACCENT_EMERALD),
                            ft.Container(
                                width=34,
                                height=max(8, int((float(c["revenue"]) / max_rev) * 120)),
                                bgcolor=ACCENT_INDIGO,
                                border_radius=6,
                            ),
                            ft.Text(c["date"][5:], size=10, color=TEXT_MUTED),
                        ],
                    )
                    for c in chart_rows[-14:]
                ]
                or [ft.Text("Нет продаж за выбранный период.", size=12, color=TEXT_MUTED)],
            )

            top_rows = [
                ft.Container(
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=10,
                    padding=12,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(tp["title"], size=13, color=TEXT_PRIMARY, expand=True),
                            ft.Text(f"{tp['count']} шт. • {tp['revenue']:.2f} ₽", size=13, weight=ft.FontWeight.W_600, color=ACCENT_EMERALD),
                        ],
                    ),
                )
                for tp in stats_data.get("top_products", [])
            ]

            body = ft.Column(
                spacing=16,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Статистика", size=22, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                            ft.Row(spacing=8, controls=[period_btn("day", "День"), period_btn("week", "Неделя"), period_btn("month", "Месяц")]),
                        ],
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            kpi_card("Выручка", f"{stats_data.get('total_revenue', 0.0):.2f} ₽", f"За {period}", ACCENT_EMERALD),
                            kpi_card("Заказы", str(stats_data.get("total_orders", 0)), "Успешных продаж", ACCENT_CYAN),
                            kpi_card("Средний чек", f"{stats_data.get('average_check', 0.0):.2f} ₽", "На заказ", ACCENT_AMBER),
                        ],
                    ),
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=18,
                        content=ft.Column(
                            spacing=12,
                            controls=[
                                ft.Text("График выручки", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                bars,
                            ],
                        ),
                    ),
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=14,
                        padding=18,
                        content=ft.Column(
                            spacing=10,
                            controls=[
                                ft.Text("Топ товаров", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                *(top_rows or [ft.Text("Пока нет данных.", size=12, color=TEXT_MUTED)]),
                            ],
                        ),
                    ),
                ],
            )
        elif state["nav"] == "orders":
            orders_list: list[dict] = state["orders_cache"] or []

            async def _bg_fetch_orders() -> None:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        o_resp = await client.get(f"{base_url}/api/orders", headers=headers)
                        if o_resp.status_code == 200:
                            state["orders_cache"] = o_resp.json()
                            if state["stage"] == "dashboard" and state["nav"] == "orders":
                                await render_dashboard_stage(fetch_fresh=False)
                except Exception:
                    pass

            if state["orders_cache"] is None:
                asyncio.create_task(_bg_fetch_orders())

            order_rows = []
            for o in orders_list:
                oid = str(o.get("order_id") or o.get("id") or "")

                async def on_confirm_order(_: ft.ControlEvent, order_id: str = oid) -> None:
                    try:
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            await client.post(
                                f"{base_url}/api/orders/{order_id}/status",
                                json={"action": "confirm"},
                                headers=headers,
                            )
                    except Exception:
                        pass
                    await render_dashboard_stage()

                order_rows.append(
                    ft.Container(
                        bgcolor=BG_CARD,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=12,
                        padding=14,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            f"#{oid} • {o.get('description')}",
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Text(
                                            f"Покупатель: {o.get('buyer')} • {o.get('date')}",
                                            size=11,
                                            color=TEXT_SECONDARY,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=10,
                                    controls=[
                                        ft.Column(
                                            horizontal_alignment=ft.CrossAxisAlignment.END,
                                            spacing=2,
                                            controls=[
                                                ft.Text(f"{o.get('price', 0.0):.2f} ₽", size=14, weight=ft.FontWeight.BOLD, color=ACCENT_EMERALD),
                                                ft.Text(str(o.get("status", "")), size=11, color=ACCENT_CYAN),
                                            ],
                                        ),
                                        ft.OutlinedButton(
                                            content="Подтвердить",
                                            on_click=on_confirm_order,
                                            style=ft.ButtonStyle(
                                                color=TEXT_PRIMARY,
                                                side=ft.BorderSide(1, BORDER_SUBTLE),
                                                shape=ft.RoundedRectangleBorder(radius=8),
                                            ),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

            body = ft.Column(
                spacing=14,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Заказы", size=22, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                            ft.OutlinedButton(
                                content="Обновить",
                                icon=ft.Icons.REFRESH,
                                on_click=lambda _: page.run_task(render_dashboard_stage),
                                style=ft.ButtonStyle(
                                    color=TEXT_PRIMARY,
                                    side=ft.BorderSide(1, BORDER_SUBTLE),
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                ),
                            ),
                        ],
                    ),
                    *(order_rows or [ft.Text("Заказов пока нет или FunPay не подключён.", size=13, color=TEXT_SECONDARY)]),
                ],
            )
        else:
            chats_list: list[dict] = state["chats_cache"] or []
            chat_messages: list[dict] = state.get("chat_messages_cache") or []

            async def _bg_fetch_chats() -> None:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        c_resp = await client.get(f"{base_url}/api/chats", headers=headers)
                        if c_resp.status_code == 200:
                            state["chats_cache"] = c_resp.json()
                        if state.get("selected_chat_id") is None and state["chats_cache"]:
                            state["selected_chat_id"] = state["chats_cache"][0]["chat_id"]
                        if state.get("selected_chat_id") is not None:
                            m_resp = await client.get(
                                f"{base_url}/api/chats/{state['selected_chat_id']}/messages",
                                headers=headers,
                            )
                            if m_resp.status_code == 200:
                                state["chat_messages_cache"] = m_resp.json()
                        if state["stage"] == "dashboard" and state["nav"] == "messages":
                            await render_dashboard_stage(fetch_fresh=False)
                except Exception:
                    pass

            if state["chats_cache"] is None:
                asyncio.create_task(_bg_fetch_chats())

            msg_input = ft.TextField(
                hint_text="Написать сообщение...",
                bgcolor=BG_MAIN,
                border_color=BORDER_SUBTLE,
                focused_border_color=ACCENT_INDIGO,
                color=TEXT_PRIMARY,
                expand=True,
            )

            async def send_msg(_: ft.ControlEvent) -> None:
                cid = state.get("selected_chat_id")
                txt = (msg_input.value or "").strip()
                if not cid or not txt:
                    return
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        await client.post(
                            f"{base_url}/api/chats/{cid}/send",
                            json={"text": txt},
                            headers=headers,
                        )
                except Exception:
                    pass
                await render_dashboard_stage()

            dialog_cards = []
            for ch in chats_list:
                cid = ch["chat_id"]
                is_sel = state.get("selected_chat_id") == cid

                async def select_chat(_: ft.ControlEvent, target_cid: int = cid) -> None:
                    state["selected_chat_id"] = target_cid
                    await render_dashboard_stage()

                dialog_cards.append(
                    ft.Container(
                        bgcolor=BG_ELEVATED if is_sel else BG_CARD,
                        border=ft.Border.all(1, ACCENT_INDIGO if is_sel else BORDER_SUBTLE),
                        border_radius=10,
                        padding=12,
                        on_click=select_chat,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(ch.get("name") or "Чат", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        ft.Text((ch.get("last_message") or "")[:40], size=11, color=TEXT_MUTED),
                                    ],
                                ),
                                ft.Container(
                                    visible=bool(ch.get("unread")),
                                    width=8,
                                    height=8,
                                    border_radius=4,
                                    bgcolor=ACCENT_INDIGO,
                                ),
                            ],
                        ),
                    )
                )

            msg_bubbles = [
                ft.Container(
                    bgcolor=BG_ELEVATED if m.get("by_bot") else BG_CARD,
                    border=ft.Border.all(1, ACCENT_INDIGO if m.get("by_bot") else BORDER_SUBTLE),
                    border_radius=10,
                    padding=10,
                    content=ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text(m.get("author") or "Пользователь", size=11, weight=ft.FontWeight.W_600, color=ACCENT_CYAN if m.get("by_bot") else TEXT_SECONDARY),
                            ft.Text(m.get("text") or "", size=13, color=TEXT_PRIMARY),
                        ],
                    ),
                )
                for m in chat_messages[-30:]
            ]

            body = ft.Column(
                spacing=14,
                controls=[
                    ft.Text("Чаты", size=22, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                    ft.Row(
                        spacing=14,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Container(
                                width=280,
                                height=520,
                                content=ft.Column(
                                    scroll=ft.ScrollMode.AUTO,
                                    spacing=8,
                                    controls=dialog_cards or [ft.Text("Диалогов нет.", size=12, color=TEXT_MUTED)],
                                ),
                            ),
                            ft.Container(
                                expand=True,
                                height=520,
                                bgcolor=BG_CARD,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=14,
                                padding=14,
                                content=ft.Column(
                                    expand=True,
                                    spacing=10,
                                    controls=[
                                        ft.Column(
                                            expand=True,
                                            scroll=ft.ScrollMode.AUTO,
                                            spacing=8,
                                            controls=msg_bubbles or [ft.Text("Выберите чат слева.", size=12, color=TEXT_MUTED)],
                                        ),
                                        ft.Row(
                                            spacing=8,
                                            controls=[
                                                msg_input,
                                                ft.Button(
                                                    content="Отправить",
                                                    bgcolor=ACCENT_INDIGO,
                                                    color=TEXT_PRIMARY,
                                                    height=46,
                                                    on_click=send_msg,
                                                    style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    ),
                ],
            )

        if not license_active:
            body.controls.insert(
                0,
                ft.Container(
                    bgcolor="#3B1117",
                    border=ft.Border.all(1, ACCENT_ROSE),
                    border_radius=10,
                    padding=14,
                    content=ft.Text(
                        "Подписка неактивна. Свяжитесь с поддержкой",
                        size=13,
                        weight=ft.FontWeight.W_600,
                        color=ACCENT_ROSE,
                    ),
                ),
            )

        if dash_error:
            body.controls.insert(
                0,
                ft.Container(
                    bgcolor="#2A1215",
                    border=ft.Border.all(1, ACCENT_ROSE),
                    border_radius=10,
                    padding=12,
                    content=ft.Text(dash_error, size=12, color=ACCENT_ROSE),
                ),
            )

        if state["dash_shell"] is None:
            sidebar_box = ft.Container(content=build_sidebar())
            body_col = ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[body],
            )
            shell = ft.Row(
                expand=True,
                spacing=0,
                controls=[
                    sidebar_box,
                    ft.Container(
                        expand=True,
                        bgcolor=BG_MAIN,
                        padding=28,
                        content=body_col,
                    ),
                ],
            )
            state["dash_sidebar_box"] = sidebar_box
            state["dash_body_col"] = body_col
            state["dash_shell"] = shell
            page.controls.clear()
            page.add(shell)
            page.update()
        else:
            state["dash_sidebar_box"].content = build_sidebar()
            state["dash_body_col"].controls = [body]
            state["dash_shell"].update()
        async def listen_funpay_socket() -> None:
            try:
                import socketio  # noqa: PLC0415
            except ImportError:
                return

            sio_client = socketio.AsyncClient()

            @sio_client.on("funpay_update")
            @sio_client.on("funpay_profile_update")
            async def on_funpay_update(data: dict) -> None:
                state["funpay_profile"] = data
                if state["stage"] == "dashboard" and state["nav"] in ("accounts", "home"):
                    await render_dashboard_stage()

            @sio_client.on("chats_update")
            @sio_client.on("chat_message")
            async def on_chats_update(data: dict) -> None:
                if isinstance(data, dict) and isinstance(data.get("chats"), list):
                    state["chats_cache"] = data["chats"]
                if state["stage"] == "dashboard" and (
                    state["nav"] == "messages"
                    or (state["nav"] == "accounts" and state.get("acc_tab") == "chats")
                ):
                    await render_dashboard_stage()

            @sio_client.on("lots_update")
            async def on_lots_update(data: dict) -> None:
                if isinstance(data, dict) and "lots" in data:
                    state["lots_cache"] = data
                if state["stage"] == "dashboard" and (
                    state["nav"] == "lots"
                    or (state["nav"] == "accounts" and state.get("acc_tab") == "lots")
                ):
                    await render_dashboard_stage()

            @sio_client.on("orders_update")
            @sio_client.on("new_order")
            async def on_orders_update(data: dict) -> None:
                if isinstance(data, dict) and isinstance(data.get("orders"), list):
                    state["orders_cache"] = data["orders"]
                if state["stage"] == "dashboard" and (
                    state["nav"] == "orders"
                    or (state["nav"] == "accounts" and state.get("acc_tab") == "orders")
                ):
                    await render_dashboard_stage()

            @sio_client.on("stats_update")
            async def on_stats_update(data: dict) -> None:
                state["stats_data"] = data
                if state["stage"] == "dashboard" and state["nav"] == "stats":
                    await render_dashboard_stage()

            @sio_client.on("log")
            @sio_client.on("plugin_log")
            async def on_plugin_log(data: dict) -> None:
                msg = f"[{data.get('level', 'info').upper()}] [{data.get('plugin', 'worker')}] {data.get('message', '')}"
                state["live_logs"].append(msg)
                state["live_logs"] = state["live_logs"][-100:]
                if state["stage"] == "dashboard" and state["nav"] == "plugins":
                    await render_dashboard_stage()

            try:
                await sio_client.connect(
                    base_url,
                    auth={"token": state["token"]} if state["token"] else None,
                    transports=["websocket"],
                )
                await sio_client.wait()
            except asyncio.CancelledError:
                await sio_client.disconnect()
            except Exception:
                pass

        if state["sio_task"] is None or state["sio_task"].done():
            state["sio_task"] = asyncio.create_task(listen_funpay_socket())

        async def auto_sync_loop() -> None:
            try:
                while True:
                    await asyncio.sleep(12)
                    if state["stage"] != "dashboard" or state.get("funpay_rebind"):
                        continue
                    if state["nav"] == "accounts" and state.get("funpay_profile") is None:
                        continue
                    await refresh_dashboard_data()
                    if state["nav"] in ("home", "accounts", "lots", "orders", "stats"):
                        await render_dashboard_stage(fetch_fresh=False)
                    elif state["nav"] == "messages" and state.get("selected_chat_id") is None:
                        await render_dashboard_stage(fetch_fresh=False)
            except asyncio.CancelledError:
                pass

        if state["sync_task"] is None or state["sync_task"].done():
            state["sync_task"] = asyncio.create_task(auto_sync_loop())


    load_session()
    if state["worker_connected"] and state["token"]:
        await render_dashboard_stage()
    elif state["tg_verified"]:
        await render_worker_stage()
    else:
        await render_auth_stage()


if __name__ == "__main__":
    ft.run(main)

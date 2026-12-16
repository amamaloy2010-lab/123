"""Zero-dependency async Steam password changer using .maFile secrets.

Implements Steam's IAuthenticationService JWT login, help.steampowered.com
password recovery/change wizard, and mobileconf HMAC confirmation using only
`aiohttp` + Python standard library (no external `pysteamauth`/`rsa`/`lxml`).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html as html_lib
import json
import re
import secrets
import struct
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp
from yarl import URL

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_ERESULT_HINTS: dict[int, str] = {
    2: "Внутренняя ошибка Steam (Fail / EResult=2)",
    5: "Неверный текущий пароль Steam (InvalidPassword / EResult=5)",
    15: "Доступ запрещён Steam (AccessDenied / EResult=15)",
    20: "Сервис Steam временно недоступен (ServiceUnavailable / EResult=20)",
    42: "Нет совпадений или устаревшая сессия (NoMatch / EResult=42)",
    63: "Требуется подтверждение Steam Guard (EResult=63)",
    84: "Steam временно ограничил число попыток — подождите пару минут (RateLimitExceeded / EResult=84)",
    85: "Недостаточно прав или требуется мобильное подтверждение (EResult=85)",
    88: "Неверный код Steam Guard — проверьте shared_secret и системное время (EResult=88)",
}


class SteamPasswordChangeError(RuntimeError):
    """Raised when changing password on Steam fails at any stage."""


def generate_strong_steam_password(length: int = 16) -> str:
    """Generates an ASCII password meeting Steam complexity requirements."""
    n = max(12, min(28, int(length or 16)))
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    pool = upper + lower + digits
    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        *[secrets.choice(pool) for _ in range(n - 3)],
    ]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def derive_device_id(steam_id: str | int | None = None, shared_secret: str = "", device_id: str = "") -> str:
    """Returns existing mobile device_id or derives a deterministic android:<uuid>."""
    cleaned = str(device_id or "").strip()
    if cleaned:
        return cleaned
    seed = str(steam_id or shared_secret or "steam-rental-device").strip()
    return f"android:{uuid.uuid5(uuid.NAMESPACE_DNS, f'steam-rental:{seed}')}"


def generate_totp_code(shared_secret: str, server_time: int | None = None) -> str:
    """Generates a 5-character Steam Guard TOTP code for the given Unix timestamp."""
    raw = str(shared_secret or "").strip().replace(" ", "")
    if not raw:
        raise SteamPasswordChangeError("Отсутствует shared_secret в данных аккаунта")
    pad = (-len(raw)) % 4
    try:
        key = base64.b64decode(raw + ("=" * pad), validate=True)
    except Exception as exc:
        raise SteamPasswordChangeError(f"Некорректный shared_secret (ожидается base64): {exc}") from exc
    if not key:
        raise SteamPasswordChangeError("Пустой shared_secret")

    ts = int(server_time if server_time is not None else time.time())
    digest = hmac.new(key, struct.pack(">Q", ts // 30), hashlib.sha1).digest()
    offset = digest[19] & 0x0F
    full_code = (
        ((digest[offset] & 0x7F) << 24)
        | ((digest[offset + 1] & 0xFF) << 16)
        | ((digest[offset + 2] & 0xFF) << 8)
        | (digest[offset + 3] & 0xFF)
    )
    alphabet = "23456789BCDFGHJKMNPQRTVWXY"
    chars: list[str] = []
    for _ in range(5):
        chars.append(alphabet[full_code % len(alphabet)])
        full_code //= len(alphabet)
    return "".join(chars)


def build_confirmation_hash(identity_secret: str, server_time: int, tag: str = "conf") -> str:
    """Computes Steam mobileconf HMAC-SHA1 confirmation hash `k`."""
    raw = str(identity_secret or "").strip().replace(" ", "")
    if not raw:
        raise SteamPasswordChangeError(
            "Отсутствует identity_secret из .maFile — без него нельзя автоматически подтвердить смену пароля в Steam"
        )
    pad = (-len(raw)) % 4
    try:
        key = base64.b64decode(raw + ("=" * pad), validate=True)
    except Exception as exc:
        raise SteamPasswordChangeError(f"Некорректный identity_secret (ожидается base64): {exc}") from exc
    msg = struct.pack(">Q", int(server_time)) + tag.encode("utf-8")
    return base64.b64encode(hmac.new(key, msg, hashlib.sha1).digest()).decode("ascii")


def rsa_encrypt_pkcs1_v15(password: str, mod_hex: str, exp_hex: str) -> str:
    """Encrypts password with Steam RSA public key using PKCS#1 v1.5 padding (pure Python)."""
    mod = int(str(mod_hex).strip(), 16)
    exp = int(str(exp_hex).strip(), 16)
    k = (mod.bit_length() + 7) // 8
    msg = password.encode("utf-8")
    if len(msg) > k - 11:
        raise SteamPasswordChangeError("Пароль слишком длинный для RSA-ключа Steam")
    ps_len = k - len(msg) - 3
    ps = bytes((secrets.randbelow(255) + 1) for _ in range(ps_len))
    em = b"\x00\x02" + ps + b"\x00" + msg
    m_int = int.from_bytes(em, "big")
    c_int = pow(m_int, exp, mod)
    return base64.b64encode(c_int.to_bytes(k, "big")).decode("ascii")


# --- Minimal protobuf wire codec (no `protobuf` C-extension/pb2 dependency) ---

def _pb_varint(val: int) -> bytes:
    v = int(val)
    if v < 0:
        v &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = v & 0x7F
        v >>= 7
        if v:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _pb_field_varint(field_num: int, val: int) -> bytes:
    return _pb_varint((field_num << 3) | 0) + _pb_varint(val)


def _pb_field_fixed64(field_num: int, val: int) -> bytes:
    return _pb_varint((field_num << 3) | 1) + struct.pack("<Q", int(val))


def _pb_field_bytes(field_num: int, data: bytes) -> bytes:
    return _pb_varint((field_num << 3) | 2) + _pb_varint(len(data)) + data


def _pb_field_str(field_num: int, text: str) -> bytes:
    return _pb_field_bytes(field_num, text.encode("utf-8"))


def _pb_read_varint(buf: bytes, idx: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while idx < len(buf):
        b = buf[idx]
        idx += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, idx
        shift += 7
    raise ValueError("Truncated protobuf varint")


def _pb_decode(buf: bytes) -> list[tuple[int, int, Any]]:
    idx = 0
    fields: list[tuple[int, int, Any]] = []
    n = len(buf)
    while idx < n:
        tag, idx = _pb_read_varint(buf, idx)
        fnum = tag >> 3
        wtype = tag & 0x07
        if wtype == 0:
            val, idx = _pb_read_varint(buf, idx)
            fields.append((fnum, wtype, val))
        elif wtype == 1:
            val = struct.unpack("<Q", buf[idx : idx + 8])[0]
            idx += 8
            fields.append((fnum, wtype, val))
        elif wtype == 2:
            ln, idx = _pb_read_varint(buf, idx)
            val = buf[idx : idx + ln]
            idx += ln
            fields.append((fnum, wtype, val))
        elif wtype == 5:
            val = buf[idx : idx + 4]
            idx += 4
            fields.append((fnum, wtype, val))
        else:
            raise ValueError(f"Unsupported protobuf wire type {wtype}")
    return fields


def _pb_first(fields: list[tuple[int, int, Any]], fnum: int, default: Any = None) -> Any:
    for fn, _, val in fields:
        if fn == fnum:
            return val
    return default


def _extract_html_error(html_text: str) -> str:
    m = re.search(r'id=["\']error_description["\'][^>]*>(.*?)</', html_text, flags=re.S | re.I)
    if m:
        txt = re.sub(r"<[^>]+>", " ", html_lib.unescape(m.group(1)))
        cleaned = re.sub(r"\s+", " ", txt).strip()
        if cleaned:
            return cleaned
    return ""


def _raise_if_eresult(resp: aiohttp.ClientResponse, stage: str) -> None:
    hdr = resp.headers.get("X-eresult")
    if hdr is None or hdr == "":
        return
    try:
        code = int(hdr)
    except ValueError:
        return
    if code == 1:
        return
    hint = _ERESULT_HINTS.get(code, f"Steam вернул ошибку EResult={code}")
    raise SteamPasswordChangeError(f"{stage}: {hint}")


class SteamPasswordChanger:
    """Async client for logging into Steam and changing password via .maFile."""

    def __init__(
        self,
        *,
        login: str,
        old_password: str,
        shared_secret: str,
        identity_secret: str,
        steam_id: str | int | None = None,
        device_id: str = "",
        base_api_url: str = "https://api.steampowered.com",
        base_login_url: str = "https://login.steampowered.com",
        base_community_url: str = "https://steamcommunity.com",
        base_store_url: str = "https://store.steampowered.com",
        base_help_url: str = "https://help.steampowered.com",
        timeout_sec: float = 30.0,
    ) -> None:
        self.login = str(login or "").strip()
        self.old_password = str(old_password or "")
        self.shared_secret = str(shared_secret or "").strip()
        self.identity_secret = str(identity_secret or "").strip()
        self.steam_id = int(str(steam_id).strip()) if str(steam_id or "").strip().isdigit() else 0
        self.device_id = derive_device_id(self.steam_id or self.login, self.shared_secret, device_id)
        self.api_url = base_api_url.rstrip("/")
        self.login_url = base_login_url.rstrip("/")
        self.community_url = base_community_url.rstrip("/")
        self.store_url = base_store_url.rstrip("/")
        self.help_url = base_help_url.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self._time_offset = 0
        self._last_totp_chunk = -1
        self._access_token = ""

    def _get_cookie_value(self, session: aiohttp.ClientSession, name: str, url: str) -> str:
        host = (urlparse(url).hostname or "").lower()
        domainless = ""
        for cookie in session.cookie_jar:
            if cookie.key != name:
                continue
            dom = str(cookie.get("domain") or "").lstrip(".").lower()
            if not dom:
                if not domainless:
                    domainless = cookie.value
                continue
            if host == dom or host.endswith("." + dom):
                return cookie.value
        return domainless

    def _get_sessionid(self, session: aiohttp.ClientSession, url: str) -> str:
        return self._get_cookie_value(session, "sessionid", url)

    async def _server_time(self, session: aiohttp.ClientSession) -> int:
        try:
            async with session.post(f"{self.api_url}/ITwoFactorService/QueryTime/v0001") as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    st = int((data.get("response") or {}).get("server_time") or 0)
                    if st > 0:
                        self._time_offset = st - int(time.time())
                        return st
        except Exception:
            pass
        return int(time.time()) + self._time_offset

    async def _get_auth_rsa_key(self, session: aiohttp.ClientSession) -> tuple[str, str, int]:
        payload = _pb_field_str(1, self.login)
        async with session.get(
            f"{self.api_url}/IAuthenticationService/GetPasswordRSAPublicKey/v1",
            params={"input_protobuf_encoded": base64.b64encode(payload).decode("ascii")},
        ) as resp:
            _raise_if_eresult(resp, "GetPasswordRSAPublicKey")
            if resp.status >= 400:
                raise SteamPasswordChangeError(f"GetPasswordRSAPublicKey HTTP {resp.status}")
            raw = await resp.read()
        fields = _pb_decode(raw)
        mod = (_pb_first(fields, 1, b"") or b"").decode("ascii", errors="ignore")
        exp = (_pb_first(fields, 2, b"") or b"").decode("ascii", errors="ignore")
        ts = int(_pb_first(fields, 3, 0) or 0)
        if not mod or not exp:
            raise SteamPasswordChangeError("Steam не вернул RSA-ключ авторизации")
        return mod, exp, ts

    async def _authenticate_jwt(
        self,
        session: aiohttp.ClientSession,
        *,
        platform_type: int = 2,
        website_id: str = "Community",
    ) -> tuple[str, str]:
        mod, exp, rsa_ts = await self._get_auth_rsa_key(session)
        enc_pwd = rsa_encrypt_pkcs1_v15(self.old_password, mod, exp)

        begin_req = b"".join([
            _pb_field_str(1, BROWSER_UA),
            _pb_field_str(2, self.login),
            _pb_field_str(3, enc_pwd),
            _pb_field_varint(4, rsa_ts),
            _pb_field_varint(5, 1),  # remember_login = True
            _pb_field_varint(6, platform_type),  # 2 = WebBrowser, 3 = MobileApp
            _pb_field_varint(7, 1),  # k_ESessionPersistence_Persistent = 1
            _pb_field_str(8, website_id),
        ])
        async with session.post(
            f"{self.api_url}/IAuthenticationService/BeginAuthSessionViaCredentials/v1",
            data={"input_protobuf_encoded": base64.b64encode(begin_req).decode("ascii")},
            headers={"User-Agent": BROWSER_UA},
        ) as resp:
            _raise_if_eresult(resp, "Авторизация Steam")
            if resp.status >= 400:
                raise SteamPasswordChangeError(f"Авторизация Steam: HTTP {resp.status}")
            begin_raw = await resp.read()

        begin_fields = _pb_decode(begin_raw)
        client_id = int(_pb_first(begin_fields, 1, 0) or 0)
        request_id = _pb_first(begin_fields, 2, b"") or b""
        steam_id = int(_pb_first(begin_fields, 5, 0) or 0)
        if steam_id:
            self.steam_id = steam_id

        allowed_types: list[int] = []
        for fnum, _, val in begin_fields:
            if fnum == 4 and isinstance(val, (bytes, bytearray)):
                sub = _pb_decode(bytes(val))
                ctype = _pb_first(sub, 1, 0)
                if ctype is not None:
                    allowed_types.append(int(ctype))

        if not client_id or not request_id:
            raise SteamPasswordChangeError("Steam не выдал auth session (возможно неверный пароль или капча)")

        if 3 in allowed_types or not allowed_types:
            server_ts = await self._server_time(session)
            cur_chunk = int(server_ts) // 30
            if self._last_totp_chunk == cur_chunk:
                wait_sec = 31 - (int(server_ts) % 30)
                await asyncio.sleep(max(1, min(32, wait_sec)))
                server_ts = await self._server_time(session)
                cur_chunk = int(server_ts) // 30
            self._last_totp_chunk = cur_chunk
            code = generate_totp_code(self.shared_secret, server_ts)
            upd_req = b"".join([
                _pb_field_varint(1, client_id),
                _pb_field_fixed64(2, self.steam_id or steam_id),
                _pb_field_str(3, code),
                _pb_field_varint(4, 3),  # k_EAuthSessionGuardType_DeviceCode = 3
            ])
            async with session.post(
                f"{self.api_url}/IAuthenticationService/UpdateAuthSessionWithSteamGuardCode/v1",
                data={"input_protobuf_encoded": base64.b64encode(upd_req).decode("ascii")},
                headers={"User-Agent": BROWSER_UA},
            ) as resp:
                _raise_if_eresult(resp, "Подтверждение кода Steam Guard")
                await resp.read()
        elif 2 in allowed_types:
            raise SteamPasswordChangeError("На аккаунте включён Steam Guard по почте вместо мобильного .maFile")

        refresh_token = ""
        access_token = ""
        for attempt in range(4):
            poll_req = b"".join([
                _pb_field_varint(1, client_id),
                _pb_field_bytes(2, request_id),
            ])
            async with session.post(
                f"{self.api_url}/IAuthenticationService/PollAuthSessionStatus/v1",
                data={"input_protobuf_encoded": base64.b64encode(poll_req).decode("ascii")},
                headers={"User-Agent": BROWSER_UA},
            ) as resp:
                _raise_if_eresult(resp, "Получение JWT токена Steam")
                if resp.status >= 400:
                    raise SteamPasswordChangeError(f"PollAuthSessionStatus: HTTP {resp.status}")
                poll_raw = await resp.read()
            poll_fields = _pb_decode(poll_raw)
            rt_bytes = _pb_first(poll_fields, 3, b"") or b""
            at_bytes = _pb_first(poll_fields, 4, b"") or b""
            refresh_token = rt_bytes.decode("utf-8", errors="ignore")
            access_token = at_bytes.decode("utf-8", errors="ignore")
            if refresh_token:
                break
            if attempt < 3:
                await asyncio.sleep(1.0)

        if not refresh_token:
            raise SteamPasswordChangeError("Steam не вернул refresh_token после ввода кода Steam Guard")
        return refresh_token, access_token

    async def _login_to_steam(self, session: aiohttp.ClientSession) -> None:
        # Step 1: Hydrate initial sessionid cookie
        async with session.get(self.community_url, headers={"User-Agent": BROWSER_UA}) as resp:
            await resp.read()

        refresh_token, access_token = await self._authenticate_jwt(
            session, platform_type=2, website_id="Community"
        )
        if access_token:
            self._access_token = access_token

        comm_sessionid = self._get_sessionid(session, self.community_url) or secrets.token_hex(12)
        async with session.post(
            f"{self.login_url}/jwt/finalizelogin",
            data={
                "nonce": refresh_token,
                "sessionid": comm_sessionid,
                "redir": f"{self.community_url}/login/home/?goto=",
            },
            headers={"Origin": self.community_url, "User-Agent": BROWSER_UA},
        ) as resp:
            _raise_if_eresult(resp, "FinalizeLogin Steam")
            fin_data = await resp.json(content_type=None)

        if fin_data.get("steamID") and str(fin_data["steamID"]).isdigit():
            self.steam_id = int(fin_data["steamID"])

        transfer_info = fin_data.get("transfer_info") or []
        if not transfer_info:
            raise SteamPasswordChangeError("Steam не вернул transfer_info при входе")

        for item in transfer_info:
            t_url = str(item.get("url") or "")
            t_params = item.get("params") or {}
            if not t_url:
                continue
            async with session.post(
                t_url,
                data={
                    "nonce": str(t_params.get("nonce") or ""),
                    "auth": str(t_params.get("auth") or ""),
                    "steamID": str(self.steam_id),
                },
                headers={
                    "User-Agent": BROWSER_UA,
                    "Origin": self.community_url,
                    "Referer": f"{self.community_url}/",
                },
            ) as resp:
                await resp.read()

        # Ensure help.steampowered.com and store.steampowered.com have steamLoginSecure before warm-up GETs
        comm_sls = self._get_cookie_value(session, "steamLoginSecure", self.community_url)
        if not comm_sls and self.steam_id and self._access_token:
            comm_sls = f"{self.steam_id}%7C%7C{self._access_token}"
        if comm_sls:
            for dom_u in (self.store_url, self.help_url):
                if not self._get_cookie_value(session, "steamLoginSecure", dom_u):
                    session.cookie_jar.update_cookies(
                        {"steamLoginSecure": comm_sls},
                        response_url=URL(dom_u),
                    )

        # Touch store and help domains so sessionid cookies are initialized on them
        for base_u, init_u in (
            (self.community_url, self.community_url),
            (self.store_url, self.store_url),
            (self.help_url, f"{self.help_url}/en/"),
        ):
            session.cookie_jar.update_cookies(
                {"Steam_Language": "english"},
                response_url=URL(base_u),
            )
            if init_u != self.community_url:
                async with session.get(init_u, headers={"User-Agent": BROWSER_UA}) as resp:
                    await resp.read()

    async def _json_call(
        self,
        session: aiohttp.ClientSession,
        method: str,
        url: str,
        *,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        referer: str | None = None,
        stage: str = "Steam Help",
    ) -> dict[str, Any]:
        headers = {
            "Accept": "*/*",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": BROWSER_UA,
        }
        if method.upper() == "POST":
            headers["Origin"] = self.help_url
        if referer:
            headers["Referer"] = referer
        async with session.request(method, url, data=data, params=params, headers=headers) as resp:
            _raise_if_eresult(resp, stage)
            if resp.status >= 400:
                raise SteamPasswordChangeError(f"{stage}: HTTP {resp.status}")
            text = await resp.text()
        try:
            payload = json.loads(text)
        except Exception as exc:
            err = _extract_html_error(text)
            raise SteamPasswordChangeError(err or f"{stage}: некорректный ответ сервера") from exc
        if isinstance(payload, dict):
            if payload.get("errorMsg"):
                raise SteamPasswordChangeError(str(payload["errorMsg"]))
            if payload.get("error") and isinstance(payload["error"], str):
                raise SteamPasswordChangeError(str(payload["error"]))
            suc = payload.get("success")
            if suc is False:
                err_txt = str(payload.get("message") or payload.get("msg") or "Steam вернул success=false")
                raise SteamPasswordChangeError(f"{stage}: {err_txt}")
            if isinstance(suc, int) and not isinstance(suc, bool) and suc != 1:
                hint = _ERESULT_HINTS.get(suc, f"EResult={suc}")
                raise SteamPasswordChangeError(f"{stage}: {hint}")
        return payload if isinstance(payload, dict) else {}

    async def _get_rsa_key_for_help(
        self,
        session: aiohttp.ClientSession,
        help_sid: str,
        stage: str,
    ) -> tuple[str, str, str]:
        try:
            rsa = await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/login/getrsakey/",
                data={"sessionid": help_sid, "username": self.login},
                stage=stage,
            )
            mod = str(rsa.get("publickey_mod") or "").strip()
            exp = str(rsa.get("publickey_exp") or "").strip()
            ts = str(rsa.get("timestamp") or "").strip()
            if mod and exp:
                return mod, exp, ts
        except Exception:
            pass
        mod, exp, ts_int = await self._get_auth_rsa_key(session)
        return mod, exp, str(ts_int)

    @staticmethod
    def _extract_wizard_params(html_body: str, real_url: Any) -> dict[str, str]:
        q = real_url.query if real_url else {}
        s_val = str(q.get("s") or "").strip()
        acc_val = str(q.get("account") or "").strip()
        reset_val = str(q.get("reset") or "").strip()
        issue_val = str(q.get("issueid") or "").strip()
        lost_val = str(q.get("lost") or "").strip()

        if not s_val or not acc_val:
            for m in re.finditer(
                r"(?:HelpWithLoginInfoEnterCode|HelpWithLoginInfoReset|HelpChangePassword)\?([^\"'<>\s]+)",
                html_body or "",
                flags=re.I,
            ):
                qs = parse_qs(html_lib.unescape(m.group(1)))
                cand_s = str((qs.get("s") or [""])[0]).strip()
                cand_acc = str((qs.get("account") or [""])[0]).strip()
                if cand_s and cand_acc:
                    s_val = cand_s
                    acc_val = cand_acc
                    reset_val = reset_val or str((qs.get("reset") or [""])[0]).strip()
                    issue_val = issue_val or str((qs.get("issueid") or [""])[0]).strip()
                    lost_val = lost_val or str((qs.get("lost") or [""])[0]).strip()
                    break

        if not s_val or not acc_val:
            m_sa = re.search(
                r"[?&]s=(\d+)&(?:amp;)?account=([^&\"'\s<>]+)",
                html_body or "",
                flags=re.I,
            )
            if m_sa:
                s_val = m_sa.group(1).strip()
                acc_val = html_lib.unescape(m_sa.group(2)).strip()

        g_sid = ""
        m_sid = re.search(r"g_sessionID\s*=\s*[\"']([^\"']+)[\"']", html_body or "")
        if m_sid:
            g_sid = m_sid.group(1).strip()

        return {
            "s": s_val,
            "account": acc_val,
            "reset": reset_val or "1",
            "issueid": issue_val,
            "lost": lost_val or "0",
            "g_sessionID": g_sid,
        }

    async def _confirm_password_change_in_mobileconf(
        self,
        session: aiohttp.ClientSession,
        creator_id: str,
    ) -> bool:
        if not self.steam_id:
            raise SteamPasswordChangeError("Не определён SteamID64 аккаунта для мобильного подтверждения")

        last_err = ""
        mobile_refreshed = False
        now_start = int(time.time())
        for attempt in range(6):
            server_ts = await self._server_time(session)
            conf_hash = build_confirmation_hash(self.identity_secret, server_ts, tag="conf")
            async with session.get(
                f"{self.community_url}/mobileconf/getlist",
                cookies={
                    "mobileClient": "ios",
                    "mobileClientVersion": "2.0.20",
                    "steamid": str(self.steam_id),
                    "Steam_Language": "english",
                },
                params={
                    "p": self.device_id,
                    "a": str(self.steam_id),
                    "k": conf_hash,
                    "t": str(server_ts),
                    "m": "react",
                    "tag": "conf",
                },
                headers={"User-Agent": BROWSER_UA},
            ) as resp:
                txt = await resp.text()
                http_status = resp.status
            try:
                res = json.loads(txt)
            except Exception:
                res = {}

            if res.get("needauth") and not mobile_refreshed:
                mobile_refreshed = True
                try:
                    _, mob_at = await self._authenticate_jwt(
                        session, platform_type=3, website_id="Mobile"
                    )
                    if mob_at and self.steam_id:
                        session.cookie_jar.update_cookies(
                            {"steamLoginSecure": f"{self.steam_id}%7C%7C{mob_at}"},
                            response_url=URL(self.community_url),
                        )
                        continue
                except Exception as mob_exc:
                    last_err = f"mobileconf needauth ({mob_exc})"
            if res.get("needauth"):
                last_err = "Steam mobileconf отклонил сессию (needauth=true)"
            elif res.get("success") is False:
                last_err = str(res.get("message") or res.get("detail") or "mobileconf error")
            else:
                confs = res.get("conf") or []
                target_conf = next(
                    (c for c in confs if str(c.get("creator_id") or "").strip() == str(creator_id).strip()),
                    None,
                )
                if target_conf is None:
                    for c in confs:
                        ctype = int(c.get("type") or 0) if str(c.get("type") or "").isdigit() else 0
                        ctime = int(c.get("creation_time") or 0) if str(c.get("creation_time") or "").isdigit() else 0
                        htext = f"{c.get('headline') or ''} {' '.join(c.get('summary') or [])}".lower()
                        if ctype in (2, 3):
                            continue
                        if ctype in (5, 6, 12) or (
                            ctime >= (now_start - 180)
                            and any(k in htext for k in ("password", "recover", "парол", "восстанов", "account"))
                        ):
                            target_conf = c
                            break
                if target_conf is not None:
                    allow_ts = await self._server_time(session)
                    allow_hash = build_confirmation_hash(self.identity_secret, allow_ts, tag="allow")
                    async with session.get(
                        f"{self.community_url}/mobileconf/ajaxop",
                        cookies={
                            "mobileClient": "ios",
                            "mobileClientVersion": "2.0.20",
                            "steamid": str(self.steam_id),
                            "Steam_Language": "english",
                        },
                        params={
                            "op": "allow",
                            "p": self.device_id,
                            "a": str(self.steam_id),
                            "k": allow_hash,
                            "t": str(allow_ts),
                            "m": "react",
                            "tag": "allow",
                            "cid": str(target_conf.get("id") or ""),
                            "ck": str(target_conf.get("nonce") or ""),
                        },
                        headers={"User-Agent": BROWSER_UA},
                    ) as op_resp:
                        op_txt = await op_resp.text()
                    try:
                        op_json = json.loads(op_txt)
                    except Exception:
                        op_json = {}
                    if op_json.get("success"):
                        return True
                    last_err = str(op_json.get("message") or op_json.get("detail") or "Не удалось подтвердить смену пароля")
                elif http_status >= 400:
                    last_err = f"mobileconf HTTP {http_status}"
                elif confs:
                    last_err = f"В mobileconf есть {len(confs)} подтв., но ни одно не совпало с creator_id={creator_id}"
            if attempt < 5:
                await asyncio.sleep(2.0)

        raise SteamPasswordChangeError(
            last_err or f"Не найдено мобильное подтверждение смены пароля Steam (creator_id={creator_id})"
        )

    async def change_password(
        self,
        new_password: str,
        *,
        session: aiohttp.ClientSession | None = None,
    ) -> str:
        """Changes the Steam account password and returns the applied new password."""
        target_pwd = str(new_password or "").strip()
        if not target_pwd:
            raise SteamPasswordChangeError("Новый пароль пустой")
        if not self.login or not self.old_password:
            raise SteamPasswordChangeError("Не указан логин или текущий пароль аккаунта")
        if target_pwd == self.old_password:
            raise SteamPasswordChangeError("Новый пароль совпадает со старым")
        if not self.shared_secret or not self.identity_secret:
            raise SteamPasswordChangeError(
                "Для автоматической смены пароля Steam нужны оба секрета из .maFile (shared_secret и identity_secret)"
            )

        own_session = session is None
        if own_session:
            timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
            jar = aiohttp.CookieJar(unsafe=True)
            session = aiohttp.ClientSession(timeout=timeout, cookie_jar=jar)

        assert session is not None
        try:
            await self._login_to_steam(session)

            # 1. Start HelpChangePassword wizard
            async with session.get(
                f"{self.help_url}/en/wizard/HelpChangePassword",
                params={"redir": "store/account/"},
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Referer": f"{self.store_url}/",
                    "User-Agent": BROWSER_UA,
                },
                allow_redirects=True,
            ) as resp:
                html_body = await resp.text()
                wiz = self._extract_wizard_params(html_body, resp.real_url)
                final_url_str = str(resp.real_url or "")

            s_val = wiz["s"]
            acc_val = wiz["account"]
            reset_val = wiz["reset"]
            issue_val = wiz["issueid"]
            lost_val = wiz["lost"]

            if not s_val or not acc_val:
                html_err = _extract_html_error(html_body)
                if not html_err and ("login" in final_url_str.lower() or "HelpWithLogin" in final_url_str):
                    html_err = "Steam отклонил веб-сессию на help.steampowered.com (требуется повторная авторизация)"
                raise SteamPasswordChangeError(
                    html_err or "Steam не открыл форму смены пароля (возможно, сессия отклонена или сработал лимит)"
                )

            help_sid = (
                wiz["g_sessionID"]
                or self._get_sessionid(session, self.help_url)
                or self._get_sessionid(session, self.community_url)
            )
            referer_url = (
                f"{self.help_url}/en/wizard/HelpWithLoginInfoEnterCode"
                f"?s={s_val}&account={acc_val}&reset={reset_val}&lost={lost_val}&issueid={issue_val}"
            )

            # 2. Enter wizard code page
            async with session.get(
                f"{self.help_url}/en/wizard/HelpWithLoginInfoEnterCode",
                params={
                    "s": s_val,
                    "account": acc_val,
                    "reset": reset_val,
                    "lost": lost_val,
                    "issueid": issue_val,
                    "sessionid": help_sid,
                    "wizard_ajax": 1,
                    "gamepad": 0,
                },
                headers={"Accept": "*/*", "X-Requested-With": "XMLHttpRequest", "User-Agent": BROWSER_UA},
            ) as resp:
                await resp.read()

            # 3. Trigger mobile confirmation request (method=8)
            await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/wizard/AjaxSendAccountRecoveryCode",
                data={
                    "sessionid": help_sid,
                    "wizard_ajax": "1",
                    "gamepad": "0",
                    "s": s_val,
                    "method": "8",
                    "link": "",
                    "n": "1",
                },
                referer=referer_url,
                stage="Отправка подтверждения смены пароля",
            )

            # 4. Approve mobile confirmation using identity_secret
            await self._confirm_password_change_in_mobileconf(session, s_val)

            # 5. Poll confirmation & advance recovery wizard
            last_poll_exc: SteamPasswordChangeError | None = None
            for poll_attempt in range(5):
                try:
                    await self._json_call(
                        session,
                        "POST",
                        f"{self.help_url}/en/wizard/AjaxPollAccountRecoveryConfirmation",
                        data={
                            "sessionid": help_sid,
                            "wizard_ajax": "1",
                            "s": s_val,
                            "reset": reset_val,
                            "lost": lost_val,
                            "method": "8",
                            "issueid": issue_val,
                            "gamepad": "0",
                        },
                        referer=referer_url,
                        stage="Опрос подтверждения Steam",
                    )
                    last_poll_exc = None
                    break
                except SteamPasswordChangeError as exc:
                    last_poll_exc = exc
                    if poll_attempt < 4:
                        await asyncio.sleep(1.0)
            if last_poll_exc is not None:
                raise last_poll_exc

            await self._json_call(
                session,
                "GET",
                f"{self.help_url}/en/wizard/AjaxVerifyAccountRecoveryCode",
                params={
                    "code": "",
                    "s": s_val,
                    "reset": reset_val,
                    "lost": lost_val,
                    "method": "8",
                    "issueid": issue_val,
                    "sessionid": help_sid,
                    "wizard_ajax": 1,
                    "gamepad": 0,
                },
                referer=referer_url,
                stage="Проверка восстановления Steam",
            )
            await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/wizard/AjaxAccountRecoveryGetNextStep",
                data={
                    "sessionid": help_sid,
                    "wizard_ajax": "1",
                    "s": s_val,
                    "account": acc_val,
                    "reset": reset_val,
                    "issueid": issue_val,
                    "lost": "2",
                },
                referer=referer_url,
                stage="Переход к проверке текущего пароля",
            )

            # 6. Verify old password on help.steampowered.com
            mod1, exp1, ts1 = await self._get_rsa_key_for_help(
                session, help_sid, "Получение RSA ключа (старый пароль)"
            )
            enc_old = rsa_encrypt_pkcs1_v15(self.old_password, mod1, exp1)
            await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/wizard/AjaxAccountRecoveryVerifyPassword/",
                data={
                    "sessionid": help_sid,
                    "s": s_val,
                    "lost": "2",
                    "reset": "1",
                    "password": enc_old,
                    "rsatimestamp": ts1,
                },
                referer=referer_url,
                stage="Проверка старого пароля Steam",
            )

            # 7. Check availability & commit new password
            avail = await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/wizard/AjaxCheckPasswordAvailable/",
                data={"sessionid": help_sid, "wizard_ajax": "1", "password": target_pwd},
                referer=referer_url,
                stage="Проверка допустимости нового пароля",
            )
            if avail.get("available") is False:
                raise SteamPasswordChangeError("Steam отклонил сгенерированный пароль (available=false)")

            mod2, exp2, ts2 = await self._get_rsa_key_for_help(
                session, help_sid, "Получение RSA ключа (новый пароль)"
            )
            enc_new = rsa_encrypt_pkcs1_v15(target_pwd, mod2, exp2)
            await self._json_call(
                session,
                "POST",
                f"{self.help_url}/en/wizard/AjaxAccountRecoveryChangePassword/",
                data={
                    "sessionid": help_sid,
                    "wizard_ajax": "1",
                    "s": s_val,
                    "account": acc_val,
                    "password": enc_new,
                    "rsatimestamp": ts2,
                },
                referer=referer_url,
                stage="Сохранение нового пароля Steam",
            )
            return target_pwd
        finally:
            if own_session:
                await session.close()


async def change_steam_password(
    *,
    login: str,
    old_password: str,
    shared_secret: str,
    identity_secret: str,
    steam_id: str | int | None = None,
    device_id: str = "",
    new_password: str = "",
    password_length: int = 16,
) -> str:
    """High-level helper: picks a new password (if omitted) and changes it on Steam."""
    pwd = str(new_password or "").strip()
    if not pwd:
        for _ in range(5):
            candidate = generate_strong_steam_password(password_length)
            if candidate != old_password:
                pwd = candidate
                break
    changer = SteamPasswordChanger(
        login=login,
        old_password=old_password,
        shared_secret=shared_secret,
        identity_secret=identity_secret,
        steam_id=steam_id,
        device_id=device_id,
    )
    return await changer.change_password(pwd)

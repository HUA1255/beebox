"""Web QR authorization shared by the interactive probe and service (ADR-0015)."""
from __future__ import annotations

import base64
import io
import time

from urllib.parse import parse_qs, urlsplit

import aiohttp
import qrcode
from bilibili_api import Credential
from bilibili_api.login_v2 import API, Api
from bilibili_api.utils.network import HEADERS

from backend.services.bilibili_login.client import (
    DEFAULT_LOGIN_TIMEOUT_SECONDS, LOGIN_CONFIRMED, LOGIN_FAILED, LOGIN_PENDING,
    LOGIN_SCANNED, QR_CODE_TTL_SECONDS, BilibiliLoginStartFailedError, LoginPoll,
    QRCodePayload, _AsyncRunner, credential_cookies,
)

WEB = API["qrcode"]["web"]
FIELDS = ("SESSDATA", "bili_jct", "DedeUserID")


async def callback(url):
    # Do not follow arbitrary redirects or transfer the ticket to another host.
    async with aiohttp.ClientSession(headers=HEADERS) as session:
        async with session.get(url, allow_redirects=False) as response:
            if response.status not in (200, 302):
                raise ValueError("callback rejected")
            return {k: response.cookies[k].value for k in FIELDS if k in response.cookies}


async def authorize(data, exchange=callback) -> Credential | str:
    if data.get("code") != 0:
        return "unexpected_status"
    url = data.get("url", "")
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    if parsed.scheme != "https" or parsed.fragment:
        return "unexpected_callback"
    if parsed.netloc == "passport.biligame.com" and parsed.path == "/x/passport-login/web/crossDomain":
        if len(query.get("ticket", [])) != 1:
            return "missing_ticket"
        values = await exchange(url)
    elif parsed.netloc == "passport.bilibili.com" and parsed.path == "/x/passport-login/web/crossDomain":
        values = {k: query[k][0] for k in FIELDS if k in query}
    else:
        return "unexpected_callback"
    if not all(values.get(k) for k in FIELDS):
        return "incomplete_login"
    cred = Credential(sessdata=values["SESSDATA"], bili_jct=values["bili_jct"],
                      dedeuserid=values["DedeUserID"], ac_time_value=data.get("refresh_token"))
    if not await cred.check_valid():
        return "login_rejected"
    if not cred.ac_time_value:
        return "valid_without_refresh_token"
    return cred


async def generate():
    result = await Api(credential=Credential(), **WEB["get_qrcode_and_token"]).result
    link = urlsplit(result["url"])
    if link.scheme != "https" or link.netloc not in ("account.bilibili.com", "passport.bilibili.com"):
        raise ValueError("Unexpected QR destination")
    return result["url"], result["qrcode_key"]


async def poll(key):
    return await Api(credential=Credential(), **WEB["get_events"]).update_params(
        qrcode_key=key
    ).result


class WebLoginClient:
    """Each QR code owns one event loop until confirmation, expiry or cancellation."""

    def __init__(self):
        self._runner = None
        self._deadline = 0.0
        self._key = None

    def start(self) -> QRCodePayload:
        self.cancel()
        self._runner = _AsyncRunner(DEFAULT_LOGIN_TIMEOUT_SECONDS)
        try:
            url, self._key = self._runner.run(generate())
            self._deadline = time.monotonic() + QR_CODE_TTL_SECONDS
            image = io.BytesIO()
            qrcode.make(url).save(image, format="PNG")
            data = base64.b64encode(image.getvalue()).decode("ascii")
            return QRCodePayload(LOGIN_PENDING, None, "data:image/png;base64," + data,
                                 QR_CODE_TTL_SECONDS)
        except Exception:
            self.cancel()
            raise BilibiliLoginStartFailedError("Could not start Web QR login") from None

    async def _step(self):
        data = await poll(self._key)
        code = data.get("code")
        if code == 86101:
            return LoginPoll(LOGIN_PENDING)
        if code == 86090:
            return LoginPoll(LOGIN_SCANNED)
        if code == 86038:
            return LoginPoll(LOGIN_FAILED, "The Bilibili QR code expired")
        result = await authorize(data)
        if isinstance(result, str):
            return LoginPoll(LOGIN_FAILED, "Web login could not be verified")
        return LoginPoll(LOGIN_CONFIRMED, cookies=credential_cookies(result), source="web")

    def poll(self) -> LoginPoll:
        if not self._runner or time.monotonic() >= self._deadline:
            return LoginPoll(LOGIN_FAILED, "The Bilibili QR code expired")
        return self._runner.run(self._step())

    def cancel(self) -> None:
        if self._runner:
            self._runner.close()
            self._runner = None
        self._key = None

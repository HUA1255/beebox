"""Offline checks for the isolated Web login experiment."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from scripts import probe_bilibili_web as probe
from backend.services.bilibili_login import web

CALLBACK = "https://passport.biligame.com/x/passport-login/web/crossDomain?ticket=example"
FIELDS = {name: "example" for name in web.FIELDS}


def test_callback_uses_library_headers_without_following_redirects(monkeypatch, capsys):
    session = MagicMock()
    client = MagicMock()
    session.return_value.__aenter__.return_value = client
    client.get.return_value.__aenter__.return_value = Mock(
        status=302, cookies={key: Mock(value=value) for key, value in FIELDS.items()}
    )
    monkeypatch.setattr(web.aiohttp, "ClientSession", session)
    assert asyncio.run(web.callback(CALLBACK)) == FIELDS
    session.assert_called_once_with(headers=web.HEADERS)
    client.get.assert_called_once_with(CALLBACK, allow_redirects=False)
    assert capsys.readouterr().out.strip() == ""


@pytest.mark.parametrize("url", [
    CALLBACK.replace("https:", "http:"),
    CALLBACK.replace(".com/", ".com.invalid/"),
    CALLBACK.split("?")[0],
    CALLBACK.replace("crossDomain", "other"),
])
def test_reject_unexpected_callback(url):
    exchange = AsyncMock()
    result = asyncio.run(web.authorize({"code": 0, "url": url}, exchange))
    assert result in ("missing_ticket", "unexpected_callback")
    exchange.assert_not_awaited()


@pytest.mark.parametrize("valid, token, due, expected", [
    ([False], True, False, "login_rejected"),
    ([True], False, False, "valid_without_refresh_token"),
    ([True], True, False, "valid_not_due"),
    ([True, True], True, True, "renewed"),
    ([True, False], True, True, "renewal_unverified"),
])
def test_confirmed_session(monkeypatch, valid, token, due, expected):
    cred = Mock(ac_time_value="example" if token else None,
                check_valid=AsyncMock(side_effect=valid),
                check_refresh=AsyncMock(return_value=due), refresh=AsyncMock())
    factory = Mock(return_value=cred)
    monkeypatch.setattr(web, "Credential", factory)
    data = {"code": 0, "url": CALLBACK, "refresh_token": cred.ac_time_value}
    exchange = AsyncMock(return_value=FIELDS)
    monkeypatch.setattr(probe, "authorize", lambda data: web.authorize(data, exchange))
    assert asyncio.run(probe.complete(data)) == expected
    exchange.assert_awaited_once_with(CALLBACK)
    assert factory.call_args.kwargs["ac_time_value"] == data["refresh_token"]
    assert cred.refresh.await_count == int(due)
    assert cred.check_valid.await_count == len(valid)


def test_missing_fields_never_start_validation(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(web, "Credential", factory)
    data = {"code": 0, "url": CALLBACK}
    assert asyncio.run(web.authorize(data, AsyncMock(return_value={}))) == "incomplete_login"
    factory.assert_not_called()


@pytest.mark.parametrize("last, expected", [(86038, "expired"), (12345, "unexpected_status")])
def test_polling_stops_without_authorization(monkeypatch, last, expected):
    responses = iter([
        {"url": "https://account.bilibili.com/", "qrcode_key": "example"},
        {"code": 86101}, {"code": 86090}, {"code": last},
    ])

    class FakeApi:
        def update_params(self, **params):
            assert params == {"qrcode_key": "example"}
            return self

        @property
        async def result(self):
            return next(responses)

    monkeypatch.setattr(web, "Api", lambda **kwargs: FakeApi())
    monkeypatch.setattr(probe.asyncio, "sleep", AsyncMock())
    states = []
    result = asyncio.run(probe.probe(Mock(), lambda _, stage: states.append(stage)))
    assert result == expected
    assert states[:3] == ["generate", "waiting", "scanned"]


def test_service_web_login_and_tv_fallback(tmp_path, monkeypatch):
    from backend.services.bilibili_login import client, cookies, service

    monkeypatch.setenv("BEEBOX_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("BEEBOX_BILIBILI_LOGIN", "real")
    monkeypatch.setenv("BEEBOX_BILIBILI_CHANNEL", "tv")
    assert isinstance(client.get_login_client(), client.BilibiliApiLoginClient)
    monkeypatch.delenv("BEEBOX_BILIBILI_CHANNEL")
    monkeypatch.setattr(web, "generate", AsyncMock(return_value=("example", "example")))
    monkeypatch.setattr(web, "poll", AsyncMock(side_effect=[
        {"code": 86101}, {"code": 86090}, {"code": 0},
    ]))
    cred = web.Credential(sessdata="example", bili_jct="example",
                          dedeuserid="123", ac_time_value="example")
    monkeypatch.setattr(web, "authorize", AsyncMock(return_value=cred))
    login = service.BilibiliLoginService()
    assert login.start().qr_image.startswith("data:image/png;base64,")
    assert login.status().status == "pending"
    assert login.status().status == "scanned"
    assert not cookies.read_cookies()
    assert login.status().status == "confirmed"
    assert cookies.read_login_source() == "web"
    assert cookies.read_cookies() == client.credential_cookies(cred)


def test_new_scan_wins_over_late_refresh(tmp_path, monkeypatch):
    from backend.services.bilibili_login import cookies, refresh

    monkeypatch.setenv("BEEBOX_SECRETS_DIR", str(tmp_path))
    cookies.write_cookie_file({"SESSDATA": "old"}, source="web")

    def delayed(_):
        cookies.write_cookie_file({"SESSDATA": "new"}, source="tv")
        return refresh.RefreshPoll(status="refreshed", cookies={"SESSDATA": "stale"})

    service = refresh.BilibiliRefreshService(refresh_client_factory=lambda: Mock(refresh=delayed))
    assert service.run_once().state == "failed"
    assert cookies.read_cookies() == {"SESSDATA": "new"}
    assert cookies.read_login_source() == "tv"


@pytest.mark.parametrize("second, expected", [(True, "refreshed"), (False, "expired"),
                                               (TimeoutError(), "failed")])
def test_rotated_session_is_rechecked(second, expected):
    from backend.services.bilibili_login.refresh_api import BilibiliApiRefreshClient

    cred = web.Credential(sessdata="example", bili_jct="example",
                          dedeuserid="123", ac_time_value="example")
    cred.check_valid = AsyncMock(side_effect=[True, second])
    cred.check_refresh = AsyncMock(return_value=True)
    cred.refresh = AsyncMock()
    result = asyncio.run(BilibiliApiRefreshClient()._check(cred, "web"))
    assert result.status == expected
    assert cred.check_valid.await_count == 2
    if expected == "failed":
        assert result.cookies["SESSDATA"] == "example"

"""Offline checks for the isolated Web login experiment."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from scripts import probe_bilibili_web as probe

CALLBACK = "https://passport.biligame.com/x/passport-login/web/crossDomain?ticket=example"
FIELDS = {name: "example" for name in probe.FIELDS}


def test_callback_uses_library_headers_without_following_redirects(monkeypatch, capsys):
    session = MagicMock()
    client = MagicMock()
    session.return_value.__aenter__.return_value = client
    client.get.return_value.__aenter__.return_value = Mock(
        status=302, cookies={key: Mock(value=value) for key, value in FIELDS.items()}
    )
    monkeypatch.setattr(probe.aiohttp, "ClientSession", session)
    assert asyncio.run(probe.callback(CALLBACK)) == FIELDS
    session.assert_called_once_with(headers=probe.HEADERS)
    client.get.assert_called_once_with(CALLBACK, allow_redirects=False)
    assert capsys.readouterr().out.strip() == "callback_http 302"


@pytest.mark.parametrize("url", [
    CALLBACK.replace("https:", "http:"),
    CALLBACK.replace(".com/", ".com.invalid/"),
    CALLBACK.split("?")[0],
    CALLBACK.replace("crossDomain", "other"),
])
def test_reject_unexpected_callback(url):
    exchange = AsyncMock()
    result = asyncio.run(probe.complete({"code": 0, "url": url}, exchange))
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
    monkeypatch.setattr(probe, "Credential", factory)
    data = {"code": 0, "url": CALLBACK, "refresh_token": cred.ac_time_value}
    exchange = AsyncMock(return_value=FIELDS)
    assert asyncio.run(probe.complete(data, exchange)) == expected
    exchange.assert_awaited_once_with(CALLBACK)
    assert factory.call_args.kwargs["ac_time_value"] == data["refresh_token"]
    assert cred.refresh.await_count == int(due)
    assert cred.check_valid.await_count == len(valid)


def test_missing_fields_never_start_validation(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(probe, "Credential", factory)
    data = {"code": 0, "url": CALLBACK}
    assert asyncio.run(probe.complete(data, AsyncMock(return_value={}))) == "incomplete_login"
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

    monkeypatch.setattr(probe, "Api", lambda **kwargs: FakeApi())
    monkeypatch.setattr(probe.asyncio, "sleep", AsyncMock())
    states = []
    result = asyncio.run(probe.probe(Mock(), lambda _, stage: states.append(stage)))
    assert result == expected
    assert states[:3] == ["generate", "waiting", "scanned"]

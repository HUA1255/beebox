import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


def test_missing_tokens_never_enable_implicit_loopback_access(monkeypatch):
    monkeypatch.setenv("BEEBOX_ACCESS_MODE", "local")
    client = TestClient(create_app(), client=("127.0.0.1", 4321))
    assert client.get("/v1/errors").status_code == 401


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1"])
def test_local_only_exempts_direct_loopback_business(peer, monkeypatch):
    monkeypatch.setenv("BEEBOX_API_TOKEN", "operator")
    app = create_app(access_mode="local")
    local = TestClient(app, client=(peer, 4321))
    assert local.get("/v1/errors").status_code == 200
    assert local.get("/v1/models").status_code == 401
    remote = TestClient(app, client=("192.0.2.9", 4321))
    assert remote.get("/v1/errors", headers={"X-Forwarded-For": peer}).status_code == 401


@pytest.mark.parametrize("peer", ["192.0.2.8", "2001:db8::8"])
def test_trusted_network_checks_actual_peer_for_all_business_credentials(peer, monkeypatch):
    monkeypatch.setenv("BEEBOX_API_TOKEN", "operator")
    monkeypatch.setenv("BEEBOX_BUSINESS_TOKEN", "worker")
    app = create_app(access_mode="trusted-network", trusted_source=peer)
    caller = TestClient(app, client=(peer, 4321))
    path = "/v1/errors"
    assert caller.get(path).status_code == 200
    assert caller.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    for host in ("127.0.0.1", "192.0.2.90", "::1", "testclient", None):
        other = TestClient(app, client=(host, 4321) if host else None)
        assert other.get(path, headers={"X-Forwarded-For": peer}).status_code == 401
        assert other.get(path, headers={"Authorization": "Bearer worker"}).status_code == 401
        assert other.get(path, headers={"Authorization": "Bearer operator"}).status_code == 200


@pytest.mark.parametrize("mode, source", [
    ("auto", None), ("token", "192.0.2.9"), ("local", "192.0.2.9"),
    *(("trusted-network", ip) for ip in (
        None, "", "*", "localhost", "192.0.2.0/24", "0.0.0.0", "::", "ff02::1",
        "0:0:0:0:0:0:0:0", "0::0", "0:0:0:0:0:0:0:1", "127.0.0.2", "127.1",
        "192.0.2.07", "2001:db8::192.0.2.07", "2001:db8::192.0.7", "2001:db8:::7",
        "127.0.0.1", "::1", "::ffff:127.0.0.1", "fe80::1%2", "255.255.255.255",
    )),
])
def test_reject_ambiguous_or_missing_policy_before_serving(mode, source):
    with pytest.raises(RuntimeError):
        create_app(access_mode=mode, trusted_source=source)


@pytest.mark.parametrize("host", ["127.1", "::1%1", "[::1]", "::ffff:127.0.0.1"])
def test_local_rejects_ambiguous_listeners(host):
    from backend.config import BusinessAccess

    with pytest.raises(RuntimeError, match="loopback"):
        BusinessAccess("local").validate_listener(host)


@pytest.mark.parametrize("ipv6_bind", ["::", "0:0:0:0:0:0:0:0", "0::0", "::0.0.0.0", "2001:db8::192.0.2.7"])
def test_server_validates_listener_and_uses_direct_peer(tmp_path, monkeypatch, ipv6_bind):
    from backend import server

    monkeypatch.setenv("BEEBOX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BEEBOX_API_TOKEN", "operator")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    served = []
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **kw: served.append((app, kw)))
    with pytest.raises(SystemExit, match="loopback"):
        server.main(["--access-mode", "local", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit, match="source|IP"):
        server.main(["--access-mode", "trusted-network"])
    trusted = ["--access-mode", "trusted-network", "--trusted-source", "192.0.2.1"]
    for host in ([], ["--host", "localhost"], ["--host", "127.0.0.2"], ["--host", ipv6_bind]):
        with pytest.raises(SystemExit, match="listener"):
            server.main(trusted + host)
    assert not served
    server.main(trusted + ["--host", "0.0.0.0"])
    server.main([])
    server.main(["--host", ipv6_bind, "--access-mode", "trusted-network", "--trusted-source", "2001:db8::1"])
    cases = [("192.0.2.1", 200), ("192.0.2.1", 401), ("2001:db8::1", 200)]
    for (app, options), (peer, status) in zip(served, cases, strict=True):
        assert options["proxy_headers"] is False
        caller = TestClient(app, client=(peer, 4321))
        assert caller.get("/v1/errors").status_code == status


@pytest.mark.parametrize("request_options", [
    {"headers": {"Origin": "https://example.org"}},
    {"headers": {"Sec-Fetch-Site": "cross-site"}},
    {"params": {"resource_ticket": ""}},
    {"params": {"token": "incorrect"}},
    {"params": {"API_TOKEN": "incorrect"}},
    {"params": {"resource_ticket": "bad"}},
    {"headers": {"Authorization": ""}},
])
def test_invalid_credentials_and_browser_requests_never_fall_back_to_source(request_options):
    client = TestClient(create_app(access_mode="local"), client=("::1", 4321))
    assert client.get("/v1/errors", **request_options).status_code == 401

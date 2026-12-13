"""YouTube setup diagnostics must not leak local configuration."""
import pytest

from backend.services.video_platform import youtube
from backend.services.video_platform.yt_dlp import _classify_download_error


def test_verification_is_not_reported_as_an_age_gate():
    error = _classify_download_error(RuntimeError("Sign in to confirm you're not a bot. Use --cookies-from-browser"))
    assert error.code == "VIDEO_LOGIN_REQUIRED"
    assert "youtube_provider" in error.message
    assert "--cookies" not in error.message


@pytest.mark.parametrize("mode", ["off", "bgutil-http", "bad-mode"])
def test_non_script_status_has_no_paths_or_remote_probes(monkeypatch, mode):
    monkeypatch.setenv(youtube.PO_TOKEN_PROVIDER_ENV, mode)
    monkeypatch.setenv(youtube.BGUTIL_HTTP_BASE_URL_ENV, "sensitive-setting")
    status = youtube.provider_status()
    assert status["mode"] == ("invalid" if mode == "bad-mode" else mode)
    assert status["versions_match"] is None
    assert "sensitive-setting" not in str(status)


def test_script_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setenv(youtube.PO_TOKEN_PROVIDER_ENV, "bgutil-script")
    monkeypatch.setenv(youtube.BGUTIL_SERVER_HOME_ENV, str(tmp_path))
    monkeypatch.setattr(youtube, "deno_path", lambda: None)
    monkeypatch.setattr(youtube.metadata, "version", lambda name: "2.0.2")
    assert youtube.provider_status()["script_present"] is False
    script = tmp_path.joinpath(*youtube.SCRIPT_ENTRYPOINT)
    script.parent.mkdir()
    script.touch()
    for version, expected in [("2.0.2", True), ("1.0.0", False), ("private", None)]:
        (tmp_path / "package.json").write_text('{"version":"' + version + '"}')
        status = youtube.provider_status()
        assert status["script_present"] and not status["deno_available"]
        assert status["versions_match"] is expected
        assert str(tmp_path) not in str(status)
        assert "private" not in str(status)

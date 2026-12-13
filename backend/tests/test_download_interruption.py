"""Transport interruption regression tests for #49."""
import pytest

from backend.services.video_platform.yt_dlp import YtDlpVideoPlatform, _classify_download_error


@pytest.mark.parametrize("message", [
    "ERROR: [download] Got error: 601632 bytes read, 6986595 more expected. Giving up after 2 retries",
    "IncompleteRead(404 bytes read, 91 more expected)",
])
def test_partial_response_is_not_a_login_or_connection_failure(message):
    failure = _classify_download_error(RuntimeError(message), login_expired=True)
    assert failure.code == "DOWNLOAD_NETWORK_ERROR"
    assert failure.message.startswith("Download interrupted")
    assert message not in failure.message


def test_proxy_and_unreachable_origin_have_different_diagnostics():
    proxy = _classify_download_error(RuntimeError("HTTP Error 407: Proxy Authentication Required"))
    origin = _classify_download_error(RuntimeError("connection refused"))
    assert proxy.code == origin.code == "DOWNLOAD_NETWORK_ERROR"
    assert proxy.message.startswith("Proxy connection failed.")
    assert "proxy" not in origin.message.lower()


def test_retries_are_bounded_and_allow_range_resume():
    options = YtDlpVideoPlatform().yt_dlp_options()
    assert options["continuedl"]
    assert options["retries"] == 5
    delay = options["retry_sleep_functions"]["http"]
    assert [delay(i) for i in range(1, 6)] == [1, 2, 4, 8, 8]

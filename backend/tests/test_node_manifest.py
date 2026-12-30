"""Offline contract for the sample and live GET /v1/capabilities response."""

import json
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Transcription(BaseModel, strict=True):
    id: Literal["speech.transcribe"]
    major: int = Field(ge=1, le=1)
    binding: Literal["beebox.transcription.v1"]
    accepts: list[str]
    produces: list[str]
    execution: Literal["job"]
    limits: dict[str, int]
    data_use: list[str]
    ready: bool


class Manifest(BaseModel):
    model_config = ConfigDict(strict=True, str_strip_whitespace=True)

    document: Literal["node.manifest"]
    protocol: int = Field(ge=1, le=1)
    instance_id: str = Field(min_length=1)
    product_version: str = Field(min_length=1)
    revision: int = Field(ge=1)
    product: Literal["beebox"]
    capabilities: list[Transcription]


@pytest.fixture
def manifest() -> dict:
    path = Path(__file__).parent / "fixtures" / "node-manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_transcription_inputs_and_exports(manifest: dict) -> None:
    parsed = Manifest.model_validate(manifest)
    (capability,) = parsed.capabilities
    assert set(capability.accepts) == {"audio.file", "media.direct"}
    assert set(capability.produces) == {"transcript.md", "subtitles.srt"}
    assert capability.limits == {"max_parallel": 1}
    assert capability.data_use == ["node_local"]
    assert capability.ready is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("document", "app.catalog"),
        ("protocol", 2),
        ("protocol", True),
        ("instance_id", None),
        ("instance_id", "  "),
        ("product_version", ""),
        ("revision", 0),
    ],
)
def test_invalid_manifest_is_rejected(manifest: dict, field: str, value: object) -> None:
    if value is None:
        del manifest[field]
    else:
        manifest[field] = value
    with pytest.raises(ValidationError) as error:
        Manifest.model_validate(manifest)
    assert error.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize(("field", "value"), [("major", 2), ("ready", "false")])
def test_invalid_transcription_is_rejected(manifest: dict, field: str, value: object) -> None:
    manifest["capabilities"][0][field] = value
    with pytest.raises(ValidationError) as error:
        Manifest.model_validate(manifest)
    assert error.value.errors()[0]["loc"] == ("capabilities", 0, field)


def test_unavailable_model_keeps_transcription_declared(manifest: dict) -> None:
    manifest["capabilities"][0]["ready"] = False
    parsed = Manifest.model_validate(manifest)
    assert parsed.capabilities[0].ready is False
    assert parsed.revision == 7


@pytest.fixture
def client(tmp_path, monkeypatch, fake_speech):
    from backend.app import create_app

    monkeypatch.setenv("BEEBOX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BEEBOX_MODEL_STORAGE_ROOT", str(tmp_path / "models"))
    monkeypatch.setenv("BEEBOX_SECRETS_DIR", str(tmp_path / "secrets"))
    monkeypatch.setenv("BEEBOX_API_TOKEN", "synthetic")
    monkeypatch.setenv("BEEBOX_BUSINESS_TOKEN", "synthetic-worker")
    monkeypatch.setenv("BEEBOX_VIDEO_PLATFORM", "fake")
    monkeypatch.setenv("BEEBOX_VIDEO_FAKE_ROOT", str(tmp_path))
    monkeypatch.setenv("BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER", "off")
    (tmp_path / "videos.json").write_text('{"videos":[]}', encoding="utf-8")
    fake_speech()
    return TestClient(create_app(), headers={"Authorization": "Bearer synthetic"})


def test_live_manifest_requires_business_access(client):
    body = client.get("/v1/capabilities")
    assert body.status_code == 200
    parsed = Manifest.model_validate(body.json())
    assert parsed.product_version == client.get("/v1/health").json()["version"]
    worker = client.get("/v1/capabilities", headers={"Authorization": "Bearer synthetic-worker"})
    assert worker.status_code == 200
    assert Manifest.model_validate(worker.json()) == parsed
    client.headers.clear()
    assert client.get("/v1/capabilities").status_code == 401


def test_restart_and_upload_limit_changes(client, tmp_path, monkeypatch):
    from backend.app import create_app

    first = client.get("/v1/capabilities").json()
    restarted = TestClient(create_app(), headers=client.headers)
    assert restarted.get("/v1/capabilities").json() == first
    monkeypatch.setenv("BEEBOX_MAX_UPLOAD_BYTES", "123")
    changed = restarted.get("/v1/capabilities").json()
    assert changed["revision"] == first["revision"] + 1
    assert changed["capabilities"][0]["limits"]["max_upload_bytes"] == 123
    assert changed["instance_id"] == first["instance_id"]
    monkeypatch.setenv("BEEBOX_DATA_DIR", str(tmp_path / "other"))
    assert client.get("/v1/capabilities").json()["instance_id"] != first["instance_id"]


def test_model_loss_preserves_exports_and_revision(client, monkeypatch):
    before = client.get("/v1/capabilities").json()
    assert before["capabilities"][0]["ready"] is True
    # No model is installed in this test's empty model root.
    monkeypatch.delenv("BEEBOX_SPEECH_ENGINE")
    after = client.get("/v1/capabilities").json()
    cap = after["capabilities"][0]
    assert cap["ready"] is False
    assert cap["link_readiness"]["youtube"] == {"asr": False, "asr_without_diarization": False, "subtitles": True}
    assert set(cap["accepts"]) == {"audio.file", "media.direct", "media.link"}
    assert set(cap["produces"]) == {"transcript.md", "transcript.txt", "subtitles.srt"}
    assert after["revision"] == before["revision"]


def test_platform_readiness_is_independent(client, monkeypatch, tmp_path):
    from support import seed_bilibili_login

    first = client.get("/v1/capabilities").json()
    cap = first["capabilities"][0]
    assert cap["ready"] is True
    assert set(cap["platform_subtitles"]) == {"bilibili", "youtube"}
    links = cap["link_readiness"]
    assert links["bilibili"] == {"asr": True, "asr_without_diarization": True, "subtitles": False}
    assert links["youtube"] == {"asr": True, "asr_without_diarization": True, "subtitles": True}
    assert links["x"] == links["zhihu"] == {"asr": True, "asr_without_diarization": True, "subtitles": False}

    seed_bilibili_login(tmp_path / "secrets")
    after = client.get("/v1/capabilities").json()
    assert after["capabilities"][0]["link_readiness"]["bilibili"]["subtitles"]
    assert after["revision"] == first["revision"]

    monkeypatch.setenv("BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER", "invalid")
    unavailable = client.get("/v1/capabilities").json()
    current = unavailable["capabilities"][0]
    assert not any(current["link_readiness"]["youtube"].values())
    assert current["link_readiness"]["bilibili"]["subtitles"] is True
    assert current["ready"] is True
    assert unavailable["revision"] == first["revision"]


def test_queued_audio_keeps_the_same_manifest(client, wav_bytes):
    before = client.get("/v1/capabilities").json()
    assert client.post("/v1/queue/pause").status_code == 200
    file_id = client.post(
        "/v1/files", files={"file": ("clip.wav", wav_bytes, "audio/wav")}
    ).json()["id"]
    job = client.post(
        "/v1/jobs", json={"source": {"type": "file", "file_id": file_id}}
    ).json()
    assert job["status"] == "queued"
    assert client.get("/v1/capabilities").json() == before
    assert client.post(f"/v1/jobs/{job['id']}/cancel").status_code == 200


def test_broken_provider_metadata_only_disables_youtube(client, monkeypatch):
    from importlib import metadata

    monkeypatch.setenv("BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER", "bgutil-http")
    lookup = metadata.version

    def broken_version(name):
        if name == "bgutil-ytdlp-pot-provider":
            raise OSError("unreadable package metadata")
        return lookup(name)

    expected = client.get("/v1/capabilities").json()
    youtube = expected["capabilities"][0]["link_readiness"]["youtube"]
    assert youtube["asr"] and youtube["subtitles"]
    youtube.update(asr=False, asr_without_diarization=False, subtitles=False)
    monkeypatch.setattr(metadata, "version", broken_version)
    assert client.get("/v1/capabilities").json() == expected
    assert client.get("/v1/health").json()["youtube_provider"]["plugin_version"] is None


@pytest.fixture
def local_qwen(client, tmp_path, monkeypatch):
    from support import seed_diarization_model

    monkeypatch.delenv("BEEBOX_SPEECH_ENGINE")
    monkeypatch.delenv("BEEBOX_ALIGNER_MODEL_DIR", raising=False)
    for model in ("qwen3-asr-1.7b", "qwen3-forced-aligner-0.6b"):
        path = tmp_path / "models" / "models" / model
        path.mkdir(parents=True)
        for name in ("model.json", "config.json", "tokenizer.json", "processor_config.json", "model.safetensors"):
            (path / name).write_bytes(b"{}")
    speakers = tmp_path / "speakers"
    monkeypatch.setenv("BEEBOX_DIARIZATION_MODEL_DIR", str(speakers))
    seed_diarization_model(speakers)
    return client


def test_missing_qwen_aligner_disables_recognition_only(local_qwen, tmp_path):
    first = local_qwen.get("/v1/capabilities").json()
    assert first["capabilities"][0]["ready"]
    (tmp_path / "models/models/qwen3-forced-aligner-0.6b/config.json").unlink()
    after = local_qwen.get("/v1/capabilities").json()
    cap = after["capabilities"][0]
    assert not cap["ready"]
    assert not cap["ready_without_diarization"]
    assert not any(link["asr"] for link in cap["link_readiness"].values())
    assert cap["link_readiness"]["youtube"]["subtitles"]
    assert cap["produces"] == first["capabilities"][0]["produces"]
    assert first["revision"] == after["revision"]


@pytest.mark.parametrize(("missing", "empty"), [
    ("config.yaml", False),
    ("config.yaml", True),
    ("segmentation/pytorch_model.bin", False),
    ("embedding/pytorch_model.bin", False),
    ("plda/plda.npz", False),
])
def test_missing_speaker_model_only_disables_default_requests(local_qwen, tmp_path, missing, empty):
    first = local_qwen.get("/v1/capabilities").json()
    assert first["capabilities"][0]["ready"]
    path = tmp_path / "speakers" / missing
    if empty:
        path.write_bytes(b"")
    else:
        path.unlink()
    after = local_qwen.get("/v1/capabilities").json()
    cap = after["capabilities"][0]
    assert not cap["ready"]
    assert cap["ready_without_diarization"]
    assert cap["link_readiness"]["youtube"] == {
        "asr": False, "asr_without_diarization": True, "subtitles": True,
    }
    assert cap["produces"] == first["capabilities"][0]["produces"]
    assert first["revision"] == after["revision"]


@pytest.mark.parametrize("missing", ["ffmpeg", "ffprobe"])
def test_missing_media_tool_blocks_asr(client, monkeypatch, tmp_path, missing):
    import sys

    first = client.get("/v1/capabilities").json()
    assert first["capabilities"][0]["ready"]
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("BEEBOX_TOOLS_DIR", str(tmp_path))
    for tool in ("ffmpeg", "ffprobe"):
        monkeypatch.setenv(f"BEEBOX_{tool.upper()}_PATH", "" if missing == tool else sys.executable)
    after = client.get("/v1/capabilities").json()
    cap = after["capabilities"][0]
    assert not cap["ready"]
    assert not cap["ready_without_diarization"]
    assert cap["link_readiness"]["youtube"] == {
        "asr": False, "asr_without_diarization": False, "subtitles": True,
    }
    assert "transcript.md" in cap["produces"]
    assert first["revision"] == after["revision"]


def test_manifest_skips_storage_wide_usage_scans(local_qwen, monkeypatch, tmp_path):
    original = Path.rglob

    def scan(path, *args, **kwargs):
        if path == tmp_path / "models/models":
            pytest.fail("capability polling must not walk every installed model")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "rglob", scan)
    assert local_qwen.get("/v1/capabilities").json()["capabilities"][0]["ready"]


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_unreadable_login_only_disables_bilibili_subtitles(client, monkeypatch, tmp_path, error):
    from support import break_bilibili_login_path, seed_bilibili_login

    seed_bilibili_login(tmp_path / "secrets")
    expected = client.get("/v1/capabilities").json()
    login = expected["capabilities"][0]["link_readiness"]["bilibili"]
    assert login["subtitles"]
    login["subtitles"] = False
    break_bilibili_login_path(monkeypatch, tmp_path / "secrets", error)
    assert client.get("/v1/capabilities").json() == expected
    client.headers.clear()
    response = client.get("/v1/health")
    assert response.status_code == 200
    health = response.json()
    assert health["ready"]
    assert health["bilibili_login"] == "absent"
    assert health["version"] == expected["product_version"]
    assert "cannot resolve login path" not in response.text


def test_downloader_failure_only_disables_links(client, monkeypatch):
    expected = client.get("/v1/capabilities").json()
    for link in expected["capabilities"][0]["link_readiness"].values():
        link.update(asr=False, asr_without_diarization=False, subtitles=False)
    monkeypatch.setenv("BEEBOX_VIDEO_PLATFORM", "invalid")
    assert client.get("/v1/capabilities").json() == expected


@pytest.mark.parametrize("mode, peer, expected", [
    ("token", "127.0.0.1", "token"),
    ("local", "::1", "local"),
    ("trusted-network", "192.0.2.8", "trusted_network"),
])
def test_manifest_reports_effective_access_mode(client, mode, peer, expected):
    from backend.app import create_app

    source = peer if mode == "trusted-network" else None
    app = create_app(access_mode=mode, trusted_source=source)
    caller = TestClient(app, client=(peer, 4321))
    path = "/v1/capabilities"
    baseline = client.get(path).json()
    headers = {"Authorization": "Bearer synthetic-worker"}
    for credentials in ([headers] if mode == "token" else [headers, {}]):
        response = caller.get(path, headers=credentials)
        assert response.status_code == 200
        assert response.headers.get_list("X-Node-Access-Mode") == [expected]
        assert response.json() == baseline

    if mode == "token":
        denied = caller.get(path)
    else:
        other = TestClient(app, client=("192.0.2.90", 4321))
        denied = other.get(path, headers=headers)
    assert denied.status_code == 401
    assert "X-Node-Access-Mode" not in denied.headers

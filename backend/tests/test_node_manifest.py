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
    assert cap["link_readiness"]["youtube"] == {"asr": False, "subtitles": True}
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
    assert links["bilibili"] == {"asr": True, "subtitles": False}
    assert links["youtube"] == {"asr": True, "subtitles": True}
    assert links["x"] == links["zhihu"] == {"asr": True, "subtitles": False}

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

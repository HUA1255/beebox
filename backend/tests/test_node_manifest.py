"""Offline contract for the proposed GET /v1/capabilities response."""

import json
from pathlib import Path
from typing import Literal

import pytest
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

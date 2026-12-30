"""``/v1/health``: liveness, readiness, version and build commit.

The commit comes from ``BEEBOX_GIT_COMMIT`` when the deployment sets it (the
Windows service does) and otherwise from ``git rev-parse HEAD``. A checkout
without ``.git`` must still answer, so every failure path degrades to ``None``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend import __version__, config
from backend.backends import get_model_config
from backend.database import get_db, session as db_session
from backend.database.models import ASRSettings, NodeIdentity
from backend.services import aligner, bilibili_login, diarization
from backend.services import gpu_queue, model_storage, models
from backend.services import platform as platform_service
from backend.services import uploads, video_platform
from backend.services.errors import BeeBoxError
from backend.services.ffmpeg_tools import resolve_tool
from backend.services.process_utils import no_window_kwargs
from backend.services.speech_engine import ENGINE_LOCAL, get_speech_engine
from backend.services.video_platform.youtube import provider_status
from backend.v1.auth import is_authenticated
from backend.v1.schemas import (
    GpuState,
    HealthResponse,
    LinkReadiness,
    NodeManifest,
    QueueState,
    TranscriptionCapability,
)

router = APIRouter(prefix="/v1", tags=["v1"])

COMMIT_ENV_VARS = ("BEEBOX_GIT_COMMIT", "GIT_COMMIT")
_GIT_TIMEOUT_SECONDS = 2


def resolve_commit() -> str | None:
    """Return the deployment commit, or ``None`` when it cannot be determined."""
    for name in COMMIT_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    repository_root = Path(__file__).resolve().parents[2]
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository_root,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
            **no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def _database_ready() -> bool:
    try:
        db_session.init_db()
        db = db_session.SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
        return True
    except Exception:
        return False


def _storage_ready() -> bool:
    for directory in (config.get_data_dir(), config.get_uploads_dir()):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            probe = directory / ".v1-health"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            return False
    return True


def _gpu_state() -> GpuState:
    """Project the runtime probe onto the non-sensitive GPU contract.

    The probe runs in a child process (or from a frozen executable) and is
    cached; a machine without CUDA, torch or nvidia-smi must still answer with
    ``available=false`` and ``None`` values rather than failing health.
    """
    try:
        snapshot = platform_service.runtime_probe_snapshot()
    except Exception:
        return GpuState(available=False)
    available = bool(snapshot.get("torch_cuda_available"))
    name = snapshot.get("cuda_device_name") if available else None
    total = snapshot.get("cuda_memory_total_mb") if available else None
    used = snapshot.get("cuda_memory_used_mb") if available else None
    return GpuState(
        available=available,
        name=name if isinstance(name, str) and name else None,
        memory_total_mb=int(total) if isinstance(total, (int, float)) and total >= 0 else None,
        memory_used_mb=int(used) if isinstance(used, (int, float)) and used >= 0 else None,
    )


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    """Report liveness and readiness; job details need the Bearer token.

    ``/v1/health`` is the only endpoint that answers without a token, so an
    unauthenticated caller gets the operational summary only: the running
    job's id and kind are withheld. Queue ``paused``/``length`` are aggregate
    state, not job details, and stay visible.
    """
    queue = gpu_queue.snapshot()
    authenticated = is_authenticated(request)
    return HealthResponse(
        online=True,
        ready=_database_ready() and _storage_ready(),
        version=__version__,
        commit=resolve_commit(),
        queue=QueueState(
            paused=queue.paused,
            length=queue.length,
            current_job_id=queue.current_job_id if authenticated else None,
            current_job_kind=queue.current_job_kind if authenticated else None,
        ),
        gpu=_gpu_state(),
        youtube_provider=provider_status(),
        yt_dlp_version=video_platform.yt_dlp_version(),
        bilibili_login=bilibili_login.login_status().state,
    )


def _transcription_readiness(db: Session) -> tuple[bool, bool]:
    """Check default requests and explicit diarization=false, without inference."""
    settings = db.get(ASRSettings, 1)
    name = settings.default_model_name if settings else None
    try:
        # Check general media support, even if a particular WAV needs no conversion.
        for tool in ("ffmpeg", "ffprobe"):
            path = getattr(settings, f"{tool}_path", None)
            if not resolve_tool(tool, path, check_version=False).available:
                return False, False
        engine = get_speech_engine()
        model_name = name or config.DEFAULT_LOCAL_MODEL_NAME
        if engine.name != ENGINE_LOCAL:
            engine.ensure_ready(model_name)
            return True, True
        model = get_model_config(model_name)
        if model is None or not model_storage.inspect_storage(include_usage=False)["available"]:
            return False, False
        runtime = platform_service.runtime_probe_snapshot()
        if not models.check_model_compatibility(model_name, runtime_snapshot=runtime)["compatible"]:
            return False, False
        if model.adapter == "qwen3_asr" and not aligner.is_aligner_ready():
            return False, False
        if not model.supports_diarization:
            speakers_ready = diarization.is_diarization_ready(
                runtime_available=bool(runtime.get("pyannote_available")),
            )
            return speakers_ready, True
    except (BeeBoxError, OSError, RuntimeError, ValueError):
        return False, False
    return True, True


@router.get(
    "/capabilities",
    response_model=NodeManifest,
    responses={
        200: {
            "headers": {
                "X-Node-Access-Mode": {
                    "description": "Effective business access mode, independent of the request credentials.",
                    "required": True,
                    "schema": {"type": "string", "enum": ["token", "local", "trusted_network"]},
                },
            },
        },
    },
)
def capabilities(request: Request, response: Response, db: Session = Depends(get_db)) -> NodeManifest:
    """Describe this installation for authenticated callers."""
    ready, plain_asr = _transcription_readiness(db)
    transcription = TranscriptionCapability(
        id="speech.transcribe",
        major=1,
        binding="beebox.transcription.v1",
        accepts=["audio.file", "media.direct", "media.link"],
        produces=["transcript.md", "subtitles.srt", "transcript.txt"],
        execution="job",
        limits={"max_parallel": 1, "max_upload_bytes": uploads.max_upload_bytes()},
        data_use=["node_local"],
        ready=ready,
        ready_without_diarization=plain_asr,
        platforms=[rule.platform for rule in video_platform.PLATFORM_RULES],
        platform_subtitles=[
            rule.platform for rule in video_platform.PLATFORM_RULES
            if rule.capabilities.has_platform_subtitles
        ],
        link_readiness=_link_readiness(ready, plain_asr),
    )
    static = transcription.model_dump_json(
        exclude={"ready", "ready_without_diarization", "link_readiness"},
    )
    declaration = f"1:{__version__}:{static}"
    identity = db.get(NodeIdentity, 1)
    if identity is None or identity.declaration != declaration:
        # Concurrent first probes must share one identity and revision.
        statement = insert(NodeIdentity).values(id=1, declaration=declaration)
        db.execute(statement.on_conflict_do_update(
            index_elements=["id"],
            set_={"declaration": declaration, "revision": NodeIdentity.revision + 1},
            where=NodeIdentity.declaration != declaration,
        ))
        db.commit()
        identity = db.get(NodeIdentity, 1)

    response.headers["X-Node-Access-Mode"] = request.app.state.business_access.mode.replace("-", "_")
    return NodeManifest(
        document="node.manifest",
        protocol=1,
        instance_id=identity.instance_id,
        product="beebox",
        product_version=__version__,
        revision=identity.revision,
        capabilities=[transcription],
    )


def _link_readiness(model_ready: bool, plain_asr: bool) -> dict[str, LinkReadiness]:
    downloader = bool(video_platform.yt_dlp_version())
    youtube = provider_status()
    result = {}
    for rule in video_platform.PLATFORM_RULES:
        available = downloader
        if rule.platform == video_platform.PLATFORM_YOUTUBE:
            available = available and _youtube_ready(youtube)
        subtitles = available and rule.capabilities.has_platform_subtitles
        if subtitles and rule.capabilities.requires_login:
            subtitles = not bilibili_login.login_unavailable()
        result[rule.platform] = LinkReadiness(
            asr=available and model_ready,
            asr_without_diarization=available and plain_asr,
            subtitles=subtitles,
        )
    return result


def _youtube_ready(status: dict) -> bool:
    """Local configuration only. Do not contact the provider."""
    if status["mode"] == "bgutil-script":
        return bool(status["script_present"] and status["deno_available"] and status["versions_match"])
    if status["mode"] == "bgutil-http":
        return bool(status["plugin_version"])
    return status["mode"] == "off"

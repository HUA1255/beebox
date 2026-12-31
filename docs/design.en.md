# BeeBox design notes

[← Back to README](../README.en.md) · [中文](design.md)

Why BeeBox is built this way, how a job moves through it, and what comes next.

## Choices and reasons

### Product shape: an API-only service

BeeBox started from the open-source project [asrbox](https://github.com/Goldloli/asrbox) and has been almost entirely rewritten: the web workbench and LLM features were removed, and the service was redesigned around a single `/v1` job API.

**Why API-only**
- Transcription is a building block. It is most useful when other apps and agents can call it, not locked inside yet another workbench.
- Proofreading, translation, and summaries fit better in downstream LLM pipelines. A service that does one thing can do it reliably.
- The bundled console is "just another client" that uses only the public API, so the API has to be sufficient on its own, with no back doors.

### ASR baseline: Qwen3-ASR-1.7B + ForcedAligner + pyannote

| Stage | Choice | Why | Alternatives / why not |
| --- | --- | --- | --- |
| Speech recognition | **Qwen3-ASR-1.7B** (Apache-2.0, fp16) | Clearly more accurate on Chinese meetings and lectures | Whisper large-v3: mature ecosystem but weaker on Chinese; FireRedASR2: strong on Chinese but had immature tooling at the time |
| Timestamps | **Qwen3-ForcedAligner-0.6B** | Qwen3-ASR does not produce precise timestamps itself; the aligner provides character-level ones | — |
| Speaker diarization | **pyannote community-1** (ModelScope mirror available) | Proven on Chinese meetings, no Hugging Face token needed | sherpa-onnx: lighter dependencies but untested; MOSS-Transcribe-Diarize: joint diarization, but it would replace the ASR baseline |

Recognition, alignment, and diarization run as **separate stages** rather than one end-to-end model. Each stage can be replaced, fail, and be measured independently; the cost is that the seams between stages have to be handled explicitly (see [Known limitations](../README.en.md)).

The choice is backed by measurements: the [Gate 1 report](spikes/0001-gate1.md) ran the full chain on an 82.7-minute real recording, with peak VRAM around 8.6 GB for ASR plus alignment and about 1.6 GB for pyannote. See [ADR-0001](adr/0001-qwen3-asr-base.md) and [ADR-0005](adr/0005-pyannote-diarization.md).

### Model catalog: beyond the baseline, pick what fits

- **Whisper family**: five sizes each under transformers and faster-whisper (CTranslate2), including Distil-Whisper (English only)
- **Chinese-first**: SenseVoice Small, Paraformer-large, Fun-ASR-Nano, FireRedASR2-AED 1.1B
- **Multilingual speech-LMs**: Qwen3-ASR 0.6B / 1.7B, Granite Speech 4.1, Cohere Transcribe, ARK-ASR, Voxtral Mini
- **Joint diarization**: MOSS-Transcribe-Diarize 0.9B
- **NeMo (optional runtime)**: Parakeet TDT 0.6B v3, Canary 1B Flash

**Why more than one model**: no model is best across every language, duration, and speed. In our measurements Paraformer is the fastest in the catalog (RTF ≈ 0.1), while Distil-Whisper only suits English and produces made-up English when fed Chinese. Every model **states its real capabilities**: language coverage, timestamp and speaker support, and supported devices, so callers can choose.

**Why weights are not in the repository**: weights run to several GB each and carry different licenses (Apache-2.0, MIT, CC-BY-4.0, vendor model licenses). They are downloaded on demand from ModelScope / Hugging Face, with attribution maintained in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). See the [model guide](models.md) and the [model roadmap](asr-models-roadmap.md).

### Deployment: a native Windows service

| Choice | Why |
| --- | --- |
| Native Windows 11, dependencies locked by **uv** | Most consumer GPU machines run Windows. GPU access from Docker on Windows goes through WSL, the image exceeds 20 GB, and it adds a layer to every investigation |
| Hosted as a system service by **WinSW** | Starts at boot, needs no login, restarts 5 seconds after a crash |
| Deploy by **git tag** | Production always runs a clearly identified version, and rolling back means switching to another tag |
| The console build `console/dist` is committed | The production machine needs no Node, and the service uses a single port; CI checks the build matches the source |

Development can happen on the same machine: **development and production instances are strictly isolated**, with separate directories, ports (17495 vs 17494), data, and tokens, while the model directory is shared read-only. See [ADR-0010](adr/0010-windows-native-deployment.md).

### Technology stack

| Layer | Choice | Why |
| --- | --- | --- |
| Web framework | FastAPI + Uvicorn | Generates OpenAPI natively, so the contract can be a snapshot test; Pydantic validates everything |
| Storage | SQLite (SQLAlchemy) + a local data directory | A single machine needs no separate database process; backup means copying a directory |
| Inference | PyTorch / transformers / CTranslate2 / FunASR | The official inference paths for every model in the catalog |
| Media | ffmpeg / ffprobe | The de facto standard with the widest format coverage |
| Media links | yt-dlp + bgutil (YouTube PO tokens) + bilibili-api (QR login) | Gets platform subtitles and high-quality audio tracks; X and Zhihu also go through yt-dlp; versions are pinned |
| Direct media URLs | requests (dedicated session) + ffprobe | Full control over each redirect hop and address check; ffprobe confirms the download really has an audio track |
| Dependency management | uv + `uv.lock` | Reproducible and fast; production and development share the same lock file |
| Console | React + Vite + TypeScript, Playwright end-to-end tests | A lightweight single-page app that uses only the public API |

### Security and data

- On a non-loopback address the service **refuses to start without a Bearer token**, so it never ends up open on your LAN by accident; tokens in URL query parameters are not accepted, which keeps them out of logs.
- When a browser or media player cannot send headers, it uses a ticket that is valid for 60 seconds, single-use, and bound to one path.
- **Source media and temporary audio are deleted as soon as a job succeeds**; results are kept for 30 days by default, then cleaned up automatically.
- Platform credentials for downloads (Bilibili and YouTube cookies) are **write-only**: never echoed by the API, never logged, never stored in the database.
- Direct media URLs are resolved before download and **every redirect hop is re-checked** (at most 5): only public addresses are accepted, and loopback, private, link-local, and multicast targets are refused. Content-Type, the size limit (`BEEBOX_MAX_UPLOAD_BYTES`), and the audio track are checked too.

See [ADR-0011](adr/0011-lan-token-and-retention.md) and [Privacy and local data](privacy.md).

## Architecture

### Layered overview

[![BeeBox architecture: recordings, videos and links enter a job queue, go through recognition, alignment, speaker diarization and segmentation, and come out as transcripts and subtitles](assets/architecture.en.png)](assets/architecture.en.svg)

### How a transcription job flows

```text
POST /v1/files (streaming upload)
  └─ POST /v1/jobs  → status queued, enters the GPU queue
       └─ preprocessing   ffprobe preflight + ffmpeg conversion to a uniform WAV
       └─ waiting_model   download / load the model when needed
       └─ transcribing    long audio is split into 120 s windows with 2 s overlap, inferred chunk by chunk, progress saved
                          → forced alignment produces character-level timestamps
                          → merge and deduplicate across chunks
       └─ diarize         (optional) pyannote speaker diarization, then assign speakers to the text
       └─ post-processing sentence-level segments (sentence-final punctuation > pause > length cap) → paragraphs per speaker
       └─ exporting       TXT / Markdown by paragraph, SRT by segment
  └─ succeeded: delete source media and temporary audio; keep results for 30 days
```

BeeBox resolves media links outside the GPU queue. By default, it turns usable manual or automatic subtitles from Bilibili or YouTube into the same segments and paragraphs **without using the GPU at all**. When no usable subtitles exist or the caller sets `prefer=asr`, BeeBox downloads the audio track if available. If the platform only offers a combined file, ffmpeg extracts the audio after download. Single X posts and Zhihu videos have no platform subtitles and always go through recognition. X `t.co` short links are expanded through `BEEBOX_DOWNLOAD_PROXY` when the job starts. Which hosts count, which URL shapes are a single work, and what each platform can do all live in one platform rule table (`backend/services/video_platform/platforms.py`). Adding a platform means adding one rule. Links that are not a single work (profiles, searches, answers, articles) are refused at submission.

A direct media URL (`source.type = "direct"`) skips the platform layer: check the address, download, confirm the audio track with ffprobe, then run recognition. The `title`, `author`, `platform`, and `page_url` the caller sends are copied into the result's `source` as is. An expired link or a 4xx / 5xx response is a retryable error, so the caller can resubmit with a fresh URL.

### Key design decisions

**① Every capability shares one job resource and one GPU queue** ([ADR-0009](adr/0009-unified-job-api.md))

- On a single 16 GB card, two processes loading models independently would run each other out of VRAM, so **one process owns queueing and model loading and unloading**.
- The queue is strictly first-in-first-out with concurrency 1, and it can be paused: the current job finishes, new jobs keep queueing, and work resumes when the queue does. The queue is paused before deployments and real-model tests.
- The public surface is just `/v1/jobs` (with `kind` selecting the capability) and `/v1/files`. Adding text-to-speech later means adding one more `kind`; jobs, progress, files, auth, and model management are all reused, and callers keep a single polling loop.
- There are only five public states: `queued / running / succeeded / failed / cancelled`. Details live in `stage`, `progress`, `error_code`, and `retryable`, and every error has the same shape `{detail, error_code, stage}`. The caller's state machine stays simple while internal stages are free to evolve.

**② SpeechEngine: the only boundary between the pipeline and the models**

The pipeline never imports a model runtime directly; it builds a `SpeechRequest` and consumes a `TranscriptionResult`. Behind the boundary are two implementations: `local` wires up the real recognition, alignment, and diarization models; `fake` is a scripted double that returns preset segments, speakers, or failures.

As a result, the genuinely complex logic (chunking, merging, post-processing, paragraphs, export) is tested with real code in CI with **no GPU, no models, and no network**.

**③ Inference runs in a separate subprocess with a liveness heartbeat**

- A model crash, a VRAM leak, or a CUDA deadlock cannot take down the API process, and when a job ends the subprocess exits, so VRAM is always fully released.
- A live process is not necessarily a working one: a deadlocked inference process is still alive. The worker reports its accumulated CPU time as a heartbeat; only when the heartbeat stops growing, or a hard limit passes with no output, is it judged stalled and terminated. Slow chunks are not killed by mistake, and stuck chunks do not hold the queue forever.

**④ Chunks saved as they finish, with resume from the last chunk**

Long recordings are split into 120-second chunks with 2 seconds of overlap, and each chunk's result and state are written to the database. After a restart or crash, a job resumes from the last completed chunk, and queued jobs are restored in their original order. For an 80-minute recording, a failure costs at most two minutes of rework instead of starting over.

**⑤ Two levels of text: segments and paragraphs** ([ADR-0007](adr/0007-paragraph-contract.md))

- A **segment** is roughly one sentence, belongs to one speaker, and is the unit of subtitles and timing (one SRT cue per segment).
- A **paragraph** groups consecutive segments from the same speaker, targets 10 to 120 seconds, and is the unit of reading and export (TXT / Markdown are written by paragraph).

Subtitles need to be short and reading needs to be long. With only one level, either one subtitle spans several lines or the reading text breaks into one sentence per line.

**⑥ The API contract is a snapshot**

`openapi.json` at the repository root is a committed snapshot of the API, and tests fail when the implementation drifts from it. Compatibility is guarded by tests rather than by remembering to update docs, and every API change shows up clearly in the review diff.

**⑦ Polling first, no webhooks**

Polling `GET /v1/jobs/{id}` is the standard approach, with an optional SSE event stream. Polling is simple and reliable, while webhooks would bring callback addresses, retries, and auth, which is not worth the complexity.

### Directory layout

```text
backend/
  v1/                  /v1 routes, request/response schemas, error codes
  services/            job lifecycle, GPU queue, media and chunking, merging, post-processing,
                       segments/paragraphs, export, model management, video platform rules,
                       direct media, Bilibili login, retention
  backends/            model registry and local ASR engine dispatch (local_asr)
  database/            SQLite models and migrations
  vendor/fireredasr2/  minimal FireRedASR2 inference code (upstream Apache-2.0)
  tests/               default tests (fake engine and platforms, no GPU or network)
  real_tests/          real-model / real-platform tests and result records
console/               console source (React) and its committed build in dist/
deploy/windows/        install, deploy, and dev-instance scripts plus the WinSW template
docs/                  ADRs, model guide, privacy, CI, roadmap, spike report, fix history
openapi.json           API contract snapshot
```

## Known limitations

- **Platform**: Windows 11 + NVIDIA GPU is currently the only supported production environment. macOS / Linux can be used for development and some model verification.
- **Queue**: one GPU, one queue, concurrency 1, no priorities; a long job blocks the GPU jobs behind it. Video jobs with platform subtitles are not affected.
- **Users**: separate operator and business tokens, with shared job data and no quotas. Not suitable for exposure to the internet.
- **Diarization**: short interjections and hosts can be split into several labels, speaker changes can cut a sentence in two, and overlapping speech may be attributed inaccurately. When a very short clip yields no speaker turns, the whole clip is output as one speaker and the stage log records `single_speaker_fallback`.
- **Timestamps**: BeeBox uses the timing from platform subtitles and skips character-level alignment and speaker diarization for those jobs. Models that do not emit timestamps natively (such as Fun-ASR-Nano and Cohere Transcribe) currently get only segment-level timing.
- **Real time**: no streaming or real-time transcription; only files and links.
- **Models**: NeMo models (Parakeet, Canary) have not been verified on real CUDA hardware; FireRedASR2 accepts at most 60 seconds per input; some Hugging Face models need extra authorisation or a mirror.
- **Video platforms**: Bilibili, YouTube, X, and Zhihu integrations rely on undocumented APIs and can break when the platforms change. BeeBox attempts Web renewal when requested by Bilibili. An expired login requires a fresh scan ([ADR-0015](adr/0015-web-qr-renewal.md)); age-restricted YouTube videos need an uploaded cookie; X supports single posts only, protected or blocked posts report login required, and text- or image-only posts report no downloadable video (not retried); Zhihu supports zvideo only, not videos inside answers or articles.
- **Sound only**: posts, page text, and text in images are out of scope, and so is LLM processing such as summaries; those belong to a separate content node ([ADR-0014](adr/0014-content-node-and-direct-media.md)).
- **Results**: transcripts cannot be edited once produced; exports are TXT / Markdown / SRT.

## Roadmap

Model expansion is covered in the [model roadmap](asr-models-roadmap.md).

**Near term: closing quality gaps**
- **General-purpose forced alignment**: any model that does not emit timestamps can run an alignment pass after transcription and get character-level timing. One investment, and every model benefits.
- **Diarization post-processing**: build on the existing short-turn merging and speaker label smoothing to mark overlapping speech and smooth sentence boundaries at speaker changes.
- **Real CUDA verification of the NeMo models**, to decide whether Parakeet / Canary join the official catalog.

**Medium term: new capabilities on the same backbone**
- **Text-to-speech (TTS)**: added as a new `kind` under `/v1/jobs`, sharing files, jobs, the GPU queue, and model management with transcription.
- **MCP adapter**: a thin MCP layer on top of `/v1` so AI agents can call BeeBox without writing code.
- **More models**: Granite Speech 5, Canary-1B-v2, Voxtral Small 24B, and others, each evaluated on honest capability claims, license compliance, and manageable size.

**Longer term**
- Queue priorities or preemption (for example, letting short jobs jump ahead).
- Streaming / near-real-time transcription.
- Splitting the two large modules `services/tasks.py` and `backends/local_asr.py` so each pipeline stage is easier to test and replace on its own.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" width="100%" alt="BeeBox: a speech transcription service that runs on your own computer">
</picture>

# BeeBox

[![license](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE) [![version](https://img.shields.io/badge/version-1.0.5-blue?style=flat-square)](CHANGELOG.md)

[简体中文](README.md) · [Getting started](#getting-started) · [Architecture](#architecture) · [Deployment (Chinese)](deploy/windows/README.md) · [Changelog](CHANGELOG.md)

BeeBox is a speech transcription service that runs on your own computer. Give it a recording, a video file or a video link, and it produces a transcript with timestamps and speakers. Export to TXT, Markdown or SRT subtitles.

Recognition runs on your own GPU, so recordings are not uploaded to the cloud. It is built for Chinese meetings, lectures and interviews, including the English terms mixed into them.

## What it does

| | |
| --- | --- |
| **Many sources** | Audio and video files, links to Bilibili, YouTube and Zhihu videos and X posts, and direct media URLs |
| **A time for every character** | The default model marks when each character starts and ends, so subtitles match the audio |
| **Knows who is speaking** | Each paragraph belongs to one speaker |
| **Leaves the text alone** | Splitting into paragraphs and speakers never changes a recognized character |
| **Long recordings can resume** | Audio is processed in chunks and saved as it goes. After a restart, work continues where it stopped |
| **Uses existing subtitles first** | Bilibili and YouTube videos with subtitles finish in seconds without the GPU |
| **More than 20 local models** | Whisper, SenseVoice, Paraformer and others. [Choose](docs/models.md) by language and speed |
| **API and console** | One HTTP API, plus a web console for uploads and progress |

**Measured** on an RTX 2080 Ti (a modified 22 GB card)

| Material | Result |
| --- | --- |
| 82.7-minute meeting with several speakers | About 13 minutes for recognition, alignment and speakers, with peak VRAM around 10 GB |
| 5-minute conversation, three people | About 83 seconds in total |
| Bilibili video with subtitles | 3 seconds |
| Paragraph quality | 95.5% end with sentence-final punctuation, and none mixes two speakers |

## Getting started

**You need**

- Windows 11 x64, Git for Windows, and [uv](https://docs.astral.sh/uv/) 0.12 or later
- A CUDA-compatible NVIDIA GPU, 16 GB VRAM recommended
- ffmpeg and Deno archives and the model files. Step 3 of the [deployment steps](docs/agent-deploy.en.md) explains how to get them

**1. Install**

Clone the repository, replace the three placeholder paths, and run this from its root in an administrator PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 `
  -ModelRoot '<ModelRoot>' -FfmpegSource '<ffmpeg.zip>' -DenoSource '<deno.zip>'
Invoke-RestMethod http://127.0.0.1:17494/v1/health
```

**2. Load the token and download the recognition model**

The installer generates a random token. In an administrator PowerShell:

```powershell
$env:BEEBOX_API_TOKEN = ((Get-Content C:\BeeBox\secrets\settings.env | Select-String '^BEEBOX_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BEEBOX_API_TOKEN" }
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b/download
Invoke-RestMethod -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b
```

Repeat the last command until `downloaded` and `complete` are both `True`.

**3. Transcribe your first recording**

In the same window, replacing `meeting.m4a` with your file:

```powershell
$h = @{ Authorization = "Bearer $env:BEEBOX_API_TOKEN" }
$file = curl.exe -fsS -H "Authorization: Bearer $env:BEEBOX_API_TOKEN" -F "file=@meeting.m4a" http://127.0.0.1:17494/v1/files | ConvertFrom-Json
if (-not $file.id) { throw "Upload failed" }
$job = Invoke-RestMethod -Method Post -Headers $h -ContentType 'application/json' `
  -Body (@{ source = @{ type = 'file'; file_id = $file.id } } | ConvertTo-Json) http://127.0.0.1:17494/v1/jobs -ErrorAction Stop
$url = "http://127.0.0.1:17494/v1/jobs/$($job.id)"
do {
  Start-Sleep -Seconds 2
  $job = Invoke-RestMethod -Headers $h -Uri $url -ErrorAction Stop
} while ($job.status -in 'queued', 'running')
if ($job.status -ne 'succeeded') { throw "$($job.status) $($job.error_code)" }
Invoke-RestMethod -Headers $h -Uri "$url/exports/md" -OutFile meeting.md
```

For a video link, skip the upload and set `source` to `@{ type = 'url'; url = 'https://www.bilibili.com/video/BV...' }`. Bilibili subtitles require signing in with a QR code in the console first. To ignore subtitles and transcribe the audio, add `options = @{ prefer = 'asr' }` next to `source`.

You can also open `http://127.0.0.1:17494/console` to upload files and follow progress in the browser.

**Upgrades and rollbacks** use one command. Fill in the version you want, for example `v1.0.5`. Add `-DryRun` to preview the plan.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>'
```

See the [deployment guide](deploy/windows/README.md) (Chinese) for installer options, platform sign-in and troubleshooting.

## Let an AI agent deploy it

Open Claude Code, Codex or another coding agent on the target Windows machine and send it this. It will follow the [deployment steps](docs/agent-deploy.en.md) and check each one.

```text
Please deploy BeeBox (https://github.com/HUA1255/beebox) on this Windows 11 machine.
First read docs/agent-deploy.en.md and deploy/windows/README.md in full, then follow the steps.
Rules:
1. Ask me before any step that needs administrator rights or downloads several GB. Leave commands that register, start, stop, or remove Windows services for me to run.
2. Confirm every step with the check described in the guide. If something fails, read the logs to find the cause; do not skip or work around a check.
3. Never print, log, or commit the token in secrets\settings.env or any cookie.
4. When done, report the installed version, the service status, the model status, and the result of the test job.
```

## Architecture

[![BeeBox architecture: recordings, videos and links enter a job queue, go through recognition, alignment, speaker diarization and segmentation, and come out as transcripts and subtitles](docs/assets/architecture.en.png)](docs/assets/architecture.en.svg)

Recognition, alignment and speaker diarization are separate stages that can be replaced one at a time. Inference runs in its own process. See the [design notes](docs/design.en.md) for the reasoning and the job flow.

BeeBox works on its own. It is also part of DSH, a personal content workflow:

[![The DSH system: Beer hands recordings and links to Home, Home dispatches them to BeeBox and Brew, and results return to Beer](docs/assets/system.en.png)](docs/assets/system.en.svg)

[Beer](https://github.com/HUA1255/beer-platform), the writing workspace, submits recordings. [Home](https://github.com/HUA1255/dsh-home), the job gateway, dispatches them. BeeBox transcribes. [Brew](https://github.com/HUA1255/brew) collects, summarizes and writes.

## Known limitations

- Production use requires Windows 11 and an NVIDIA GPU.
- One GPU job runs at a time, with no priorities. A long recording holds up the jobs behind it.
- No real-time transcription.
- Speakers can be mislabeled when people talk over each other. Short interjections may be split into extra speakers.
- Transcripts made from platform subtitles have no character-level timestamps or speakers. Some models only provide segment-level timing.
- Link transcription can break when a platform changes. An expired Bilibili login needs a new QR scan, and age-restricted YouTube videos need an uploaded cookie. X supports single video posts, and Zhihu supports video pages only.
- All callers share the same data. Do not expose BeeBox to the internet.

See the [design notes](docs/design.en.md#known-limitations) for the full list.

## Development

For a quick run on another computer, first set a token or allow local access as described in [access modes](docs/access-control.md) (Chinese):

```powershell
uv sync --frozen
uv run python -m backend.server --host 127.0.0.1 --port 17494
```

When developing on the production machine, use the [separate development instance](deploy/windows/README.md#开发实例d3) (Chinese). The default tests need no GPU, models or network:

```powershell
uv run pytest backend/tests -q
```

[Configuration and API](docs/configuration.en.md) · [Design notes](docs/design.en.md) · [Models](docs/models.md) · [Privacy](docs/privacy.md) · [Decision records](docs/adr/) · [Fix and decision history](docs/history.md) · [Glossary](GLOSSARY.md) · [Development rules](AGENTS.md)

## License

The source code is licensed under [GPL-3.0](LICENSE) (GPL-3.0-only), copyright Feng. The project started from the MIT-licensed asrbox 0.4.0; upstream attribution is in [NOTICE.md](NOTICE.md). FFmpeg, models, and other third-party components are governed by their own licenses; model weights are not distributed with the repository.

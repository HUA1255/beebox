# Deploy BeeBox with an AI agent

[← Back to README](../README.en.md) · [中文](agent-deploy.md)

Paste the prompt from the [README](../README.en.md#let-an-ai-agent-deploy-it) into Claude Code, Codex or another coding agent. These steps are written for the agent. Each has a "Check"; move on only once it passes.

**1. Inspect the environment (read-only)**

```powershell
[System.Environment]::OSVersion.Version   # Windows 11: build 22000 or later
nvidia-smi                                 # shows an NVIDIA GPU and driver version
uv --version                               # 0.12 or later
git --version
Get-PSDrive -PSProvider FileSystem         # keep at least 20 GB free on the install and model drives
```

Check: every command above produces normal output. If uv or Git is missing, tell the user and let them decide whether to install it.

**2. Get the code and check out the latest release**

```powershell
git clone https://github.com/HUA1255/beebox.git
cd beebox
$tag = git describe --tags '--abbrev=0'
git checkout $tag
```

Check: `git status` is clean and `$tag` looks like `v1.x.y`.

**3. Prepare external tools and models**

- ffmpeg / ffprobe: a directory or zip containing `ffmpeg.exe` and `ffprobe.exe`.
- Deno 2.4.3+: a directory or zip containing `deno.exe` to run the default YouTube provider script.
- A model storage root (`<ModelRoot>` below). Place the alignment and diarization models there in advance.

| Directory | Source | Required files |
| --- | --- | --- |
| `<ModelRoot>\models\qwen3-forced-aligner-0.6b` | Hugging Face `Qwen/Qwen3-ForcedAligner-0.6B-hf` | `config.json`, `processor_config.json` or `preprocessor_config.json`, `model.safetensors` or `pytorch_model.bin` |
| `<ModelRoot>\models\pyannote-community-1` | Hugging Face `pyannote/speaker-diarization-community-1` (or a ModelScope mirror) | `config.yaml` and the sub-models it references |

The recognition model (default `qwen3-asr-1.7b`) does not need manual preparation; it is downloaded through the API after installation (step 6).

Check: all required files in the table exist.

**4. Rehearse the install (changes nothing)**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 -DryRun
```

Check: exit code 0, the output lists every install step, and `C:\BeeBox` was not created.

**5. Install for real (maintainer runs this from the repository root in an elevated PowerShell)**

```powershell
$tag = git describe --tags '--abbrev=0'
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 `
  -ModelRoot '<ModelRoot>' -FfmpegSource '<ffmpeg.zip>' -DenoSource '<deno.zip>' -Tag $tag
```

Check:

```powershell
Get-Service BeeBox                                   # Status is Running
Invoke-RestMethod http://127.0.0.1:17494/v1/health   # online and ready are True; version matches $tag
```

The installer generates a random token in `C:\BeeBox\secrets\settings.env` or keeps the existing one. The maintainer loads it into the current session in an elevated PowerShell without printing it.

```powershell
$env:BEEBOX_API_TOKEN = ((Get-Content C:\BeeBox\secrets\settings.env | Select-String '^BEEBOX_API_TOKEN=').Line -split '=', 2)[1]
```

**6. Download the recognition model and confirm model status**

If the model is already installed and complete, skip the `POST` and check its status directly.

```powershell
$h = @{ Authorization = "Bearer $env:BEEBOX_API_TOKEN" }
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b/download
Invoke-RestMethod -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b   # poll until the download finishes
```

Check: `GET /v1/models/qwen3-asr-1.7b` returns `downloaded` and `complete` as `True`, with an empty `missing_files`. Note that `ready` in `/v1/health` only means the database and storage are usable; use `/v1/models` to see whether the models are in place.

**7. End-to-end acceptance**

Take a 1–5 minute recording and use the commands in [Getting started](../README.en.md#getting-started) to upload it, create a job, poll, and fetch the result.

Check: the job reaches `succeeded`, `/v1/jobs/{id}/result` contains segments and paragraphs, and `exports/txt`, `exports/md`, and `exports/srt` all download. Afterwards, delete the test job with `DELETE /v1/jobs/{id}`.

**8. Optional features**

- **Bilibili login**: open `deploy/windows/bilibili-login.cmd` or visit Platform credentials in the console. Sign in if prompted. Scan and confirm in the Bilibili app, then wait for success before closing the page. Existing TV sessions need one new scan to switch to Web.
- **YouTube without login**: follow [deploy/windows/README.md](../deploy/windows/README.md#youtube-免登录与年龄限制-cookie) to check out the bgutil provider version matching the plugin. If YouTube asks for human verification, check Platform credentials in the console or `youtube_provider` in `/v1/health`. The default script mode checks for Deno, the script entry point, and matching versions locally without contacting YouTube.
- **Age-restricted YouTube videos**: on the same page, choose, drop, or paste a Netscape-format `cookies.txt` from your own account, confirm the upload, then retry the job. The earliest expiry shown applies to individual cookies with an expiry date. The session may expire at a different time.
- **LAN access**: the service listens on `0.0.0.0:17494` by default; issue a separate business token to ordinary clients. Do not expose it to the internet.

**9. Upgrade and roll back (maintainer)**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>' -DryRun
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>'
```

The deploy script pauses the queue and waits for the current job to finish, then switches the code, syncs dependencies, migrates the database, restarts the service, and finally checks that `/v1/health` reports the expected version and commit. To roll back, run it again with the previous tag.

## When something goes wrong

- Start with `C:\BeeBox\logs\beebox-server.log` and the WinSW logs in the same directory.
- If a platform download breaks partway through, yt-dlp retries up to five times within the same job, resuming where it left off if the server supports it. If the job still fails, check the job details. An interrupted transfer and a proxy connection failure have different messages.
- Common failures and fixes are listed under "故障排查" (troubleshooting) in [deploy/windows/README.md](../deploy/windows/README.md).
- Do not edit code in `C:\BeeBox\app` by hand. If that working tree is dirty, the next deployment refuses to run.

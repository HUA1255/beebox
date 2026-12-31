<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" width="100%" alt="BeeBox：在自己电脑上运行的语音转写服务">
</picture>

# BeeBox

[![license](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE) [![version](https://img.shields.io/badge/version-1.0.5-blue?style=flat-square)](CHANGELOG.md)

[English](README.en.md) · [快速上手](#快速上手) · [架构](#架构) · [部署说明](deploy/windows/README.md) · [更新日志](CHANGELOG.md)

BeeBox 是一个在自己电脑上运行的语音转写服务。给它录音、视频文件或视频链接，它输出带时间戳和说话人的文字稿，可以导出 TXT、Markdown 和 SRT 字幕。

识别在本机显卡上完成，录音不会上传到云端。它主打中文会议、讲座和访谈，夹杂的英文术语也能识别。

## 能做什么

| | |
| --- | --- |
| **多种来源** | 录音和视频文件，B 站、YouTube、知乎视频和 X 帖子的链接，音视频的下载地址 |
| **每个字都有时间** | 默认模型给每个字标出起止时间，字幕能对准原声 |
| **区分说话人** | 每一段只属于一个说话人，再合并成自然段落 |
| **不改原文** | 分段和分人时，不改动识别出来的任何一个字 |
| **长录音可以续跑** | 分块识别，每块随时保存。服务重启后从断点继续 |
| **优先用现成字幕** | B 站和 YouTube 有字幕时直接取用，几秒完成，不占显卡 |
| **20 多个本地模型** | Whisper、SenseVoice、Paraformer 等，按语言和速度[选用](docs/models.md) |
| **接口和控制台** | 统一的 HTTP 接口，另有网页控制台可以上传文件、查看进度 |

**实测**（RTX 2080 Ti，22 GB 改装版）

| 素材 | 结果 |
| --- | --- |
| 82.7 分钟多人会议 | 识别、对齐、区分说话人共约 13 分钟，显存峰值约 10 GB |
| 5 分钟三人对话 | 全部完成约 83 秒 |
| 有字幕的 B 站视频 | 3 秒 |
| 段落质量 | 95.5% 的段落以句末标点结尾，没有段落混入两个说话人 |

## 快速上手

**需要准备**

- Windows 11 x64、Git for Windows、[uv](https://docs.astral.sh/uv/) 0.12 或更新版本
- NVIDIA 显卡，兼容 CUDA，建议 16 GB 显存
- ffmpeg、Deno 的压缩包和模型文件，准备方法见[部署步骤](docs/agent-deploy.md)第 3 步

**1. 安装**

克隆仓库，在根目录用管理员 PowerShell 执行，换掉三个占位路径：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 `
  -ModelRoot '<ModelRoot>' -FfmpegSource '<ffmpeg.zip>' -DenoSource '<deno.zip>'
Invoke-RestMethod http://127.0.0.1:17494/v1/health
```

**2. 读取令牌，下载识别模型**

安装时会生成随机令牌。在管理员 PowerShell 里执行：

```powershell
$env:BEEBOX_API_TOKEN = ((Get-Content C:\BeeBox\secrets\settings.env | Select-String '^BEEBOX_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BEEBOX_API_TOKEN" }
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b/download
Invoke-RestMethod -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b
```

重复最后一条命令，直到 `downloaded` 和 `complete` 都是 `True`。

**3. 转写第一段录音**

在同一个窗口执行，把 `meeting.m4a` 换成你的录音：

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

转写视频链接时跳过上传，把 `source` 换成 `@{ type = 'url'; url = 'https://www.bilibili.com/video/BV...' }`。取 B 站字幕要先在控制台扫码登录。想跳过字幕直接识别声音，在 `source` 旁边加上 `options = @{ prefer = 'asr' }`。

也可以打开 `http://127.0.0.1:17494/console`，在网页里上传和查看。

**升级和回滚**都用同一条命令，填要切换到的版本号，例如 `v1.0.5`。加 `-DryRun` 可以先看计划。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>'
```

安装参数、平台登录和故障排查见[部署说明](deploy/windows/README.md)。

## 让 AI Agent 帮你部署

在目标 Windows 机器上打开 Claude Code、Codex 等编程 Agent，把这段话发给它。它会按[部署步骤](docs/agent-deploy.md)逐步检查。

```text
请在这台 Windows 11 机器上部署 BeeBox（https://github.com/HUA1255/beebox）。
先完整阅读仓库的 docs/agent-deploy.md 和 deploy/windows/README.md，再按步骤执行。
规则：
1. 需要管理员权限或要下载数 GB 内容的步骤，先说明要做什么，等我确认。涉及注册、启停或卸载 Windows 服务的命令交给我执行。
2. 每一步都用指南里的检查方法确认结果，失败时先看日志定位原因，不要跳过或绕过检查。
3. 不要打印、记录或提交 secrets\settings.env 里的 token 和任何 cookie。
4. 完成后告诉我：安装的版本、服务状态、模型状态，以及测试任务的结果。
```

## 架构

[![BeeBox 架构：录音、视频和链接进入任务队列，经过识别、对齐、说话人分离和分段，输出文字稿和字幕](docs/assets/architecture.png)](docs/assets/architecture.svg)

识别、对齐和区分说话人是三个独立阶段，可以分别替换。推理在单独的进程里运行。选型理由和任务流程见[设计说明](docs/design.md)。

BeeBox 可以单独使用，也是 DSH 个人内容工作流的一部分：

[![DSH 系统全景：Beer 把录音和链接交给 Home，Home 分派给 BeeBox 和 Brew，再把成果交回 Beer](docs/assets/system.png)](docs/assets/system.svg)

写作工作台 [Beer](https://github.com/HUA1255/beer-platform) 提交录音，任务网关 [Home](https://github.com/HUA1255/dsh-home) 分派任务，BeeBox 负责转写，[Brew](https://github.com/HUA1255/brew) 负责采集、摘要和写作。

## 已知限制

- 正式运行只支持 Windows 11 和 NVIDIA 显卡。
- 一次只处理一个 GPU 任务，没有优先级，长录音会挡住后面的任务。
- 不支持实时转写。
- 多人抢话时，说话人可能标错。很短的插话可能被拆成多个说话人。
- 使用平台字幕时，没有逐字时间戳，也不区分说话人。部分模型只有句段级时间戳。
- 视频平台改版后，链接转写可能失效。B 站登录失效要重新扫码，YouTube 年龄限制视频需要上传 cookie。X 只支持单条视频帖，知乎只支持视频页。
- 所有调用方共用一份数据，不要向公网开放。

完整说明见[设计说明](docs/design.md#已知限制)。

## 开发

在另一台电脑上临时运行时，先按[访问模式](docs/access-control.md)设置令牌或本机访问：

```powershell
uv sync --frozen
uv run python -m backend.server --host 127.0.0.1 --port 17494
```

和线上服务同机开发时，使用[独立的开发实例](deploy/windows/README.md#开发实例d3)。默认测试不需要显卡、模型和网络：

```powershell
uv run pytest backend/tests -q
```

[配置与接口](docs/configuration.md) · [设计说明](docs/design.md) · [模型指南](docs/models.md) · [隐私](docs/privacy.md) · [架构决策](docs/adr/) · [修复与决策历史](docs/history.md) · [术语](GLOSSARY.md) · [开发规范](AGENTS.md)

## 许可

源代码采用 [GPL-3.0](LICENSE)（GPL-3.0-only），版权归 Feng 所有。项目起步于 MIT 许可的 asrbox 0.4.0，上游署名见 [NOTICE.md](NOTICE.md)。FFmpeg、模型及其他第三方组件分别受各自许可证约束；模型权重不随仓库分发。

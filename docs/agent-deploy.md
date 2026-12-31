# 用 AI Agent 部署 BeeBox

[← 返回 README](../README.md) · [English](agent-deploy.en.md)

把 [README 里的提示词](../README.md#让-ai-agent-帮你部署)发给 Claude Code、Codex 等编程 Agent。以下步骤写给 Agent 看。每一步都有"检查"项，满足后再进入下一步。

**1. 检查环境（只读）**

```powershell
[System.Environment]::OSVersion.Version   # Windows 11：Build 22000 及以上
nvidia-smi                                 # 能看到 NVIDIA GPU 和驱动版本
uv --version                               # 0.12 或更高
git --version
Get-PSDrive -PSProvider FileSystem         # 安装盘和模型盘建议各留 20 GB 以上
```

检查：上面每条命令都正常输出。缺 uv 或 Git 时，先告诉用户，由用户决定是否安装。

**2. 获取代码并切到最新发布版本**

```powershell
git clone https://github.com/HUA1255/beebox.git
cd beebox
$tag = git describe --tags '--abbrev=0'
git checkout $tag
```

检查：`git status` 干净，`$tag` 形如 `v1.x.y`。

**3. 准备外部工具和模型**

- ffmpeg / ffprobe：准备一个包含 `ffmpeg.exe` 和 `ffprobe.exe` 的目录或 zip。
- Deno 2.4.3+：准备一个包含 `deno.exe` 的目录或 zip（YouTube 默认的免登录脚本需要）。
- 模型存储根目录（下文用 `<ModelRoot>` 表示）。对齐模型和说话人分离模型需要预先放进去：

| 目录 | 来源 | 必需文件 |
| --- | --- | --- |
| `<ModelRoot>\models\qwen3-forced-aligner-0.6b` | Hugging Face `Qwen/Qwen3-ForcedAligner-0.6B-hf` | `config.json`、`processor_config.json` 或 `preprocessor_config.json`、`model.safetensors` 或 `pytorch_model.bin` |
| `<ModelRoot>\models\pyannote-community-1` | Hugging Face `pyannote/speaker-diarization-community-1`（或 ModelScope 镜像） | `config.yaml` 及其引用的子模型 |

识别模型（默认 `qwen3-asr-1.7b`）不用手动准备，安装后通过接口下载（见第 6 步）。

检查：上表中的必需文件都存在。

**4. 预演安装（不改动机器）**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 -DryRun
```

检查：退出码为 0，输出列出了全部安装步骤，并且没有创建 `C:\BeeBox`。

**5. 正式安装（由维护者在仓库根目录用管理员 PowerShell 执行）**

```powershell
$tag = git describe --tags '--abbrev=0'
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 `
  -ModelRoot '<ModelRoot>' -FfmpegSource '<ffmpeg.zip>' -DenoSource '<deno.zip>' -Tag $tag
```

检查：

```powershell
Get-Service BeeBox                                   # Status 为 Running
Invoke-RestMethod http://127.0.0.1:17494/v1/health   # online、ready 为 True，version 与 $tag 一致
```

安装脚本会在 `C:\BeeBox\secrets\settings.env` 里生成随机 token，已有的会保留。由维护者在管理员 PowerShell 里把它读到当前会话的环境变量中，不要输出到屏幕。

```powershell
$env:BEEBOX_API_TOKEN = ((Get-Content C:\BeeBox\secrets\settings.env | Select-String '^BEEBOX_API_TOKEN=').Line -split '=', 2)[1]
```

**6. 下载识别模型并确认模型状态**

已有完整模型时跳过 `POST`，直接查看状态即可。

```powershell
$h = @{ Authorization = "Bearer $env:BEEBOX_API_TOKEN" }
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b/download
Invoke-RestMethod -Headers $h http://127.0.0.1:17494/v1/models/qwen3-asr-1.7b   # 轮询到下载完成
```

检查：`GET /v1/models/qwen3-asr-1.7b` 返回的 `downloaded` 和 `complete` 都为 `True`，`missing_files` 为空。注意，`/v1/health` 的 `ready` 只表示数据库和存储可用，模型是否齐全要看 `/v1/models`。

**7. 端到端验收**

用一段 1 到 5 分钟的录音，按[快速上手](../README.md#快速上手)里的命令上传、建任务、轮询，再取回结果。

检查：任务状态变为 `succeeded`，`/v1/jobs/{id}/result` 有分段和段落，`exports/txt`、`exports/md`、`exports/srt` 都能下载。完成后用 `DELETE /v1/jobs/{id}` 删掉测试任务。

**8. 可选功能**

- **B 站登录**：双击 `deploy/windows/bilibili-login.cmd`，或进入控制台的“平台凭证”页。按提示登录控制台，用哔哩哔哩 App 扫码并确认，保持页面打开直到登录成功。已有 TV 登录需重新扫码一次才能切换到 Web。
- **YouTube 免登录**：按 [deploy/windows/README.md](../deploy/windows/README.md#youtube-免登录与年龄限制-cookie) 检出与插件同版本的 bgutil provider。遇到人机验证，先看控制台“平台凭证”页或 `/v1/health` 的 `youtube_provider`。默认的脚本模式下，可以查本机是否有 Deno 和脚本入口、脚本和插件的版本是否匹配。这个检查不会向 YouTube 发请求。
- **YouTube 年龄限制视频**：在“平台凭证”页选择、拖入或粘贴自己账号的 Netscape 格式 `cookies.txt`，点“上传并替换”后重试任务。页面显示的是有期限的 cookie 中最早的到期日期，不能据此判断整个登录何时失效。
- **局域网访问**：默认监听 `0.0.0.0:17494`，普通调用方使用单独的业务令牌；不要对公网开放。

**9. 升级与回滚（由维护者执行）**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>' -DryRun
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\deploy.ps1 -Tag '<tag>'
```

部署脚本会先暂停队列、等当前任务跑完，再切换代码、同步依赖、迁移数据库、重启服务，最后核对 `/v1/health` 报告的版本号和 commit。回滚就是用上一个 tag 再跑一遍。

## 出问题时

- 先看 `C:\BeeBox\logs\beebox-server.log` 和同目录的 WinSW 日志。
- 平台视频下载中途断开，yt-dlp 会在同一次任务里最多重试 5 次，源站支持时从断点接着下。重试后仍失败，先看任务详情，下载中断和代理连接失败的提示不同。
- 常见故障和处理办法见 [deploy/windows/README.md](../deploy/windows/README.md) 的"故障排查"。
- 不要手动修改 `C:\BeeBox\app` 里的代码。工作区一旦不干净，下次部署会拒绝执行。

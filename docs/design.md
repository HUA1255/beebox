# BeeBox 设计说明

[← 返回 README](../README.md) · [English](design.en.md)

为什么这样设计，一个任务怎么走完，接下来做什么。

## 选型与理由

### 产品形态：只提供接口的服务

BeeBox 起步于开源项目 [asrbox](https://github.com/Goldloli/asrbox)，在它的基础上几乎完全重写：去掉了网页工作台和大模型加工功能，围绕统一的 `/v1` 任务接口重新设计。

**为什么只做接口**
- 转写是基础能力，最好的用法是被其他应用和 Agent 调用，而不是再做一个封闭的工作台。
- 校对、翻译、摘要更适合交给下游的大模型管线。服务只做一件事，才能把它做稳。
- 自带的控制台也只是"又一个调用方"，只使用公开接口。这样接口本身必须够用，不存在后门。

### ASR 基座：Qwen3-ASR-1.7B + ForcedAligner + pyannote

| 环节 | 选择 | 理由 | 备选 / 为什么没选 |
| --- | --- | --- | --- |
| 语音识别 | **Qwen3-ASR-1.7B**（Apache-2.0，fp16） | 中文会议、讲座的准确率明显更好 | Whisper large-v3：生态成熟但中文较弱；FireRedASR2：中文强，但当时工具链不完善 |
| 时间戳 | **Qwen3-ForcedAligner-0.6B** | Qwen3-ASR 本身不出精确时间戳，对齐器能给到字符级 | — |
| 说话人分离 | **pyannote community-1**（可用 ModelScope 镜像） | 中文会议实测可用，不需要 Hugging Face token | sherpa-onnx：依赖轻但未实测；MOSS-Transcribe-Diarize：联合分离，但会替换掉识别基座 |

识别、对齐、分离**分阶段**执行，不用一个端到端模型。每个阶段都能单独替换、单独失败、单独度量；代价是阶段之间的拼接要自己处理（见[已知限制](../README.md)）。

选型有实测支撑：[Gate 1 报告](spikes/0001-gate1.md)用 82.7 分钟的真实录音跑通了全链路，识别加对齐的显存峰值约 8.6 GB，pyannote 约 1.6 GB。详见 [ADR-0001](adr/0001-qwen3-asr-base.md)、[ADR-0005](adr/0005-pyannote-diarization.md)。

### 多模型目录：基座之外，按需选用

- **Whisper 系**：transformers / faster-whisper（CTranslate2）各五档，含 Distil-Whisper（仅英文）
- **中文优先**：SenseVoice Small、Paraformer-large、Fun-ASR-Nano、FireRedASR2-AED 1.1B
- **speech-LM 多语言**：Qwen3-ASR 0.6B / 1.7B、Granite Speech 4.1、Cohere Transcribe、ARK-ASR、Voxtral Mini
- **联合分离**：MOSS-Transcribe-Diarize 0.9B
- **NeMo（可选运行时）**：Parakeet TDT 0.6B v3、Canary 1B Flash

**为什么不只用一个模型**：没有哪个模型在所有语言、时长和速度上都最好。例如实测 Paraformer 是目录里最快的（RTF ≈ 0.1），而 Distil-Whisper 只适合英文，用在中文上会凭空生成英文。每个模型都**如实声明**自己的语言覆盖、时间戳和说话人能力、支持的设备，由调用方按需选择。

**为什么权重不进仓库**：权重动辄数 GB，许可证也各不相同（Apache-2.0、MIT、CC-BY-4.0、模型专有协议）。所以按需从 ModelScope / Hugging Face 下载，并在 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) 维护署名。详见[模型指南](models.md)和[模型路线图](asr-models-roadmap.md)。

### 部署：Windows 原生服务

| 选择 | 理由 |
| --- | --- |
| Windows 11 原生运行，依赖由 **uv** 锁定 | 消费级 GPU 主机大多是 Windows。Docker 在 Windows 上用 GPU 要绕道 WSL，镜像有 20 多 GB，排查问题时多一层 |
| 用 **WinSW** 托管为系统服务 | 开机自启、不需要登录、崩溃后 5 秒自动重启 |
| 按 **git tag** 部署 | 线上运行的代码永远对应一个明确的版本，回滚就是换一个 tag |
| 控制台构建产物 `console/dist` 提交进仓库 | 生产机不需要安装 Node，服务只占一个端口；CI 会检查构建产物与源码一致 |

开发也可以在同一台机器上进行：**开发实例与线上实例严格隔离**，目录、端口（17495 和 17494）、数据和 token 各自独立，模型目录只读共享。详见 [ADR-0010](adr/0010-windows-native-deployment.md)。

### 技术栈

| 层 | 选择 | 理由 |
| --- | --- | --- |
| Web 框架 | FastAPI + Uvicorn | 原生生成 OpenAPI，接口契约可以做成快照测试；Pydantic 统一校验 |
| 存储 | SQLite（SQLAlchemy）+ 本地数据目录 | 单机部署不需要独立的数据库进程，备份就是复制目录 |
| 推理 | PyTorch / transformers / CTranslate2 / FunASR | 覆盖目录中所有模型的官方推理路径 |
| 媒体 | ffmpeg / ffprobe | 事实标准，格式覆盖最全 |
| 媒体链接 | yt-dlp + bgutil（YouTube PO token）+ bilibili-api（扫码登录） | 能拿到平台字幕和高音质音轨；X、知乎也走 yt-dlp；版本锁定 |
| 媒体直链 | requests（独立会话）+ ffprobe | 自己控制每一跳跳转和地址校验；下载完用 ffprobe 确认真的有音轨 |
| 依赖管理 | uv + `uv.lock` | 可复现、安装快，生产与开发用同一份锁文件 |
| 控制台 | React + Vite + TypeScript，Playwright 端到端测试 | 只使用公开接口的轻量单页应用 |

### 安全与数据

- 监听非回环地址时**必须配置 Bearer token 才能启动**，不会意外在局域网里裸奔；不接受放在 URL 参数里的 token，避免它出现在日志中。
- 浏览器或播放器无法携带请求头时，使用 60 秒有效、只能用一次、绑定路径的临时票据。
- **任务成功后立即删除源媒体和临时音频**，结果默认保留 30 天后自动清理。
- 下载用的平台凭证（B 站、YouTube cookie）**只写不读**：接口不回显、日志不记录、不进数据库。
- 媒体直链下载前解析出全部地址，**每一跳跳转都重新校验**（最多 5 跳），只接受公网地址，指向回环、内网、链路本地、组播的一律拒绝；还会检查 Content-Type、文件大小上限（`BEEBOX_MAX_UPLOAD_BYTES`）和音轨。

详见 [ADR-0011](adr/0011-lan-token-and-retention.md)、[隐私与本地数据](privacy.md)。

## 整体架构

### 分层总览

[![BeeBox 架构：录音、视频和链接进入任务队列，经过识别、对齐、说话人分离和分段，输出文字稿和字幕](assets/architecture.png)](assets/architecture.svg)

### 一条转写任务怎么走

```text
POST /v1/files（流式上传）
  └─ POST /v1/jobs  → 状态 queued，进入 GPU 队列
       └─ preprocessing   ffprobe 预检 + ffmpeg 转成统一格式的 WAV
       └─ waiting_model   需要时下载 / 加载模型
       └─ transcribing    长音频按 120s 窗口、2s 重叠切成分块，逐块推理，进度落库
                          → 强制对齐得到字符级时间戳
                          → 跨块合并去重
       └─ diarize         （可选）pyannote 说话人分离，再把说话人归属到文字上
       └─ 后处理          句子级分段（句末标点 > 停顿 > 长度上限）→ 同说话人分组成段落
       └─ exporting       TXT / Markdown 按段落，SRT 按分段
  └─ succeeded：删除源媒体与临时音频，结果保留 30 天
```

媒体链接任务先在 GPU 队列外解析。默认情况下，B 站、YouTube 上有可用的人工或自动字幕，就直接转换成同样的分段和段落，**完全不占 GPU**。没有可用字幕，或调用方指定 `prefer=asr`，就优先下载音轨。平台只提供音视频合在一起的文件时，先下载再用 ffmpeg 提取音轨。X 单条帖子和知乎视频没有平台字幕，总是下载音轨识别；X 的 `t.co` 短链在任务开始时经 `BEEBOX_DOWNLOAD_PROXY` 展开。哪些主机、哪些链接形态算单个作品、各平台有什么能力，都写在一张平台规则表里（`backend/services/video_platform/platforms.py`），加一个平台就是加一条规则；主页、搜索、回答、文章这类不是单个作品的链接，提交时就拒绝。

媒体直链（`source.type = "direct"`）跳过平台这一层：校验地址、下载、ffprobe 确认音轨，然后直接走识别流程。调用方带的 `title`、`author`、`platform`、`page_url` 原样写进结果的 `source`。直链过期或服务器返回 4xx / 5xx 时报可重试的错误，调用方可以换一个新地址重新提交。

### 关键设计

**① 所有能力共用一个任务资源和一个 GPU 队列**（[ADR-0009](adr/0009-unified-job-api.md)）

- 一块 16 GB 显卡上，两个进程各自加载模型就会互相挤爆显存，所以由**一个进程统一排队、统一加载和卸载模型**。
- 队列严格先进先出、并发为 1，可以暂停：当前任务跑完后，新任务继续排队，恢复后接着跑。部署和真实模型测试之前都会先暂停队列。
- 对外只有 `/v1/jobs`（用 `kind` 区分能力）和 `/v1/files`。以后加入语音合成，只是多一个 `kind`，任务、进度、文件、鉴权、模型管理全部复用，调用方也只需要一套轮询逻辑。
- 对外状态只有五个：`queued / running / succeeded / failed / cancelled`。细节放在 `stage`、`progress`、`error_code`、`retryable` 里，错误格式统一为 `{detail, error_code, stage}`。调用方的状态机永远简单，内部阶段可以自由演进。

**② SpeechEngine：流水线与模型之间唯一的边界**

流水线从不直接导入任何模型运行时，只构造 `SpeechRequest`、消费 `TranscriptionResult`。边界后面有两个实现：`local` 接真实的识别、对齐和分离模型；`fake` 是脚本化的替身，返回预设的分段、说话人或失败。

这样一来，分块、合并、后处理、段落、导出这些真正复杂的逻辑，都能在**没有 GPU、没有模型、没有网络**的 CI 上用真代码测到。

**③ 推理放在独立子进程，并带活跃心跳**

- 模型崩溃、显存泄漏、CUDA 死锁都不会拖垮 API 进程；任务结束后子进程退出，显存一定能释放干净。
- 进程还活着不代表还在干活：推理死锁时进程依然存在。worker 把自己累计的 CPU 时间作为心跳上报，心跳停止增长、或者超过硬上限仍没有产出，才判定为停滞并终止。慢的分块不会被误杀，卡死的分块也不会一直占着队列。

**④ 分块落库，支持断点续跑**

长录音切成 120 秒、重叠 2 秒的分块，每一块的结果和状态都写进数据库。服务重启或崩溃后，任务从上一个完成的分块继续，排队中的任务按原顺序恢复。对一段 80 分钟的录音来说，出问题时最多重跑两分钟，而不是从头再来。

**⑤ 分段与段落两级文本结构**（[ADR-0007](adr/0007-paragraph-contract.md)）

- **分段**大约是一句话，只属于一个说话人，是字幕和时间轴的单位（SRT 一条对应一个分段）。
- **段落**由同一说话人的若干分段组成，目标长度 10 到 120 秒，是阅读和导出的单位（TXT / Markdown 按段落输出）。

字幕需要短，阅读需要长。只有一级的话，要么一条字幕好几行，要么阅读稿碎成一句一行。

**⑥ 接口契约即快照**

仓库根目录的 `openapi.json` 是提交进仓库的接口快照，实现与快照不一致时测试直接失败。接口兼容性靠测试守护，而不是靠文档自觉；每次接口变更都会在评审 diff 里清楚显示出来。

**⑦ 轮询为主，不做 webhook**

调用方轮询 `GET /v1/jobs/{id}` 是标准用法，SSE 事件流可选。轮询足够简单可靠，而 webhook 要处理回调地址、重试和鉴权，复杂度不划算。

### 目录结构

```text
backend/
  v1/                  /v1 路由、请求/响应 schema、错误码
  services/            任务生命周期、GPU 队列、媒体与分块、合并、后处理、
                       分段/段落、导出、模型管理、视频平台规则表、媒体直链、
                       B 站登录、保留期清理
  backends/            模型注册表（registry）与本地 ASR 引擎分发（local_asr）
  database/            SQLite 模型与迁移
  vendor/fireredasr2/  FireRedASR2 最小推理集（上游 Apache-2.0）
  tests/               默认测试（假引擎、假平台，无需 GPU 与网络）
  real_tests/          真实模型 / 真实平台测试及结果记录
console/               控制台源码（React）与已提交的构建产物 dist/
deploy/windows/        安装、部署、开发实例脚本与 WinSW 模板
docs/                  ADR、模型指南、隐私、CI、路线图、spike 报告、修复历史
openapi.json           接口契约快照
```

## 已知限制

- **平台**：目前只支持 Windows 11 + NVIDIA GPU 作为生产环境。macOS / Linux 可以用于开发和部分模型验证。
- **队列**：单卡、单队列、并发为 1，没有优先级，长任务会挡住后面的 GPU 任务；有平台字幕的视频任务不受影响。
- **用户**：管理员与业务令牌分开，仍为单用户，任务数据共享且无配额，不适合对公网开放。
- **说话人分离**：短插话和主持人容易被拆成多个标签，说话人切换点可能切断一句话，重叠语音的归属不一定准确。很短的片段分不出说话人时，整段按一个说话人输出，阶段日志里会标出 `single_speaker_fallback`。
- **时间戳**：直接用平台字幕时沿用字幕的时间轴，不做字符级对齐和说话人分离。原生不输出时间戳的模型（如 Fun-ASR-Nano、Cohere Transcribe）暂时只有句段级时间轴。
- **实时**：不支持流式或实时转写，只处理文件和链接。
- **模型**：NeMo 模型（Parakeet、Canary）还没在 CUDA 真机上验证；FireRedASR2 单次输入上限 60 秒；部分 Hugging Face 模型需要额外授权或镜像源。
- **视频平台**：依赖 B 站、YouTube、X、知乎的非公开接口，平台改版可能导致失效。B 站 Web 登录按平台要求尝试续期，登录失效仍需本人扫码（[ADR-0015](adr/0015-web-qr-renewal.md)）；YouTube 年龄限制视频需要上传 cookie；X 只支持单条帖子，受保护或被屏蔽的帖子报需要登录，纯文字、纯图片的帖子报没有可下载的视频（不重试）；知乎只支持 zvideo，回答和文章里的视频不支持。
- **只管声音**：图文、网页正文、图片里的文字不在 BeeBox 处理范围内，摘要等大模型加工也不在，这些交给独立的内容节点（[ADR-0014](adr/0014-content-node-and-direct-media.md)）。
- **结果**：转写稿产出后不可修改；导出格式为 TXT / Markdown / SRT。

## 路线图

模型扩充见[模型路线图](asr-models-roadmap.md)。

**近期：补齐质量短板**
- **通用强制对齐**：任何不输出时间戳的模型，转写完成后都可以再跑一次对齐，升级为字符级时间轴。一次投入，全部模型受益。
- **说话人分离后处理**：在已有的短片段合并和标签平滑基础上，进一步标记重叠语音，在说话人切换处平滑句子边界。
- **NeMo 模型的 CUDA 真机验证**，决定 Parakeet / Canary 是否进入正式目录。

**中期：新能力，同一套骨架**
- **语音合成（TTS）**：作为 `/v1/jobs` 下的新 `kind` 接入，与转写共用文件、任务、GPU 队列和模型管理。
- **MCP 适配层**：在 `/v1` 之上加一层很薄的 MCP 适配，让 AI Agent 不写代码也能直接调用。
- **更多模型**：Granite Speech 5、Canary-1B-v2、Voxtral Small 24B 等，按"能力如实声明、许可合规、体积可控"的原则逐个评估。

**长期**
- 队列优先级或抢占（例如短任务插队）。
- 流式 / 近实时转写。
- 拆分 `services/tasks.py` 和 `backends/local_asr.py` 两个大模块，让流水线各阶段更容易单独测试和替换。

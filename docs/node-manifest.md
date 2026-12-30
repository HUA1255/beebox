# 转写能力清单

[合成响应](../backend/tests/fixtures/node-manifest.json) 展示 `GET /v1/capabilities` 的兼容子集。现有契约见 [OpenAPI 快照](../openapi.json)，调用方无需先读取清单。

## 如何读样例

- `document=node.manifest`，`protocol=1` 指清单协议，`major=1` 指转写能力主版本。`product_version` 取自 `backend.__version__`，与健康检查的 `version` 同源。样例固定使用 1.0.5 作为示意。
- `instance_id` 初次读取时生成并保存到任务数据库。重启保持不变，使用新数据库生成新编号。复制数据库会复制身份，不能让两个副本同时接单。`revision` 从 1 开始，在读取时检测到版本、输入、导出、平台支持或限制等静态声明变化时递增。
- `capabilities` 列出安装支持。`speech.transcribe` 表示节点在本地转写，`ready` 表示文件和媒体直链按默认选项转写的本地条件就绪。请同时检查健康接口的存储和队列状态。所需模型不可用时保留声明并设为 `false`。队列繁忙但仍可接收任务时保持 `true`，任务按序等待。这两种变化都不增加 `revision`。已有转写稿仍可导出。

## 文件和媒体直链就绪

- 默认请求启用说话人分离。默认模型不原生提供说话人标签时，`ready` 还要求探针发现 pyannote 且分离模型通过本地文件检查。只有分离条件不满足时，调用方仍可在 `ready_without_diarization=true` 时显式提交 `options.diarization=false`。
- 分离模型按 [community-1 预置清单](../scripts/preseed-models.ps1) 检查 `config.yaml`、`segmentation/pytorch_model.bin`、`embedding/pytorch_model.bin` 和 `plda/plda.npz` 是否均为非空普通文件。探测不解析 YAML 或校验权重内容。自定义目录布局可能显示未就绪，实际加载流程不变。
- 两种请求都检查默认模型、运行环境以及 ffprobe 和 ffmpeg。按通用媒体格式判断，单个 WAV 可能无需转换。本地 Qwen3-ASR 还需独立的强制对齐模型。检查复用启动探针，只核对本机文件，不加载权重或验证推理结果。
- 所有就绪字段均为动态状态，不影响 `revision`。

## 对应现有接口

`beebox.transcription.v1` 对应 `POST /v1/jobs` 的 `kind=transcription`。每次选一种输入。

| 输入 | 提交方式 |
| --- | --- |
| `audio.file` | 先向 `POST /v1/files` 上传文件，再提交 `source.type=file` 和返回的 `file_id` |
| `media.link` | 提交 `source.type=url` 和单个作品的 `url`，支持的平台见 `platforms` |
| `media.direct` | 提交 `source.type=direct` 和音视频文件的 `url`，节点需联网下载 |

轮询 `GET /v1/jobs/{job_id}` 至 `succeeded`，再用 `GET /v1/jobs/{job_id}/exports/{format}` 获取导出物。`md` 对应 `transcript.md`，`srt` 对应 `subtitles.srt`。另有 `txt` 对应 `transcript.txt`。`limits.max_upload_bytes` 限制上传和媒体直链的文件大小。转写在节点本地运行，媒体链接和媒体直链需要访问相应的外部站点。

## 媒体链接就绪

`platform_subtitles` 列出支持平台字幕的站点。`link_readiness` 按平台提供实时检查结果，它和 `ready` 都不计入静态版本。

- `asr` 对应显式选择 `options.prefer=asr` 并保留默认分离。`asr_without_diarization` 对应同时设置 `options.diarization=false`。两者还需要下载工具和对应平台依赖。B 站未登录时，此选项允许匿名音轨，默认请求仍要求登录。
- 无法检查 B 站登录路径时，健康接口仍返回 200 和 `bilibili_login=absent`，清单将 B 站的 `subtitles` 标为 `false`。默认任务返回 `VIDEO_LOGIN_REQUIRED`。
- `subtitles` 表示可尝试请求平台字幕。支持人工和自动生成字幕。它无需语音模型，缺少指定语言时不能保证成功。默认流程找不到可用字幕时可能需要语音识别。
- 仅检查本地条件。平台登录、下载工具和 YouTube 提供方配置都可能限制可用路径。清单查询不访问作品，不保证网络、登录或具体字幕轨道可用。

## 访问边界

以下为配置 Bearer 令牌时的现状，见 [鉴权中间件](../backend/app.py) 和 [票据范围校验](../backend/services/resource_tickets.py)。未配置令牌时只允许回环监听，默认仍拒绝业务访问。显式选择来源模式后，获准直连来源可以不带令牌查询清单。

- 公开探测仅有 `GET /v1/health`。其 `ready` 检查数据库和存储，无法确认转写模型可用。匿名请求可见队列长度和暂停状态，当前任务标识和类型仅对已认证调用方可见。
- 清单使用业务鉴权。业务令牌不能执行管理操作，单次票据只允许文件内容和导出物。令牌升级、访问范围与回退见[权限清单](access-control.md)。

## 核对业务访问模式

`GET /v1/capabilities` 返回 200 时，响应中恰有一个 `X-Node-Access-Mode`。它表示节点实际采用的业务访问模式，与本次请求是否携带 Bearer 令牌无关。拒绝请求时不返回此头。切换模式不改变清单正文或 `revision`。

| 响应头值 | 对应的启动配置 |
| --- | --- |
| `token` | 默认模式 |
| `local` | `--access-mode local` |
| `trusted_network` | `--access-mode trusted-network` 并指定可信来源 |

调用方应在正常读取清单时核对响应头与预期模式。若缺少、重复、无法识别或与预期不符，暂停派单并核对节点版本及配置。不要移除令牌重试，也不要用公开健康探测推断访问模式。

## 离线复验

在本仓库用锁定依赖执行。旧接口测试使用合成输入、假引擎和临时存储，无需真实模型或凭证。

```powershell
uv run --frozen pytest -q backend/tests/test_node_manifest.py backend/tests/test_openapi_snapshot.py backend/tests/test_v1_api.py backend/tests/test_v1_direct_source.py backend/tests/test_v1_errors_auth.py backend/tests/test_v1_queue.py
```

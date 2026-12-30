# 转写能力清单（拟议）

[合成响应](../backend/tests/fixtures/node-manifest.json) 展示拟议的 `GET /v1/capabilities`。当前版本没有这个路由。现有契约见 [OpenAPI 快照](../openapi.json)，调用方无需先读取清单。

## 如何读样例

- `document=node.manifest`，`protocol=1` 指清单协议，`major=1` 指转写能力主版本。`product_version` 取自 `backend.__version__`，与健康检查的 `version` 同源。样例固定使用 1.0.5 作为示意。
- `instance_id` 标识一次安装，重启保持不变。每个实例单独维护递增的 `revision`，只在静态声明变化时递增，例如增加输入类型。
- `capabilities` 列出安装支持。`speech.transcribe` 表示节点在本地转写，`ready` 表示当前能否接收该能力的新任务。所需模型不可用时保留声明并设为 `false`。队列繁忙但仍可接收任务时保持 `true`，任务按序等待。这两种变化都不增加 `revision`。已有转写稿仍可导出。

## 对应现有接口

`beebox.transcription.v1` 对应 `POST /v1/jobs` 的 `kind=transcription`。每次选一种输入。

| 输入 | 提交方式 |
| --- | --- |
| `audio.file` | 先向 `POST /v1/files` 上传文件，再提交 `source.type=file` 和返回的 `file_id` |
| `media.direct` | 提交 `source.type=direct` 和音视频文件的 `url`，节点需联网下载 |

轮询 `GET /v1/jobs/{job_id}` 至 `succeeded`，再用 `GET /v1/jobs/{job_id}/exports/{format}` 获取导出物。`md` 对应 `transcript.md`，`srt` 对应 `subtitles.srt`。本例只声明这组输入与导出物。原有媒体链接（`source.type=url`）和 TXT 导出仍可用。

## 访问边界

以下为配置 Bearer 令牌时的现状，见 [鉴权中间件](../backend/app.py) 和 [票据范围校验](../backend/services/resource_tickets.py)。未配置令牌时只允许回环监听。

- 公开探测仅有 `GET /v1/health`。其 `ready` 检查数据库和存储，无法确认转写模型可用。匿名请求可见队列长度和暂停状态，当前任务标识和类型仅对已认证调用方可见。
- 文件、任务、结果和导出与管理操作共用 Bearer 鉴权。队列暂停与恢复、模型管理、平台登录和凭证管理没有独立的管理员权限。查询参数 `api_token` 不能代替请求头。
- 已认证调用方可用 `POST /v1/resource-tickets` 申请单次票据，60 秒内可在无 Bearer 的请求中用 `resource_ticket` 访问指定路径和方法（GET 或 HEAD）。目前校验允许符合路径规则的 `/v1/` 读取请求，包括管理读取，未限制为文件和导出物。
- 拟议清单应要求业务鉴权，不开放匿名探测。若要排除票据读取，需另行收紧票据范围。本例不改变鉴权。

## 离线复验

在本仓库用锁定依赖执行。旧接口测试使用合成输入、假引擎和临时存储，无需真实模型或凭证。

```powershell
uv run --frozen pytest -q backend/tests/test_node_manifest.py backend/tests/test_openapi_snapshot.py backend/tests/test_v1_api.py backend/tests/test_v1_direct_source.py backend/tests/test_v1_errors_auth.py backend/tests/test_v1_queue.py
```

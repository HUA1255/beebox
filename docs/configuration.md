# BeeBox 配置与接口

[← 返回 README](../README.md) · [English](configuration.en.md)

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `BEEBOX_DATA_DIR` | 数据目录：数据库、上传、派生音频、导出与缓存 |
| `BEEBOX_API_TOKEN` | 管理员令牌，监听非回环地址时必填。已有令牌保留全部权限 |
| `BEEBOX_BUSINESS_TOKEN` | 可选的独立业务令牌。权限范围与迁移见[接口权限](access-control.md) |
| `BEEBOX_MODEL_STORAGE_ROOT` | 模型与框架缓存的存储根 |
| `BEEBOX_RETENTION_DAYS` | 结果保留天数，默认 30 |
| `BEEBOX_DOWNLOAD_PROXY` | 视频元数据、字幕、音轨和媒体直链下载使用的 HTTP(S) 代理，X 的 `t.co` 短链也经它展开；不配置则直连，代理地址不写入结果或日志 |
| `BEEBOX_MAX_UPLOAD_BYTES` | 上传文件和媒体直链的大小上限，默认 20 GiB |
| `BEEBOX_BILIBILI_CHANNEL` | B 站扫码通道，默认 `web`。改成 `tv` 并重启服务后，下次扫码生效，已有登录不变，TV 登录只检查有效性 |
| `BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER` | YouTube 免登录组件，默认 `bgutil-script`，也可选 `bgutil-http` 或 `off` |
| `BEEBOX_BGUTIL_SERVER_HOME` | 脚本模式下 bgutil 的 `server` 目录 |

更多配置示例见 `.env.example`，平台登录和下载组件的参数见 [Windows 部署说明](../deploy/windows/README.md)。服务**不会**自动读取 `.env`，启动前请把变量导出到环境中。

## 常用接口

| 接口 | 用途 |
| --- | --- |
| `GET /v1/health` | 在线、就绪、版本、GPU、队列、B 站登录状态、YouTube 免登录组件和 yt-dlp 版本 |
| `POST /v1/bilibili/login` · `GET /v1/bilibili/login` | 生成二维码 / 轮询扫码结果 |
| `POST /v1/admin/youtube-cookie` · `GET /v1/admin/youtube-cookie` | 上传并替换 YouTube 凭证 / 查询状态与最早到期时间，不回显内容 |
| `POST /v1/files` | 流式上传，返回文件 id 与元数据 |
| `POST /v1/jobs` | 以上传的文件、媒体链接或媒体直链为来源创建任务 |
| `GET /v1/jobs` · `GET /v1/jobs/{id}` | 任务列表 / 状态、阶段与进度 |
| `GET /v1/jobs/{id}/events` | 用 SSE 接收任务状态、阶段与进度的变化 |
| `POST /v1/jobs/{id}/cancel` | 取消排队或运行中的任务 |
| `POST /v1/jobs/{id}/retry` | 重试 `retryable=true` 的失败任务 |
| `GET /v1/jobs/{id}/result` | 结构化结果（全文、分段、段落、说话人、来源） |
| `GET /v1/jobs/{id}/exports/{fmt}` | 导出 `txt` / `md` / `srt` |
| `GET /v1/models` · `GET /v1/models/{model_id}` | 模型列表 / 单个模型的下载状态和缺失文件 |
| `POST /v1/models/{model_id}/download` | 下载指定模型 |
| `GET /v1/queue` | GPU 队列状态；`/pause`、`/resume` 控制队列 |
| `GET /v1/errors` | 全部错误码及含义、是否可重试 |

完整契约见 [`openapi.json`](../openapi.json)。修改路由或模型后重新生成并提交：

```powershell
uv run python scripts/export_openapi.py
```

## 测试

```powershell
uv run pytest backend/tests -q          # 默认测试：假引擎、假平台，不需要 GPU、模型或网络
cd console; npm ci; npm run build       # 改了控制台源码后重新构建并提交 console/dist
```

真实模型测试需要自行准备合法媒体并预先下载模型，不属于默认测试。PR 的改动全是 `.md` 文件或 `docs/` 下的文件时，CI 只检查版本一致性。其他 PR 和手动触发的 CI 会在 `windows-latest` 上跑完整检查。复现方法见 [docs/ci.md](ci.md)。

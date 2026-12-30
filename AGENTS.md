# BeeBox

BeeBox 是家里的语音 AI 服务：在 Windows 11 GPU 主机上原生运行，只通过 `/v1` 接口向调用方（Beer 的家里服务、脚本、agent、控制台）提供转写等语音能力，单用户自用。没有面向终端用户的工作台；转写稿产出后不再修改，LLM 类文本加工不在 BeeBox，由内容节点负责。定位与边界见 ADR-0008、ADR-0014。

**本文件是仓库唯一的 agent 规范入口。** `CLAUDE.md` 只引用本文件。不要再引入第二套规格文本或工具专属规范；约束以 ADR、契约测试和 GitHub issue 为准（见 ADR-0013）。

## 先读什么

1. 如果仓库根目录存在 `AGENTS.local.md`（本机私有说明，不提交），先读它 —— 它补充本机约束，但不能放宽本文件的隐私和推送规则。
2. 当前 GitHub issue 的 Acceptance criteria —— 本次改动的规格。
3. `GLOSSARY.md` —— 领域术语。写 issue、测试名与提交信息时使用其中定义的词，不要使用 `_Avoid_` 列出的同义词。
4. `docs/adr/` —— 与本区域相关的决策。文件头写着 `status: superseded by ADR-XXXX` 的已被取代，只看替代关系。
5. `docs/agents/issue-tracker.md`（issue 与依赖）、`docs/agents/triage-labels.md`（标签）、`docs/agents/domain.md`（如何消费术语表与 ADR）。

ADR 与 issue 冲突时先指出冲突，不要静默覆盖。

## Issue 与 triage

Issues 在 GitHub 的 `HUA1255/beebox`，用 `gh` 操作；父子关系用 sub-issue，依赖用原生 blocked-by。查询依赖（`issue_dependencies_summary`）、批量读取或写入 issue 前先读 `docs/agents/issue-tracker.md` 里的命令。

triage 标签只有五个，标签字符串与角色同名：`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`。含义见 `docs/agents/triage-labels.md`。

```powershell
gh issue view 31 --json number,title,body,labels,comments
gh issue list --state open --json number,title,labels
gh issue comment 31 --body "验证结果：..."
gh issue edit 31 --add-label "ready-for-human"
```

只在 `HUA1255/beebox` 建 issue。可以把自己的功能分支推到 GitHub 并开草稿 PR（分支名最好带 issue 编号）。

本次任务已获用户授权时，可将自己提交的 PR 标记为就绪。对同一提交完成规范审查（Standards）和需求审查（Spec），修复问题并通过相关回归、隐私检查及所有必需的 CI 后，可自动合并到目标分支，无需再次询问。合并前核对提交和分支保护要求，不绕过检查。合并后核对远端版本。合并不代表已部署或已验收。

对于已授权任务，逐项核对验收条件、合并版本和验证结果。涉及服务对外行为或接口变更时，先在实际部署环境用真实输入按调用顺序验收。仅在所有适用验收项均通过且脱敏证据已回填到对应工单并核对后，才可自动关闭该工单，无需再次询问。未获授权、验收未通过或证据不全时保持开放，不用 PR 自动关单跳过验收。

推 main、强推、删远程分支、推 tag 和发版仍须先问用户。

## 部署后验收

改了服务对外行为或接口的 issue，关闭前要做部署后验收：

1. 把改动部署到线上服务（`C:\BeeBox`）。开发实例（`17495`）上跑通不算。
2. 用真实输入，按调用方的顺序调用线上接口。例如转写：`POST /v1/files` 上传，`POST /v1/jobs` 提交，轮询 `GET /v1/jobs/{id}` 到完成，再取 `exports/md`、`exports/srt` 和 `result`；链接和媒体直链任务同样从提交走到导出。确认每一步成功、结果对。
3. 把每一步的结果贴进 issue 的评论（不写真实链接和内容，见下一节），再按上一节的授权和验收规则处理关单。

只跑通测试、只在开发实例里实测，都不算验收。只改文档、注释、CI 的 issue 不需要部署后验收。

## 公开仓库与隐私

本仓库是公开的。代码、提交信息、作者邮箱、分支名、tag、issue、PR、评论、审查意见和 CI 日志都对外可见，可能被搜索引擎和镜像站收录；删除不等于撤回。写 issue、PR、评论和提交信息前先自查。

- 不写本机绝对路径（用户目录、盘符、worktree 路径）。用 `<repo>`、`<ModelRoot>`、`<media>` 这类占位符；文档里的默认安装路径 `C:\BeeBox`、`C:\BeeBoxDev` 可以写。
- 不写计算机名、Windows 用户名、局域网 IP、Tailscale 地址和 SSH 登录信息。
- 不写真实录音的文件名、转写内容、任务 id 和文件 id。用私人录音或私人媒体跑出的真实测试结果不提交（`backend/real_tests/results/` 里已有的公开素材结果可以保留）；issue 和 PR 只写汇总数字（时长、耗时、字数、显存、通过与否）。
- 不写 token、cookie、SESSDATA 等凭证的值、哈希或片段，也不写真实邮箱和手机号。
- 不写私有开发仓库的名称、链接、issue 编号和内部细节；需要提及时说“调用方”或“开发仓库”。
- 提交作者邮箱使用 GitHub 提供的 noreply 地址，不要用真实邮箱。
- 不要把任何本机注册为本仓库的 self-hosted runner；外部贡献者的 PR 先审查代码，再在本机运行。
- 拿不准的内容先问维护者，不要先发。push protection 拦截时不要绕过。

旧 issue 编号：代码和文档里已有的 `#N` 指私有开发仓库的历史编号，公开仓库里点不开；新写的 `#N` 指公开仓库。引用旧编号时写“开发仓库 #64（见 docs/history.md）”，不要只写裸的 `#64`，也不要贴私有仓库链接。已有的旧注释不用改。

## 开发命令（PowerShell）

在仓库根目录执行：

```powershell
# 分支与工作树状态
git status --short --branch
git log --oneline -10

# 后端测试（先用 uv sync --frozen 按 uv.lock 准备 .venv）
uv run pytest backend/tests -q

# 单个测试文件
uv run pytest backend/tests/test_api.py -q

# 部署脚本安全检查（不需要管理员，也不会改动机器）
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 -DryRun

# 部署脚本守卫测试（路径守卫、原生命令 stderr、队列恢复；与 CI 同款，不需要管理员/GPU/网络）
powershell -ExecutionPolicy Bypass -File .\deploy\windows\test-dev-scripts.ps1

# 开发实例（与线上实例隔离，从同一 checkout 运行；详见下节）
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action Start
```

- 依赖由 uv 锁定：根目录 `pyproject.toml` + `uv.lock`，Python 3.12。用 `uv sync --frozen` 安装，不要用系统 Python 3.11/3.13。
- 已删除的形态不要再引用：Docker / compose、npm 脚本、React 工作台、桌面端。
- 改代码前先 `git status --short --branch`，不要覆盖工作树里已有的修改。
- 不要为了让改动通过而削弱、跳过或删除测试。
- 提交用 Conventional Commits（`feat:` / `fix:` / `chore:` / `docs:` / `test:` / `refactor:`），正文写 `refs #<issue>`。

## 开发实例与线上实例

同一台 Windows 机器上，开发实例与线上实例必须隔离：独立根目录、端口、数据目录与 token；模型目录只读共用，不复制、不写入。开发与测试不得写线上数据，也不得占用线上 GPU 队列。默认测试只使用假引擎与假平台：`uv run pytest backend/tests -q`，不需要 GPU、模型或网络。

开发实例从当前 checkout 运行，端口 `17495`，默认根目录 `C:\BeeBoxDev`（数据、日志、token、模型缓存各自独立；线上模型目录 `C:\BeeBox\models` 只读共用）：

```powershell
# 先按 uv.lock 准备解释器（首次）
uv sync --frozen

# 启动 / 状态 / 停止（普通终端；不操作线上服务）
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action Start
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action Status
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action Stop

# 隔离检查：路径守卫、token 分离、共享模型不可写；失败时退出码非 0
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action VerifyIsolation

# 只打印计划（不建目录、不写文件、不启动进程）
powershell -ExecutionPolicy Bypass -File .\deploy\windows\dev-instance.ps1 -Action Start -DryRun
```

- 共享模型目录对当前用户可写时 Start 会拒绝启动；在管理员终端执行一次 `-Action ProtectModels`：原始 ACL 先备份到 `<DevRoot>\secrets\model-acl-backup.txt`，当前用户被授予只读（RX），SYSTEM/Administrators 保持全权，因此线上服务（LocalSystem）不受影响。`-Action UnprotectModels` 从备份恢复。`Start` 与 `VerifyIsolation` 的写探针要在普通终端运行：提权会话里的拒绝，以及 `ProtectModels` 收尾的 `still writable`，都是提权令牌下的预期结果；原因与验证方法见 `deploy/windows/README.md` 的开发实例小节（#8）。
- 应用在 `BEEBOX_DEV_INSTANCE=1` 时拒绝任何落在 `BEEBOX_PROD_ROOT` 内的可写路径（数据、日志、上传、派生音频、模型缓存），并拒绝模型下载/删除/清理（`409 MODEL_STORAGE_READ_ONLY`），只允许读取共享模型。不要绕过或删除这些守卫。
- 需要真实模型时，先确保开发实例已启动，再运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\run-real-tests.ps1 -MediaDir <真实媒体目录>
```

  脚本会暂停线上队列、等待当前任务结束、在开发实例环境运行 `backend/real_tests`，并在 `finally` 中恢复线上队列（测试失败、异常、Ctrl-C 都会恢复）；原本已暂停的队列保持暂停。机器重启或强杀导致未恢复时用 `-ResumeOnly`。不要绕过脚本直接跑真实测试，也不要删除共享模型。具体参数见 `deploy/windows/README.md`。

## Windows 安装、服务与外部工具

线上实例是 Windows 原生服务，由 WinSW 托管；首次安装与重装在管理员 PowerShell 中执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1 -ModelRoot <现有模型存储根>
```

- 默认根目录 `C:\BeeBox`，子目录 `app`、`venv`、`models`、`data`、`secrets`、`logs`、`tools`。参数与故障排查见 `deploy/windows/README.md`。
- 安装脚本按 `uv.lock` 建立 `venv`，在 `secrets\settings.env` 生成随机 Bearer token（已有则保留），并用 WinSW 注册自动启动的 `BeeBox` 服务；不要提交 `settings.env` 或 `secrets` 下的 XML。
- 模型只复用、不下载：`-ModelRoot` 指向现有模型存储根（权重在 `<ModelRoot>\models`），安装脚本不会调用任何下载接口。
- 外部工具固定在 `tools`：`tools\ffmpeg\bin\ffmpeg.exe`、`tools\ffmpeg\bin\ffprobe.exe`、`tools\deno\deno.exe`；对应 `BEEBOX_FFMPEG_PATH`、`BEEBOX_FFPROBE_PATH`、`BEEBOX_DENO_PATH` 由安装脚本写入。不要依赖 winget 的版本化路径；应用解析顺序为手动路径 → 环境变量 → 固定工具目录 → `PATH`。
- YouTube 默认免登录：`uv.lock` 锁定 `bgutil-ytdlp-pot-provider==2.0.2`（GPL-3.0，与项目许可证一致）生成 PO token，默认使用脚本模式，由 `BEEBOX_DENO_PATH` 的 Deno（2.4.3+）运行 `<root>\tools\bgutil-ytdlp-pot-provider\server`（`BEEBOX_BGUTIL_SERVER_HOME` 可覆盖）。不需要 Docker 或额外 Windows 服务；`BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER=bgutil-http` 仅作为常驻 HTTP 服务的备选。
- 年龄限制视频的 YouTube cookie 通过 `POST /v1/admin/youtube-cookie` 上传，写入 `<root>\secrets\youtube-cookies.txt`（`BEEBOX_YOUTUBE_COOKIE_FILE` 可覆盖）。cookie 只写不读：接口不回显、不写数据库、不进日志；没有可用 cookie 时任务报 `VIDEO_LOGIN_REQUIRED`，上传后重试即可。
- 日志为 UTF-8 并按大小轮转：服务进程写 `BEEBOX_LOG_DIR`（默认 `<root>\logs`）下的 `beebox-server.log` / `beebox-worker.log`。开发实例未设置时写 `<BEEBOX_DATA_DIR>\logs`。
- agent 不要注册、启动、停止或卸载 Windows 服务；服务操作由维护者在提升权限的终端完成。`install.ps1 -DryRun` 只打印步骤，可以在普通终端运行。

# BeeBox configuration and API

[← Back to README](../README.en.md) · [中文](configuration.md)

## Environment variables

| Variable | Purpose |
| --- | --- |
| `BEEBOX_DATA_DIR` | Data directory: database, uploads, derived audio, exports, and caches |
| `BEEBOX_API_TOKEN` | Administrator token, required on non-loopback addresses. Existing tokens retain full access |
| `BEEBOX_BUSINESS_TOKEN` | Optional separate token for ordinary clients. See [permissions and migration](access-control.md) |
| `BEEBOX_MODEL_STORAGE_ROOT` | Storage root for models and framework caches |
| `BEEBOX_RETENTION_DAYS` | Days to keep results, default 30 |
| `BEEBOX_DOWNLOAD_PROXY` | HTTP(S) proxy for video metadata, subtitle, audio, and direct media downloads, also used to expand X `t.co` short links; direct connection when unset, and the proxy address never appears in results or logs |
| `BEEBOX_MAX_UPLOAD_BYTES` | Size limit for uploads and direct media URLs, 20 GiB by default |
| `BEEBOX_BILIBILI_CHANNEL` | QR login channel, default `web`. Switching to `tv` and restarting the service affects the next scan and leaves existing sessions unchanged. TV logins only get validity checks |
| `BEEBOX_YOUTUBE_PO_TOKEN_PROVIDER` | YouTube PO token provider, default `bgutil-script`. Other options are `bgutil-http` and `off` |
| `BEEBOX_BGUTIL_SERVER_HOME` | The bgutil `server` directory in script mode |

See `.env.example` for more examples and the [Windows deployment guide](../deploy/windows/README.md) for sign-in and download settings. The service does **not** read `.env` automatically; export the variables into the environment before starting it.

## Common endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /v1/health` | Online, ready, version, GPU, queue, Bilibili login status, YouTube provider diagnostics, and yt-dlp version |
| `POST /v1/bilibili/login` · `GET /v1/bilibili/login` | Generate a QR code / poll for the sign-in result |
| `POST /v1/admin/youtube-cookie` · `GET /v1/admin/youtube-cookie` | Replace the cookie file / check status and earliest expiry without returning the contents |
| `POST /v1/files` | Streaming upload; returns a file id and metadata |
| `POST /v1/jobs` | Create a job from an uploaded file, a media link, or a direct media URL |
| `GET /v1/jobs` · `GET /v1/jobs/{id}` | Job list / status, stage, and progress |
| `GET /v1/jobs/{id}/events` | Stream changes to job status, stage, and progress over SSE |
| `POST /v1/jobs/{id}/cancel` | Cancel a queued or running job |
| `POST /v1/jobs/{id}/retry` | Retry a failed job with `retryable=true` |
| `GET /v1/jobs/{id}/result` | Structured result (full text, segments, paragraphs, speakers, source) |
| `GET /v1/jobs/{id}/exports/{fmt}` | Export `txt` / `md` / `srt` |
| `GET /v1/models` · `GET /v1/models/{model_id}` | Model list / download status and missing files for one model |
| `POST /v1/models/{model_id}/download` | Download a model |
| `GET /v1/queue` | GPU queue status; `/pause` and `/resume` control it |
| `GET /v1/errors` | Every error code with its meaning and whether it is retryable |

The full contract is in [`openapi.json`](../openapi.json). After changing routes or models, regenerate and commit it:

```powershell
uv run python scripts/export_openapi.py
```

## Tests

```powershell
uv run pytest backend/tests -q          # default tests: fake engine and platforms, no GPU, models, or network
cd console; npm ci; npm run build       # after changing console source, rebuild and commit console/dist
```

Real-model tests require your own lawfully obtained media and pre-downloaded models, and are not part of the default suite. CI checks just the version numbers for PRs limited to `.md` files and files under `docs/`. Other PRs and manual runs use the full suite on `windows-latest`. See [docs/ci.md](ci.md) for local instructions.

# AI optimization and video preflight stability verification

Date: 2026-09-01
Branch: `codex/deepseek-api-compatibility`

## Implementation commits

- `a069d8c` — classify incomplete optimization responses safely.
- `9cc9863` — preserve complete chunks and save only a valid three-part result.
- `88dd476` — add external-process deadlines and bounded yt-dlp metadata retries.
- `56e4697` — reuse complete imported metadata and recover stalled tasks as failures.

## AI optimization evidence

- Chat response tests cover `finish_reason=length`, content filtering, empty final content, reasoning without a final answer, and textual content-part arrays.
- Default ASR chunk budget is 12,000 characters; tests prove every source segment appears exactly once and remains in order.
- Chunk failures include the exact `第 N/M 块` phase; global-summary failures include `全局内容总结`.
- All chunk results remain temporary until summary, chapters, and readable article validate together.
- A failed chunk, failed global summary, or invalid final structure leaves the previous optimized transcript unchanged.
- Errors do not expose API keys, prompts, transcripts, provider output, or reasoning content.

## Video preflight evidence

- `ProcessRunner` has a monotonic wall-clock deadline and terminates the process tree on timeout.
- Cancellation remains distinct and wins before timeout when both conditions are observed.
- Metadata yt-dlp uses a 15-second socket timeout, two network retries, two extractor retries, and a 90-second total process deadline.
- Timeout maps to `获取视频信息超时，请检查网络、登录状态或 Cookie 后重试`.
- Complete imported title, author, cover, duration, platform ID, and URL bypass the duplicate metadata-only call; incomplete records keep the normal resolver path.
- On startup, orphaned `PROCESSING` tasks become `FAILED` with `上次处理被异常中断，请重试`; no automatic retry is performed.

## Automated verification

- Runtime PowerShell suites: all passed.
- Backend: 410 tests passed.
- Ruff: all checks passed.
- Frontend: 71 tests passed; production Vite build passed.
- Desktop: 30 tests passed; TypeScript typecheck and build passed.
- Focused timeout/platform suite: 40 tests passed.
- Focused pipeline/recovery suite: 32 tests passed.
- Packaged desktop smoke test passed and confirmed backend, frontend, ffmpeg, ffprobe, yt-dlp, browser, and component manifest.
- Packaged privacy scan found no `.env`, cookie, secret, application database, WAV, MP4, or model binary files.

## Installer

- Path: `E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix2-x64.exe`
- Size: 376,400,626 bytes
- SHA-256: `A5598B2D1A78F03B0EACAE3F97E70B85B085A3E936F3D39C106A4F067EAC1C59`
- Electron: local unpacked 43.4.1 distribution, used to avoid the electron-builder online download timeout.

## Release status

This remains a local manual-test build. Do not merge to `main`, push, or publish until the owner tests both regeneration and formerly stalled video tasks and explicitly approves integration.

# Task Pipeline and Transcript Workbench Design

## Goal

Connect the existing local task executor, platform adapters, media layer, ASR
service, and subtitle-ASR fusion service into one real background pipeline. Add
the right-side transcript workspace for platform subtitles, complete-audio ASR,
the fused raw transcript, and a manually editable optimized transcript.

This batch must remain useful before local inference is installed. When the
local ASR runtime or model is unavailable, starting a task fails immediately
with an actionable Chinese message before any platform metadata request, media
download, subtitle request, FFmpeg process, or server upload occurs.

## Confirmed Product Decisions

- Use a staged local pipeline rather than one monolithic handler or separate
  queue jobs for every stage.
- Local ASR readiness is the first pipeline gate.
- Missing local ASR fails the task without downloading media. The failed task
  remains individually retryable.
- Connect all four transcript views in this batch.
- Platform subtitles, ASR output, and fused raw text are read-only.
- The optimized transcript can be copied from the fused transcript, edited,
  and saved manually without an LLM.
- Default execution remains local. This batch does not enable remote ASR,
  remote LLM, automatic API fallback, or any upload.
- No Whisper model, CUDA Python component, Ollama model, Playwright browser,
  or other large dependency is installed by this batch.

## Scope

### Included

- Runtime readiness reporting for the exact local pipeline dependencies.
- Lazy assembly of real platform/media/local-ASR/fusion collaborators.
- A deterministic pipeline coordinator with stages, progress, cooperative
  pause/cancel checkpoints, cache reuse, and isolated failures.
- Concrete yt-dlp metadata resolution and bounded subtitle retrieval needed by
  the platform adapters.
- Platform subtitle persistence with timestamps and source metadata.
- A lazy faster-whisper backend that only opens an explicitly configured model
  directory under `.runtime/models/whisper`; it must never pass a public model
  name that could trigger an implicit download.
- FastAPI task commands backed by `LocalTaskExecutor` instead of direct status
  mutation.
- Transcript detail and optimized-text save APIs.
- Four transcript tabs, conflict highlighting, manual optimized-text editing,
  and polling while work is active.
- Automated tests using fakes and local fixtures, plus honest documentation of
  what has and has not been verified.

### Excluded

- Installing or downloading faster-whisper, CTranslate2, CUDA libraries, or a
  Whisper model.
- Real GPU inference or end-to-end real-video transcription verification.
- Remote ASR/LLM configuration and upload approval UI.
- Automatic LLM transcript optimization.
- Export generation, conflict resolution editing, settings UI, and favorites
  import.
- Docker, WSL, cloud deployment, paid APIs, and background model downloads.

## Architecture

### 1. Runtime Readiness

Add a small readiness component that returns structured issues rather than
constructing heavy services at application startup. The local app must still
start when inference is unavailable.

For local mode, readiness checks in this order:

1. The project runtime root is on E drive and all managed paths remain inside
   `.runtime`.
2. The `faster_whisper` package can be located in the project environment.
3. The selected model directory exists below
   `.runtime/models/whisper/<profile>` and contains the files required to load
   a local CTranslate2 model.
4. The project yt-dlp executable exists.
5. Configured FFmpeg and FFprobe executables exist.

The task pipeline calls this gate before resolving platform metadata or
creating downloader/ASR objects. The first user-facing error is Chinese and
actionable, for example: `本地语音识别尚未安装，未下载视频；安装后可重试任务`.
Readiness checks never install, download, or import a model.

### 2. Dependency Assembly

FastAPI owns a lightweight application service container for the database,
task repository, task executor, transcript query service, and lazy pipeline
factory. `create_app()` continues to support dependency injection so API tests
can use deterministic fakes and never access a platform or spawn a real
process.

Only after readiness succeeds does the pipeline factory assemble:

- a process-based yt-dlp metadata resolver;
- a bounded HTTP subtitle fetcher;
- the correct `BilibiliAdapter` or `DouyinAdapter` through the existing
  platform registry;
- `MediaCache`, `YtDlpDownloader`, and `FfmpegProcessor`;
- `FasterWhisperBackend`, `LocalASREngine`, and `ASRService`;
- `FusionEngine`, `FusionRepository`, and `FusionService`.

Platform adapters remain unaware of task, media, ASR, and fusion modules.
Pipeline orchestration depends on their public protocols only.

### 3. Concrete Platform Inputs

The yt-dlp metadata resolver invokes the project-local executable with JSON
output and no media download. It uses the project-local yt-dlp cache and maps
exit failures through the existing platform error types without exposing
cookies, command lines containing secrets, or raw resolver payloads.

The subtitle fetcher accepts only the subtitle URL produced by the trusted
metadata result, applies the same public-address and redirect protections as
short links, limits redirects and response size, and uses a finite timeout.
It does not store authentication data in logs.

Platform subtitle persistence appends one normalized capture for the video in
one transaction. It stores language, source kind, start/end milliseconds,
text, and confidence. No-subtitle is a valid result and appends an explicit
`none` capture with zero segments. Because fusion reads the newest capture,
this prevents a retry from silently reusing stale subtitles while preserving
older captures for traceability. ASR still runs in the full pipeline.

### 4. Pipeline Coordinator

Create a `TranscriptionPipeline` callable compatible with `TaskHandler`. It
loads the task and video, runs the readiness gate, and executes these stages:

| Stage | Progress | Result |
| --- | ---: | --- |
| `preflight` | 0.02 | All local dependencies are ready |
| `metadata` | 0.08 | Full `VideoDescriptor` and updated video metadata |
| `subtitles` | 0.18 | Platform subtitle source saved, or valid no-subtitle result |
| `download` | 0.38 | Complete cached media artifact |
| `extract_audio` | 0.55 | Valid 16 kHz mono PCM WAV artifact |
| `asr` | 0.82 | Full-audio ASR segments and transcript saved |
| `merge` | 0.96 | Fused segments, conflicts, and raw fused text saved |

The executor marks success and progress `1.0` only after the handler returns.
The pipeline records video/audio artifact paths only after cache validation.
Every path stored in the database must resolve inside `.runtime`.

Re-running a task is intentionally idempotent:

- metadata and subtitles may be refreshed;
- complete media and audio cache entries are reused;
- ASR and fusion repositories atomically replace only their owned outputs;
- an interrupted or failed write preserves the last complete result.

### 5. Pause, Cancel, Retry, and Restart

`TaskContext` gains a read-only interruption callback suitable for
`ProcessRunner`, media cache locks, ASR, and fusion. Pause and cancel requests
can stop a cooperative subprocess or inference boundary. The pipeline then
returns control to the existing checkpoint logic, which performs the correct
state transition.

Checkpoints occur before and after each stage and before every database
replacement. Pause is not promised at an arbitrary GPU instruction; it takes
effect at the nearest cooperative boundary. Cancelled tasks never proceed to a
later stage.

API commands delegate to `LocalTaskExecutor`:

- waiting task `start` calls `submit`;
- paused task `start` calls `resume`;
- processing task pause/cancel sets cooperative flags;
- failed task retry calls `retry` and reschedules it;
- invalid transitions return HTTP 409;
- a single handler failure is converted to a failed task and does not block
  other workers.

Application shutdown stops accepting new work and waits for active local
workers. On restart, the existing recovery rule returns abandoned processing
tasks to waiting; it does not start them without a user command.

## Transcript Data API

### Detail Read

`GET /api/tasks/{task_id}/transcript` returns one aggregate payload:

- task and video identity;
- latest platform subtitle source and ordered segments;
- ordered ASR segments and full ASR text;
- ordered fused segments, full fused text, and conflicts;
- optimized text;
- language and non-secret model/fusion metadata;
- explicit availability state for each tab.

Missing task returns 404. A valid task without transcript content returns 200
with empty arrays, null text, and a specific Chinese empty-state message. It is
not treated as an operational failure.

Conflict records expose both candidates, time bounds, reason, and status. This
batch does not add conflict resolution writes and never fills `selected_text`
automatically.

### Optimized Text Write

`PUT /api/tasks/{task_id}/transcript/optimized` accepts a JSON object with a
single `text` string. The backend:

- requires an existing video/task;
- trims only outer whitespace and preserves the user's internal formatting;
- rejects text longer than 2,000,000 Unicode characters;
- creates the video's transcript row if necessary;
- updates only `optimized_text` in one transaction;
- never modifies subtitles, ASR rows, fused rows, conflicts, or model metadata.

An empty string clears the manual optimized transcript. “Copy from fused” is a
front-end editing action and is saved only when the user presses Save.

## Frontend Experience

The existing three-column workbench remains the first screen.

- Task commands reflect real asynchronous scheduling.
- The task list and selected detail poll while any task is processing and stop
  polling when no visible work is active or the component unmounts. The normal
  polling interval is two seconds.
- Polling never overlaps an in-flight refresh and does not erase a more useful
  mutation error.
- The right panel contains tabs for `平台字幕`, `ASR 结果`, `融合原始稿`, and
  `优化稿`.
- Timestamped source views render stable rows. Confidence is shown only when
  present.
- Fused conflicts use a high-contrast warning treatment and show both
  candidates without selecting one.
- Each tab has an explicit empty state such as `尚未完成完整音频识别`.
- The optimized tab uses a text editor with Copy from fused, Save, dirty,
  saving, saved, and error states. Navigation does not silently discard an
  unsaved edit; the user receives an in-app confirmation choice.
- The UI never claims a transcript was generated by an LLM in this batch.

## Error Handling and Security

- Domain errors are translated once at the API/task boundary into concise
  Chinese messages. Raw command arguments, stack traces, cookies, API keys,
  and SQL parameters are never returned to the client or saved as task errors.
- Resolver, subtitle HTTP, yt-dlp, FFmpeg, ASR, and persistence failures retain
  distinct user-facing stage context.
- Media is not requested until local readiness passes.
- Remote engines and fallback remain disabled even if environment variables
  contain a base URL or key.
- The faster-whisper adapter uses an explicit project-local model path and
  offline/local-files-only behavior. Missing files fail; they never trigger a
  network download.
- All generated media, caches, models, temporary files, databases, and exports
  remain under the E-drive project runtime. Existing externally configured
  FFmpeg executables may be read from another non-C drive, but generated output
  still remains in `.runtime`.

## Testing Strategy

Implementation follows test-first development.

### Pure and Service Tests

- readiness ordering and no-side-effect behavior;
- missing local ASR prevents every metadata, subtitle, downloader, and process
  collaborator call;
- pipeline stage order, progress, cache reuse, and exact failure stage;
- pause/cancel at stage and external-process boundaries;
- retry and per-task failure isolation;
- subtitle normalization and atomic replacement;
- explicit local model path and no implicit faster-whisper download;
- transcript aggregate mapping, empty states, conflict candidates, and manual
  optimized-text isolation.

### API Tests

- start, resume, pause, cancel, retry, and batch commands call the executor;
- background failure becomes a readable failed task;
- transcript detail returns all four views and 404/empty cases correctly;
- optimized-text save validates input and changes no source content;
- test application shutdown closes its executor without leaked worker threads.

### Frontend Tests

- live task polling and cleanup;
- four-tab loading, empty, error, timestamp, confidence, and conflict states;
- optimized copy/edit/save/clear and unsaved-change confirmation;
- mutation errors remain visible after refresh;
- controls remain stable and do not claim success before the backend reports it.

### Full Verification

Run runtime storage tests, all backend tests, Ruff, all Vitest tests, and the
Vite production build. Use only fakes, fixed platform fixtures, generated tiny
media, and the existing FFmpeg integration fixture. Do not install a model or
claim real ASR/video completion. Manual browser verification covers task error
clarity, polling, tabs, conflict rendering from seeded local data, and manual
optimized-text editing.

## Acceptance Criteria

1. Task commands schedule the existing local executor rather than merely
   changing status.
2. With local ASR unavailable, a task fails promptly with a Chinese explanation
   and no media/platform processing side effect.
3. With injected ready fakes, the full pipeline always runs complete-audio ASR
   before fusion and persists every stage in order.
4. Pause, cancel, retry, restart recovery, and failure isolation remain intact.
5. The transcript API returns platform, ASR, fused, conflict, and optimized
   content without altering source data.
6. The UI displays all four transcript tabs and highlights unresolved conflicts.
7. A user can manually copy, edit, save, and clear optimized text without an
   LLM.
8. No remote upload, implicit model download, C-drive large-file write, Docker,
   WSL, or paid API occurs.
9. Automated tests and browser checks pass, while documentation still states
   that real GPU ASR and real end-to-end video transcription are unverified.

# Resumable Download Stall Protection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recover inactive video downloads automatically, preserve pause/resume state, and continue successful tasks through audio extraction and ASR transcript generation.

**Architecture:** Extend the shared process runner with output activity tracking, then make the downloader perform up to three bounded yt-dlp attempts against the same partial artifact. Keep progress monotonic across Resume, reset it only for Retry, and checkpoint the download stage before blocking work.

**Tech Stack:** Python 3.11, subprocess/threading, yt-dlp, SQLAlchemy, pytest, Ruff, Electron packaging.

## Global Constraints

- Pause preserves partial download files and does not consume an automatic recovery attempt.
- Resume preserves progress and reuses metadata/partial files.
- Retry resets progress, stage, and error for a new attempt.
- Download socket timeout is 15 seconds; network and fragment retries are 3.
- Download inactivity timeout is 120 seconds; absolute timeout is two hours.
- At most two automatic restarts are allowed, for three attempts total.
- Success means media validation, audio extraction, ASR, and transcript pipeline continuation.
- No secrets, signed URLs, cookies, or raw provider stderr may appear in user errors.
- Do not merge or push before manual acceptance.

---

### Task 1: Process inactivity deadline

**Files:**
- Modify: `backend/app/media/process.py`
- Test: `backend/tests/media/test_process.py`

**Interfaces:**
- Produce: `ProcessInactivityError(stage: str, inactivity_seconds: float)`.
- Extend: `ProcessRunner.run(..., inactivity_timeout_seconds: float | None = None)`.

- [ ] Write tests using real child processes: a silent sleeper must raise `ProcessInactivityError`; a child printing and flushing every 50 ms must survive an inactivity limit shorter than its total run time; cancellation must still raise `ProcessCancelledError`.
- [ ] Run `python -m pytest backend/tests/media/test_process.py -k "inactivity" -q` and verify RED because the new interface is absent.
- [ ] Make `_BoundedTextBuffer` record monotonic activity on every append, validate positive inactivity limits, and stop the process tree only when both stdout and stderr have been inactive for the configured duration.
- [ ] Run the complete process test file and Ruff; expect all tests and lint to pass.
- [ ] Commit with `fix: detect inactive external processes`.

### Task 2: Bounded automatic download recovery

**Files:**
- Modify: `backend/app/media/downloader.py`
- Test: `backend/tests/media/test_downloader.py`

**Interfaces:**
- Consume: `ProcessRunner.run(timeout_seconds=7200, inactivity_timeout_seconds=120)`.
- Produce: up to three process attempts using the same target and partial files.

- [ ] Add fake-runner tests proving exact arguments include `--continue`, `--part`, `--newline`, `--progress`, `--socket-timeout 15`, `--retries 3`, and `--fragment-retries 3`.
- [ ] Add a test where attempts one and two raise `ProcessInactivityError` and attempt three creates a non-empty target; assert three calls and success. Add a three-failure test asserting `视频下载连续 3 次无数据，请检查网络、登录状态或 Cookie 后重试` without sensitive values.
- [ ] Run focused tests and verify RED because the downloader currently performs one unbounded attempt.
- [ ] Implement a three-attempt loop. Preserve `.part` files between attempts; do not retry `ProcessCancelledError`; pass the same cancellation callback and sensitive values to each call; convert only exhausted inactivity errors to `MediaDownloadError`.
- [ ] Validate the final target is a non-empty file before marking the cache complete.
- [ ] Run all downloader, cache, and process tests plus Ruff; expect green.
- [ ] Commit with `fix: recover inactive video downloads`.

### Task 3: Resume and Retry progress semantics

**Files:**
- Modify: `backend/app/tasks/repository.py`
- Modify: `backend/app/pipeline/service.py`
- Test: `backend/tests/tasks/test_repository.py`
- Test: `backend/tests/pipeline/test_service.py`

**Interfaces:**
- Resume: lower replayed checkpoints do not replace the highest progress/stage.
- Retry: progress becomes `0.0`, stage becomes `None`, error clears.

- [ ] Add repository tests: update a task to download/10%, pause and resume, then send preflight/2% and assert displayed download/10% remains; execute Retry and assert progress zero, stage/error cleared, retry count incremented.
- [ ] Add a pipeline test asserting `checkpoint("download", 0.10)` occurs immediately before downloader invocation and the eventual successful path reaches audio and ASR.
- [ ] Run focused tests and verify RED against current regressing progress and missing download checkpoint.
- [ ] Make `update_progress` ignore lower progress values within an attempt. Reset progress/current stage only in `TaskCommand.RETRY`. Add the download checkpoint before calling `components.downloader.download`.
- [ ] Run task, pipeline, executor, and state-machine tests plus Ruff; expect green.
- [ ] Commit with `fix: preserve download progress across resume`.

### Task 4: Full verification and installer

**Files:**
- Create: `docs/technical-reference/2026-09-02-video-download-resume-and-stall-protection/verification.md`
- Output: `.runtime/build/release/视频文字稿工作台-0.1.0-localfix3-x64.exe`

- [ ] Run `scripts/test.ps1`, desktop tests, typecheck, build, and packaged privacy/content checks; record exact counts.
- [ ] Build the backend and installer using the local Electron 43.4.1 distribution and the existing ffmpeg/ffprobe/yt-dlp tools.
- [ ] Copy the verified package to the exact `localfix3` filename and record byte size, timestamp, and SHA-256.
- [ ] Document focused inactivity recovery, Resume/Retry semantics, full regression evidence, and manual test steps without secrets or user data.
- [ ] Commit documentation with `docs: verify resumable download recovery`.
- [ ] Keep the feature branch/worktree for manual owner testing; do not merge `main`.

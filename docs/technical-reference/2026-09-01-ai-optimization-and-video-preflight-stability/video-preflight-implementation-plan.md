# Video Preflight Stability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent metadata resolution from remaining at 2% indefinitely while improving bounded recovery from temporary Bilibili/network failures.

**Architecture:** Add deadline support at the shared subprocess boundary, configure yt-dlp with bounded socket/extractor retries, map timeouts into safe platform errors, reuse complete imported metadata, and recover orphaned processing rows during desktop startup.

**Tech Stack:** Python 3.11, subprocess, threading, SQLAlchemy, FastAPI lifecycle, pytest, PowerShell packaged smoke tests.

## Global Constraints

- Metadata resolution has a 90-second total deadline.
- Timeout or cancellation must terminate the entire yt-dlp process tree.
- Retries are bounded and never continue indefinitely.
- Orphaned processing tasks fail on startup and are never automatically retried.
- Cookies, URLs containing secrets, tokens, and raw sensitive stderr remain redacted.
- Existing user tasks, media, transcripts, cookies, and API configuration must not be deleted.
- Changes remain local and must not be pushed to GitHub.

---

### Task 1: Shared subprocess deadline

**Files:**
- Modify: `backend/app/media/process.py`
- Test: `backend/tests/media/test_process.py`

**Interfaces:**
- Produces: `ProcessTimeoutError(ProcessExecutionError)` and `ProcessRunner.run(..., timeout_seconds: float | None = None)`.
- Consumers: metadata resolver and later external-process stages.

- [ ] **Step 1: Write failing deadline tests**

Run a real child Python process that sleeps beyond a short test deadline. Assert `ProcessTimeoutError`, elapsed time remains bounded, and the child is no longer running. Add a separate test proving cancellation remains prompt and is still reported as `ProcessCancelledError`.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/media/test_process.py -k "timeout or cancellation" -q
```

Expected: timeout test fails because `run` has no `timeout_seconds` parameter.

- [ ] **Step 3: Implement monotonic wall timeout**

Record `time.monotonic()` before polling. If the deadline expires, call the existing process-tree `_stop`, then raise `ProcessTimeoutError(stage, timeout_seconds)` with a safe message. Check cancellation before timeout so explicit user cancellation wins when both become true.

- [ ] **Step 4: Verify GREEN and lint**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/media/test_process.py -q
& .\.venv\Scripts\ruff.exe check backend/app/media/process.py backend/tests/media/test_process.py
```

Expected: all process tests pass and Ruff is clean.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/media/process.py backend/tests/media/test_process.py
git commit -m "fix: bound external process execution"
```

### Task 2: Bounded yt-dlp metadata resolution

**Files:**
- Modify: `backend/app/platforms/runtime.py`
- Modify: `backend/app/platforms/errors.py`
- Modify: `backend/app/platforms/payloads.py`
- Test: `backend/tests/platforms/test_runtime.py`
- Test: `backend/tests/platforms/test_payloads.py`

**Interfaces:**
- Consumes: `ProcessRunner.run(..., timeout_seconds=90.0)`.
- Produces: yt-dlp arguments `--socket-timeout 15`, `--retries 2`, `--extractor-retries 2` and a distinct timeout resolver failure.

- [ ] **Step 1: Write failing resolver tests**

Assert exact yt-dlp arguments include the bounded settings and runner receives `timeout_seconds=90.0`. Simulate `ProcessTimeoutError` and assert it maps to a timeout-specific `ResolverFailure`, then to the Chinese user-safe platform message without stderr, cookies, or URL leakage.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_runtime.py backend/tests/platforms/test_payloads.py -k "timeout or bounded" -q
```

Expected: tests fail because the resolver protocol and arguments do not yet support deadlines.

- [ ] **Step 3: Implement bounded resolver behavior**

Extend the resolver runner protocol with `timeout_seconds`. Pass the exact timeout/retry arguments and translate only `ProcessTimeoutError` into the new timeout category. Preserve existing login, verification, rate-limit, denied, and not-found classification.

- [ ] **Step 4: Verify GREEN**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_runtime.py backend/tests/platforms/test_payloads.py backend/tests/platforms/test_registry.py -q
```

Expected: all selected platform tests pass.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/platforms backend/tests/platforms/test_runtime.py backend/tests/platforms/test_payloads.py
git commit -m "fix: bound video metadata resolution"
```

### Task 3: Reuse complete imported metadata

**Files:**
- Modify: `backend/app/pipeline/repository.py`
- Modify: `backend/app/pipeline/service.py`
- Test: `backend/tests/pipeline/test_service.py`
- Test: `backend/tests/pipeline/test_repository.py`

**Interfaces:**
- Produces: a repository/view predicate indicating whether stored descriptor fields are complete enough to skip the duplicate metadata-only resolve.
- Preserves: media resolution and download behavior.

- [ ] **Step 1: Write failing reuse tests**

Create one task imported with normalized URL, platform ID, title, author, and cover and assert `resolve_video` is not called before download. Create a minimally imported URL-only task and assert `resolve_video` is still called. Verify both paths reach download with an equivalent `VideoDescriptor`.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/pipeline/test_service.py backend/tests/pipeline/test_repository.py -k "stored_metadata" -q
```

Expected: complete metadata test fails because the pipeline always calls `resolve_video`.

- [ ] **Step 3: Implement narrow reuse rule**

Build a `VideoDescriptor` from stored fields only when platform ID, normalized URL, non-placeholder title, author, and cover are present. Otherwise retain the current resolver call. Continue to use normal media resolution/download; do not reuse stale media URLs.

- [ ] **Step 4: Verify GREEN**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/pipeline -q
```

Expected: all pipeline tests pass.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/pipeline backend/tests/pipeline
git commit -m "fix: reuse imported video metadata"
```

### Task 4: Recover orphaned processing tasks

**Files:**
- Modify: `backend/app/tasks/repository.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/tasks/test_repository.py`
- Test: `backend/tests/tasks/test_app_recovery.py`

**Interfaces:**
- Produces: `TaskRepository.fail_orphaned_processing(message: str) -> int`.
- Consumes: application startup before `executor.start_all()`.

- [ ] **Step 1: Write failing recovery tests**

Persist processing, waiting, succeeded, and failed tasks. Call the recovery method and assert only processing tasks become failed with `上次处理被异常中断，请重试`, control flags are cleared, one fail event is recorded per recovered task, and the returned count is exact. Add application startup coverage proving recovery runs before waiting tasks start.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/tasks/test_repository.py backend/tests/tasks/test_app_recovery.py -k "orphan" -q
```

Expected: failures because the repository method does not exist.

- [ ] **Step 3: Implement transactional recovery**

In one database transaction, select `PROCESSING` tasks, set each to `FAILED`, set the exact safe error, clear pause/cancel flags, and append a fail event. Invoke it during startup before scheduling waiting work. Do not retry recovered tasks automatically.

- [ ] **Step 4: Verify GREEN**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/tasks/test_repository.py backend/tests/tasks/test_app_recovery.py -q
```

Expected: all selected task tests pass.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/tasks/repository.py backend/app/main.py backend/tests/tasks
git commit -m "fix: recover interrupted processing tasks"
```

### Task 5: Integrated verification and local installer

**Files:**
- Create: `docs/technical-reference/2026-09-01-ai-optimization-and-video-preflight-stability/verification.md`
- Output: `.runtime/build/release/视频文字稿工作台-0.1.0-localfix2-x64.exe`

- [ ] **Step 1: Run all project checks**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-desktop.ps1
```

Expected: runtime, backend, Ruff, frontend, desktop, build, packaged-content, and privacy checks all pass.

- [ ] **Step 2: Build using the local Electron distribution**

Build the frontend, desktop TypeScript, and PyInstaller backend, then invoke electron-builder with `--config.electronDist` pointing at `desktop/node_modules/electron/dist`. Ensure `packaging/tools` contains ffmpeg, ffprobe, and yt-dlp before packaging.

- [ ] **Step 3: Preserve a uniquely named installer**

Copy the verified generated installer to:

```text
.runtime/build/release/视频文字稿工作台-0.1.0-localfix2-x64.exe
```

Record exact size, timestamp, and SHA-256.

- [ ] **Step 4: Write verification evidence**

Record exact test counts, commands, commit IDs, installer hash, timeout behavior, startup recovery, optimization atomicity, and privacy scan. Do not include secrets, transcripts, cookies, or provider output.

- [ ] **Step 5: Commit documentation only**

```powershell
git add docs/technical-reference/2026-09-01-ai-optimization-and-video-preflight-stability/verification.md
git commit -m "docs: verify optimization and preflight stability"
```

Do not merge to `main` until the owner manually tests the new installer and explicitly approves the merge.

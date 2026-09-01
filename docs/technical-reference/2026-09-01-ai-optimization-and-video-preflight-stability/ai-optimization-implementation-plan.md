# AI Optimization Completeness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate all ASR content without truncation and save summary, chapters, and readable article only as one fully validated result.

**Architecture:** Keep provider response interpretation inside `OnlineOptimizationClient` and orchestration/atomicity inside `TranscriptOptimizationService`. Partition complete ASR segments into smaller chunks, classify provider completion failures safely, assemble all temporary results in memory, validate the final three-part result, then perform one repository save.

**Tech Stack:** Python 3.11, httpx, dataclasses, SQLAlchemy, pytest, Ruff.

## Global Constraints

- No ASR segment or source text may be deliberately removed.
- Every source segment must belong to exactly one chunk in source order.
- Summary, chapters, and readable article must all validate before saving.
- A failed regeneration must preserve the previously saved optimized transcript.
- Only one format-repair request is allowed per failed provider result.
- API keys, prompts, transcripts, and raw provider output must not appear in errors or logs.
- Changes remain local and must not be pushed to GitHub.

---

### Task 1: Provider completion diagnostics

**Files:**
- Modify: `backend/app/optimization/client.py`
- Test: `backend/tests/optimization/test_client.py`

**Interfaces:**
- Consumes: `OnlineOptimizationClient._chat_content(response: httpx.Response) -> str`
- Produces: safe `OptimizationError` categories for truncated, filtered, empty, and unsupported chat results.

- [ ] **Step 1: Write failing response-classification tests**

Add parameterized tests that construct successful HTTP responses with `finish_reason="length"`, `finish_reason="content_filter"`, empty `message.content`, and a content-part array containing one text part. Assert the first three raise exact safe messages and the content-part array returns its joined text. Assert provider body text and `top-secret-token` are absent from every exception.

- [ ] **Step 2: Verify RED**

Run:

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_client.py -k "finish_reason or content_parts" -q
```

Expected: failures because `_chat_content` currently accepts only string content and collapses every invalid shape into `文稿优化服务返回了无效结果`.

- [ ] **Step 3: Implement minimal safe classification**

Add a private helper that reads only `choices[0].finish_reason`, `message` field names, and content types. Return string content or concatenate textual content parts. Raise:

```text
文稿优化输出超过长度限制并被截断
文稿优化内容被服务商拒绝
文稿优化模型未返回最终正文
文稿优化服务返回了不支持的结果格式
```

Detect `reasoning_content` only to select the missing-final-answer message; never return or echo reasoning text.

- [ ] **Step 4: Verify GREEN and lint**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_client.py -q
& .\.venv\Scripts\ruff.exe check backend/app/optimization/client.py backend/tests/optimization/test_client.py
```

Expected: all optimization client tests pass and Ruff reports `All checks passed!`.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/optimization/client.py backend/tests/optimization/test_client.py
git commit -m "fix: diagnose incomplete optimization responses"
```

### Task 2: Complete smaller chunk partitioning

**Files:**
- Modify: `backend/app/optimization/service.py`
- Test: `backend/tests/optimization/test_service.py`

**Interfaces:**
- Consumes: `TimelineSegmentView` and `_split_segments(...)`
- Produces: complete ordered chunks using a 12,000-character default budget and phase-aware errors.

- [ ] **Step 1: Write failing completeness tests**

Create segments with unique marker text and boundaries that force multiple chunks. Flatten the returned chunks and assert:

```python
assert flattened == tuple(source_segments)
assert len(flattened) == len(set(segment.start_ms for segment in flattened))
```

Add a service test whose client fails on the second of three chunks and assert the message begins with `第 2/3 块：` and the repository still returns the old saved optimization.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_service.py -k "complete_partition or numbered_chunk_failure" -q
```

Expected: numbered failure test fails and the default budget expectation fails while the existing implementation uses 24,000 characters.

- [ ] **Step 3: Implement complete partitioning and phase errors**

Change the service default to `max_chunk_chars=12_000`. Preserve segment objects unchanged. Wrap each chunk generation failure as `OptimizationError(f"第 {index}/{total} 块：{error}")` without including prompts or source text. Keep all chunk results in memory and do not call `save_optimization` from inside the loop.

- [ ] **Step 4: Verify GREEN**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_service.py -q
```

Expected: all service tests pass.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/optimization/service.py backend/tests/optimization/test_service.py
git commit -m "fix: preserve complete optimization chunks"
```

### Task 3: Atomic three-part assembly

**Files:**
- Modify: `backend/app/optimization/service.py`
- Modify: `backend/app/optimization/types.py`
- Test: `backend/tests/optimization/test_service.py`
- Test: `backend/tests/optimization/test_client.py`

**Interfaces:**
- Consumes: validated per-chunk `OptimizationResult` values.
- Produces: one final `OptimizationResult` saved only after global summary and final validation succeed.

- [ ] **Step 1: Write failing atomicity tests**

Add tests for: a failed global-summary call preserves an existing result; an empty final summary prevents save; a missing readable article prevents save; invalid/overlapping final chapters prevent save; a fully valid multi-chunk result saves once. Use the real repository and compare the pre-existing persisted value before and after each failure.

- [ ] **Step 2: Verify RED**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_service.py -k "global_summary or atomic or three_part" -q
```

Expected: phase-specific error and final combined validation cases fail before implementation.

- [ ] **Step 3: Implement final validation and single save**

Wrap summary generation failures with `全局内容总结：`. Build the final article and chapter tuple, create one final `OptimizationResult`, call `validate_optimization(final_result)`, translate validation failures into a safe `OptimizationError("最终优化稿结构无效")`, and call `save_optimization` exactly once after validation.

- [ ] **Step 4: Verify GREEN and focused regression**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization backend/tests/transcripts/test_repository.py -q
& .\.venv\Scripts\ruff.exe check backend/app/optimization backend/tests/optimization
```

Expected: all selected tests pass and Ruff is clean.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/optimization/service.py backend/app/optimization/types.py backend/tests/optimization
git commit -m "fix: save optimization results atomically"
```

### Task 4: AI verification record

**Files:**
- Modify: `docs/technical-reference/2026-09-01-ai-optimization-and-video-preflight-stability/verification.md`

- [ ] **Step 1: Run the complete AI-focused suite**

```powershell
& .\.venv\Scripts\python.exe -m pytest backend/tests/optimization backend/tests/transcripts/test_repository.py backend/tests/test_health.py -q
& .\.venv\Scripts\ruff.exe check backend/app/optimization backend/tests/optimization
```

Expected: all tests pass with no lint errors.

- [ ] **Step 2: Record exact counts and behavioral evidence**

Document test counts, commands, commits, preservation of old results, and safe diagnostic categories. Do not record API keys, prompts, transcripts, or raw provider responses.

- [ ] **Step 3: Commit**

```powershell
git add docs/technical-reference/2026-09-01-ai-optimization-and-video-preflight-stability/verification.md
git commit -m "docs: record AI optimization verification"
```

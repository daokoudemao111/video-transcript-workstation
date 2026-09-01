# DeepSeek API Compatibility Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make OpenAI-compatible LLM connection tests and production optimization fall back from Responses to Chat Completions on compatibility failures, while exposing only sanitized actionable provider errors and producing a verified local installer.

**Architecture:** Add one focused compatibility module that owns fallback status codes, HTTP error classification, safe JSON error extraction, credential redaction, and length limits. Both the desktop connection-test endpoint and `OnlineOptimizationClient` consume that module so they cannot drift. Preserve existing response parsers and strict optimized-transcript validation.

**Tech Stack:** Python 3.11, FastAPI, HTTPX, pytest, Vue 3, Electron 43, PowerShell, PyInstaller, electron-builder.

## Global Constraints

- Never expose API keys, Authorization headers, bearer tokens, cookies, full request bodies, or full provider responses.
- Fall back from `/responses` to `/chat/completions` for HTTP 400, 404, or 405 only.
- Non-JSON, HTML, and oversized provider bodies must not be echoed.
- Do not change ASR, task pipelines, database schemas, or unrelated provider settings.
- Do not overwrite `E:/谷歌下载/video-transcript-workstation-0.1.0-x64.exe`.
- Local Git commits are allowed for rollback; no `git push`, GitHub Release update, or remote write is allowed.
- Use TDD: every production behavior change must be preceded by a focused test that fails for the expected reason.

---

## File Structure

- Create `backend/app/optimization/http_compat.py`: shared fallback and sanitized error policy.
- Modify `backend/app/optimization/client.py`: production optimization consumes shared policy.
- Modify `backend/app/main.py`: desktop connection test consumes shared policy.
- Modify `backend/tests/optimization/test_client.py`: production fallback and redaction regression tests.
- Modify `backend/tests/test_health.py`: desktop connection fallback and safe-error regression tests.
- Create `docs/technical-reference/2026-09-01-deepseek-api-compatibility/verification.md`: final evidence, hashes, and known limitations.

---

### Task 1: Shared OpenAI-Compatible HTTP Error Policy

**Files:**
- Create: `backend/app/optimization/http_compat.py`
- Test: `backend/tests/optimization/test_client.py`

**Interfaces:**
- Produces: `FALLBACK_STATUS_CODES: frozenset[int]`
- Produces: `should_fallback(status_code: int) -> bool`
- Produces: `provider_error_message(response: httpx.Response, api_key: str) -> str`
- Consumes: an HTTPX response and the exact API key used for the request.

- [ ] **Step 1: Add failing policy tests**

Add focused tests that import the wished-for API and prove the exact contract:

```python
def test_compatibility_statuses_fall_back() -> None:
    assert should_fallback(400) is True
    assert should_fallback(404) is True
    assert should_fallback(405) is True
    assert should_fallback(401) is False
    assert should_fallback(429) is False
    assert should_fallback(500) is False


def test_provider_error_keeps_safe_json_reason_and_redacts_credentials() -> None:
    secret = "sk-local-secret-value"
    response = httpx.Response(
        400,
        json={
            "error": {
                "type": "invalid_request_error",
                "code": "unsupported_parameter",
                "message": f"bad request Authorization: Bearer {secret}",
            }
        },
    )
    message = provider_error_message(response, secret)
    assert "HTTP 400" in message
    assert "unsupported_parameter" in message
    assert "invalid_request_error" in message
    assert secret not in message
    assert "Bearer" not in message


def test_provider_error_does_not_echo_html_or_oversized_text() -> None:
    response = httpx.Response(400, text="<html>proxy diagnostic secret dump</html>")
    assert provider_error_message(response, "secret") == "文稿优化模型不存在或配置无效（HTTP 400）"
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_client.py -k "compatibility_statuses or provider_error" -v
```

Expected: collection fails with `ModuleNotFoundError: app.optimization.http_compat`.

- [ ] **Step 3: Implement the minimal shared policy**

Create `http_compat.py` with:

```python
from __future__ import annotations

import re
from collections.abc import Mapping

import httpx

FALLBACK_STATUS_CODES = frozenset({400, 404, 405})
_MAX_DETAIL_LENGTH = 240
_SENSITIVE_PATTERNS = (
    re.compile(r"(?i)authorization\s*[:=]\s*bearer\s+\S+"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(api[_ -]?key|token|cookie)\s*[:=]\s*\S+"),
)


def should_fallback(status_code: int) -> bool:
    return status_code in FALLBACK_STATUS_CODES


def provider_error_message(response: httpx.Response, api_key: str) -> str:
    base = _status_message(response.status_code)
    detail = _safe_json_detail(response, api_key)
    suffix = f"：{detail}" if detail else ""
    return f"{base}（HTTP {response.status_code}）{suffix}"
```

Implement `_status_message` with the existing Chinese status categories. Implement `_safe_json_detail` so it accepts only a mapping, reads `error.type`, `error.code`, `error.message` or top-level `code`/`message`, converts scalar strings only, redacts the exact API key and sensitive patterns, normalizes whitespace, removes duplicates, and truncates the joined text to 240 characters. Return an empty string for non-JSON bodies.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the Step 2 command.

Expected: all selected tests pass.

- [ ] **Step 5: Run Ruff on the new module and test file**

Run:

```powershell
.\.venv\Scripts\ruff.exe check --no-cache backend/app/optimization/http_compat.py backend/tests/optimization/test_client.py
```

Expected: `All checks passed!`

- [ ] **Step 6: Commit locally**

```powershell
git add backend/app/optimization/http_compat.py backend/tests/optimization/test_client.py
git commit -m "fix: sanitize compatible LLM provider errors"
```

Do not push.

---

### Task 2: Production Optimization Fallback on HTTP 400

**Files:**
- Modify: `backend/app/optimization/client.py`
- Test: `backend/tests/optimization/test_client.py`

**Interfaces:**
- Consumes: `should_fallback(int)` and `provider_error_message(httpx.Response, str)` from Task 1.
- Preserves: `OnlineOptimizationClient.generate(prompt: str) -> OptimizationResult`.

- [ ] **Step 1: Add a failing production fallback test**

```python
def test_responses_400_falls_back_to_chat_completions() -> None:
    seen: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url).endswith("/responses"):
            return httpx.Response(
                400,
                json={"error": {"code": "unsupported_endpoint", "message": "use chat"}},
                request=request,
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": VALID_JSON}}]},
            request=request,
        )

    result = make_client(transport).generate("input")
    assert result.summary == "总结"
    assert seen == [
        "https://api.example/v1/responses",
        "https://api.example/v1/chat/completions",
    ]
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_client.py::test_responses_400_falls_back_to_chat_completions -v
```

Expected: FAIL because the current client raises before calling Chat Completions.

- [ ] **Step 3: Use the shared compatibility policy**

Replace the local status checks in `OnlineOptimizationClient.generate` and `_ensure_success`:

```python
from app.optimization.http_compat import provider_error_message, should_fallback

# In generate:
if should_fallback(response.status_code):
    response = self._post(...chat payload...)

# Change success validation to retain the configured secret only for redaction:
def _ensure_success(self, response: httpx.Response) -> None:
    if response.is_success:
        return
    raise OptimizationError(
        provider_error_message(response, self._config.api_key.get_secret_value())
    )
```

Keep existing endpoint paths, timeout, JSON request structures, and response parsers unchanged.

- [ ] **Step 4: Run the focused client suite**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/optimization/test_client.py -v
```

Expected: all optimization client tests pass, including existing 401/429/500 behavior assertions updated only where the message now includes HTTP status.

- [ ] **Step 5: Run Ruff**

Run:

```powershell
.\.venv\Scripts\ruff.exe check --no-cache backend/app/optimization backend/tests/optimization/test_client.py
```

Expected: `All checks passed!`

- [ ] **Step 6: Commit locally**

```powershell
git add backend/app/optimization/client.py backend/tests/optimization/test_client.py
git commit -m "fix: fall back for Responses compatibility errors"
```

Do not push.

---

### Task 3: Desktop Connection Test Uses the Same Policy

**Files:**
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_health.py`

**Interfaces:**
- Consumes: `should_fallback(int)` and `provider_error_message(httpx.Response, str)` from Task 1.
- Preserves: `POST /api/desktop/llm/test-connection` request and success response shapes.

- [ ] **Step 1: Add a failing desktop 400-fallback test**

```python
def test_desktop_llm_connection_falls_back_after_responses_400(tmp_path: Path) -> None:
    seen: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url).endswith("/responses"):
            return httpx.Response(400, json={"error": {"code": "unsupported_endpoint"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "好"}}]})

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )
    response = request(
        app,
        "POST",
        "/api/desktop/llm/test-connection",
        {"base_url": "https://api.example/v1", "model": "model", "api_key": "secret"},
    )
    assert response.status_code == 200
    assert seen == [
        "https://api.example/v1/responses",
        "https://api.example/v1/chat/completions",
    ]
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py -k "llm_connection_falls_back_after_responses_400" -v
```

Expected: FAIL with HTTP 502 and only one recorded request.

- [ ] **Step 3: Add failing safe-error tests**

Add one test where both endpoints return JSON errors containing `api_key`, `Authorization: Bearer`, and an error code. Assert the endpoint response contains the HTTP status and safe code but none of the credentials. Add one non-JSON HTML case asserting no HTML content is returned.

- [ ] **Step 4: Run safe-error tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py -k "llm_connection and (safe_error or hides_non_json)" -v
```

Expected: FAIL because the current endpoint discards the provider reason and does not fall back on 400.

- [ ] **Step 5: Replace duplicated endpoint policy**

In `backend/app/main.py`:

```python
from app.optimization.http_compat import provider_error_message, should_fallback

# After /responses:
if should_fallback(response.status_code):
    response = client.post(...existing chat payload...)

if response.is_success:
    return {"ok": True, "text": f"测试连接成功，模型 {payload.model} 可用"}
raise HTTPException(
    status_code=502,
    detail=provider_error_message(response, payload.api_key.get_secret_value()),
)
```

Delete the endpoint's duplicated status-to-message branch. Keep the 30-second timeout and transport exception behavior unchanged.

- [ ] **Step 6: Run focused backend tests and Ruff**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py backend/tests/optimization/test_client.py -v
.\.venv\Scripts\ruff.exe check --no-cache backend
```

Expected: all selected tests pass and Ruff reports no errors.

- [ ] **Step 7: Commit locally**

```powershell
git add backend/app/main.py backend/tests/test_health.py
git commit -m "fix: diagnose desktop LLM connection failures"
```

Do not push.

---

### Task 4: Full Verification and Local Installer

**Files:**
- Create: `docs/technical-reference/2026-09-01-deepseek-api-compatibility/verification.md`
- Build: `.runtime/build/release/视频文字稿工作台-0.1.0-localfix-x64.exe`

**Interfaces:**
- Consumes: all code from Tasks 1-3.
- Produces: a verified local installer and an evidence record; no remote changes.

- [ ] **Step 1: Run the complete project test entry**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test.ps1
```

Expected: runtime tests, 390 or more backend tests, Ruff, frontend tests, and frontend production build all pass.

- [ ] **Step 2: Run desktop source checks**

Run:

```powershell
Push-Location desktop
npm test
npm run typecheck
npm run build
Pop-Location
```

Expected: all desktop tests pass; typecheck and build exit 0.

- [ ] **Step 3: Build the installer**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build-desktop.ps1 -Installer
```

Expected: exit code 0 and a fresh `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe`.

- [ ] **Step 4: Preserve the official-name artifact and create a local-fix copy**

After verifying the source path resolves inside the exact release directory, copy the fresh installer to:

```text
.runtime/build/release/视频文字稿工作台-0.1.0-localfix-x64.exe
```

Do not copy to or overwrite `E:/谷歌下载/video-transcript-workstation-0.1.0-x64.exe`.

- [ ] **Step 5: Run packaged verification**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-desktop.ps1
```

Expected: packaged backend, desktop files, and installer checks pass. If the script requires `win-unpacked` and the build removes it, run the check before cleanup or adjust only the build/check ordering with a regression test.

- [ ] **Step 6: Record evidence**

Create `verification.md` containing:

```markdown
# Verification

- Git commit: record the exact output of `git rev-parse HEAD`.
- Focused tests: record the exact pytest pass count and exit code from Tasks 1-3.
- Full project tests: record the exact backend/frontend pass counts and exit code from Step 1.
- Desktop tests/typecheck/build: record the exact pass count and exit codes from Step 2.
- Installer: record the resolved absolute path from `Get-Item`.
- Size: record the exact `Length` returned by `Get-Item`.
- SHA-256: record the exact hash returned by `Get-FileHash`.
- Original GitHub download preserved: `E:/谷歌下载/video-transcript-workstation-0.1.0-x64.exe`
- GitHub push performed: no
```

Replace each instruction sentence with its actual result before saving; the final file must contain no placeholders.

- [ ] **Step 7: Final safety checks**

Run:

```powershell
git diff --check
git status --short
git log -5 --oneline --decorate
git remote -v
Get-FileHash -Algorithm SHA256 -LiteralPath '.runtime\build\release\视频文字稿工作台-0.1.0-localfix-x64.exe'
Get-FileHash -Algorithm SHA256 -LiteralPath 'E:\谷歌下载\video-transcript-workstation-0.1.0-x64.exe'
```

Expected: no whitespace errors; only intended local documentation state remains; the two installer hashes differ; no push command has been run.

- [ ] **Step 8: Commit verification locally**

```powershell
git add docs/technical-reference/2026-09-01-deepseek-api-compatibility/verification.md
git commit -m "docs: record DeepSeek compatibility verification"
```

Do not push.

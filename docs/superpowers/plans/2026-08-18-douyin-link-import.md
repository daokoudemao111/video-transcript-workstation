# Douyin Link Import Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import Douyin `jingxuan?modal_id=` URLs and safely resolve `v.douyin.com` short URLs while returning readable Chinese API errors.

**Architecture:** Keep URL rules in `DouyinAdapter`, reuse the existing public-address and redirect-limit checks in `platforms/security.py`, and inject one concrete short-link resolver when FastAPI assembles platform adapters. The catalog remains platform-agnostic and continues creating placeholder metadata until the later metadata pipeline is connected.

**Tech Stack:** Python 3.11, FastAPI, httpx 0.28, SQLAlchemy, pytest

## Global Constraints

- Do not download media, subtitles, Whisper, CUDA components, or models.
- Do not invoke ASR, LLM, paid APIs, Docker, or WSL.
- Follow at most 3 normal HTTP redirects and reject credentials, localhost, private, loopback, link-local, and non-HTTP(S) targets.
- Do not bypass login, verification, rate limits, or platform access control.
- Platform URL behavior remains inside platform adapters; task catalog code remains platform-independent.
- Every production behavior must first be observed failing in an automated test.

---

### Task 1: Recognize Douyin Jingxuan URLs

**Files:**
- Modify: `backend/tests/platforms/test_urls.py`
- Modify: `backend/app/platforms/douyin.py`

**Interfaces:**
- Consumes: trusted Douyin host plus path `/jingxuan` and query parameter `modal_id`.
- Produces: existing `can_handle`, `extract_video_id`, and `normalize_url` behavior returning `https://www.douyin.com/video/<id>`.

- [ ] **Step 1: Write failing URL tests**

Add a positive test for `https://www.douyin.com/jingxuan?modal_id=7673309251879701766` and negative cases with missing, alphabetic, duplicate, or short IDs. Assert the positive URL is handled, extracts the ID, and normalizes to `/video/<id>`; assert negative URLs are not handled.

- [ ] **Step 2: Run test and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_urls.py -q`

Expected: the positive `jingxuan` assertion fails because only `/video/` and `/share/video/` are currently accepted.

- [ ] **Step 3: Implement minimal query parsing**

Import `parse_qs`; add `_jingxuan_video_id(parsed)` which returns one numeric `modal_id` matching `_DOUYIN_ID` only when `parsed.path.rstrip('/') == '/jingxuan'`. Call it from `can_handle`, `extract_video_id`, and `normalize_url`, preserving all existing domain checks.

- [ ] **Step 4: Run URL tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_urls.py -q`

Expected: all URL tests pass.

- [ ] **Step 5: Commit**

```powershell
git add backend/tests/platforms/test_urls.py backend/app/platforms/douyin.py
git commit -m "feat: recognize Douyin jingxuan links"
```

### Task 2: Wire the Safe Short-Link Resolver

**Files:**
- Modify: `backend/tests/platforms/test_security.py`
- Modify: `backend/tests/test_task_api.py`
- Modify: `backend/app/platforms/security.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Consumes: `resolve_short_url(url, transport)` and `httpx.Client(follow_redirects=False)`.
- Produces: `HttpxRedirectTransport.head(url) -> RedirectResponse`, `resolve_public_short_url(url) -> str`, and `create_app(project_root=None, short_link_resolver=resolve_public_short_url)`.

- [ ] **Step 1: Write failing transport and application tests**

Use `httpx.MockTransport` to assert the transport sends `HEAD`, does not automatically follow a 302, and returns status plus `Location`. Add a network-error test expecting `PlatformResponseError` with Chinese retry guidance. Add an API test with an injected resolver mapping a `v.douyin.com` URL to `/video/7673309251879701766`, then assert HTTP 200, the normalized URL, one video, and one task.

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_security.py backend/tests/test_task_api.py -q`

Expected: collection or assertions fail because the concrete transport, resolver, and injection parameter do not exist.

- [ ] **Step 3: Implement concrete safe resolution**

In `security.py`, wrap an injected `httpx.Client` in `HttpxRedirectTransport`; map `httpx.HTTPError` to `PlatformResponseError("短链接访问失败，请检查网络后重试")`. Add `resolve_public_short_url` that creates a 5-second client with `follow_redirects=False`, a fixed desktop User-Agent, calls existing `resolve_short_url`, and closes the client.

In `main.py`, accept a `ShortLinkResolver` parameter defaulting to `resolve_public_short_url`, and construct both `BilibiliAdapter(short_link_resolver=...)` and `DouyinAdapter(short_link_resolver=...)`. Keep the module-level `app = create_app()` behavior unchanged.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/platforms/test_security.py backend/tests/test_task_api.py -q`

Expected: all focused tests pass without real network access.

- [ ] **Step 5: Commit**

```powershell
git add backend/tests/platforms/test_security.py backend/tests/test_task_api.py backend/app/platforms/security.py backend/app/main.py
git commit -m "feat: resolve public platform short links"
```

### Task 3: Return Readable Import Errors and Verify Both Formats

**Files:**
- Modify: `backend/tests/test_task_api.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Consumes: all subclasses of `PlatformError` raised by registry, adapters, redirect security, and catalog.
- Produces: HTTP 400 JSON `{ "detail": "<safe Chinese message>" }` for user-correctable link failures.

- [ ] **Step 1: Write failing API error tests**

Inject a resolver that raises `PlatformResponseError("抖音短链接跳转失败，请检查网络后重试")`; assert the import endpoint returns status 400 and that exact `detail`, rather than status 500 and a plain-text body. Also assert unsupported URLs return the existing 400 response.

- [ ] **Step 2: Run test and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_task_api.py -q`

Expected: the platform-error case returns 500 because `import_videos` currently catches only `ValueError`.

- [ ] **Step 3: Map safe platform errors to HTTP 400**

Import `PlatformError` in `main.py`; add a distinct `except PlatformError as error` branch that raises `HTTPException(status_code=400, detail=str(error))`. Do not catch unexpected exceptions.

- [ ] **Step 4: Run focused and full verification**

Run:

```powershell
.venv\Scripts\python.exe -m pytest backend/tests/test_task_api.py backend/tests/platforms -q
pwsh -NoProfile -File scripts/test.ps1
```

Expected: focused tests, runtime storage tests,  backend suite, Ruff,  frontend tests, and frontend build all pass.

- [ ] **Step 5: Perform local integration checks**

Restart the local backend. Import `https://www.douyin.com/jingxuan?modal_id=7673309251879701766` through the API and confirm a waiting task is created and deduplicated. Then, with explicit network access already authorized by this requested feature, import the user's `https://v.douyin.com/yLMPLmSz1CI/`; confirm it either creates the same/another normalized task or returns a specific Chinese platform/access error. Do not download media.

- [ ] **Step 6: Commit any test-first integration fix**

If no fix is needed, do not create an empty commit. Otherwise commit only the tested files with:

```powershell
git commit -m "fix: report Douyin import errors"
```

## Self-Review Record

- Coverage: both user-reported URL formats, SSRF/redirect boundaries, API error mapping, deduplication, and local integration are covered.
- Scope: metadata, media download, ASR, LLM, and favorites remain out of scope.
- Types: the injected callable uses the existing `ShortLinkResolver = Callable[[str], str]`; redirect transport continues returning `RedirectResponse`.
- Placeholder scan: no undefined production interface or deferred implementation remains.

# AI Response Fallback and Douyin Cover Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make AI section generation recover safely from intermittent structurally invalid DeepSeek responses and make later Douyin collection pages retain lazy-loaded cover images.

**Architecture:** Keep `/responses` as the primary structured-output transport, but separate transport selection from parsing so a section can retry Responses twice and then make one strictly validated `/chat/completions` attempt. Reuse the same content validation for the desktop connection check. Change the Douyin page collector from insert-once semantics to bounded repeated refresh semantics keyed by video URL.

**Tech Stack:** Python 3.11, FastAPI, httpx, pytest, Playwright page JavaScript, PowerShell build scripts.

## Global Constraints

- Never trim the original ASR text.
- Summary, chapters, and article remain independently generated and strictly validated.
- Existing optimized content is replaced only after all three sections succeed.
- Never expose or persist API keys, original ASR, reasoning text, or raw provider responses.
- Produce a local test installer only; do not merge `main` and do not push GitHub.
- Do not address the intermittent collection-selector issue in this change.

---

### Task 1: Structured AI fallback and safe response classification

**Files:**
- Modify: `backend/tests/optimization/test_client.py`
- Modify: `backend/app/optimization/client.py`

**Interfaces:**
- Consumes: `OnlineOptimizationClient.generate_summary`, `generate_chapters`, and `generate_article`.
- Produces: `_generate_content(..., force_chat: bool = False) -> str`, with the existing public generation API unchanged.

- [ ] **Step 1: Write failing tests for structural fallback**

Add tests whose mock transport returns two HTTP-200 Responses payloads with invalid JSON and then one valid Chat Completions payload. Assert the result succeeds, endpoints are exactly `responses`, `responses`, `chat/completions`, and every prompt still contains the complete original ASR. Add a second test where all three payloads are structurally invalid and assert a section-labelled safe `OptimizationError` after exactly three calls.

```python
def test_section_uses_chat_after_two_structurally_invalid_responses() -> None:
    urls: list[str] = []
    original_asr = "[0-1000] 完整原始 ASR"

    def transport(request: httpx.Request) -> httpx.Response:
        urls.append(request.url.path)
        if request.url.path.endswith("/responses"):
            return httpx.Response(200, json={"output_text": "not-json"}, request=request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"summary":"有效总结"}'}}]},
            request=request,
        )

    assert make_client(transport).generate_summary(original_asr) == "有效总结"
    assert urls == ["/v1/responses", "/v1/responses", "/v1/chat/completions"]
```

- [ ] **Step 2: Run the new client tests and verify RED**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\optimization\test_client.py -q`

Expected: the fallback test fails because the current implementation stops after the second invalid Responses result.

- [ ] **Step 3: Add explicit Responses state classification**

In `_responses_content`, inspect the top-level `status` before extracting final text. Treat `failed`, `incomplete`, missing final output, malformed JSON, wrong keys, and blank/placeholder fields as `InvalidOptimizationResponse` with safe category text. Do not include provider payloads in the exception.

```python
status = payload.get("status")
if status == "failed":
    raise InvalidOptimizationResponse("文稿优化服务返回失败状态")
if status == "incomplete":
    raise InvalidOptimizationResponse("文稿优化输出未完成或被截断")
```

- [ ] **Step 4: Implement the one-time Chat Completions structural fallback**

Add `force_chat` to `_generate_content`. Preserve immediate protocol fallback for Responses HTTP 400/404/405. In `_generate_section`, retain two Responses attempts, then call Chat Completions once only after both attempts raised `InvalidOptimizationResponse`; validate it through the same section parser. Provider/network errors still exit immediately with the section label.

```python
for attempt in range(2):
    try:
        return parser(self._generate_content(section_prompt, schema=schema, schema_name=name))
    except InvalidOptimizationResponse as error:
        last_error = error
try:
    return parser(self._generate_content(fallback_prompt, schema=schema, schema_name=name, force_chat=True))
except (InvalidOptimizationResponse, OptimizationError) as error:
    raise OptimizationError(f"{label}生成：{error}") from None
```

- [ ] **Step 5: Run client tests and verify GREEN**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\optimization\test_client.py -q`

Expected: all optimization client tests pass and the new tests observe at most three calls for one failed section.

- [ ] **Step 6: Commit Task 1**

```powershell
git add backend/app/optimization/client.py backend/tests/optimization/test_client.py
git commit -m "fix: recover invalid AI section responses"
```

### Task 2: Validate structured output in the desktop LLM connection test

**Files:**
- Modify: `backend/tests/test_health.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Consumes: the desktop route `POST /api/desktop/llm/test-connection` and the same provider protocols used by optimization.
- Produces: a successful response only when a tiny strict JSON object with a nonblank fixed field is returned.

- [ ] **Step 1: Change connection tests to require valid JSON content**

Update the success fixture to return `{"output_text":"{\"result\":\"ok\"}"}` and assert the request contains a JSON schema. Add a test returning HTTP 200 with an empty or malformed final text and assert HTTP 502 with a safe content-validation message. Update protocol fallback fixtures to return valid Chat Completions JSON content.

```python
return httpx.Response(
    200,
    json={"output_text": '{"result":"ok"}'},
    request=request,
)
```

- [ ] **Step 2: Run the health tests and verify RED**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\test_health.py -q`

Expected: malformed HTTP-200 output is currently accepted or the expected schema is absent.

- [ ] **Step 3: Implement minimal structured connection validation**

Send a tiny prompt with a strict schema requiring only `result`. Extract content using the same safe Responses/Chat shape rules, parse JSON, require exactly `{"result": <nonblank string>}`, and convert invalid content to HTTP 502. Keep secrets and provider bodies out of the response.

```python
schema = {
    "type": "object",
    "additionalProperties": False,
    "required": ["result"],
    "properties": {"result": {"type": "string", "minLength": 1}},
}
```

- [ ] **Step 4: Run health tests and verify GREEN**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\test_health.py -q`

Expected: all health and desktop connection tests pass.

- [ ] **Step 5: Commit Task 2**

```powershell
git add backend/app/main.py backend/tests/test_health.py
git commit -m "fix: validate LLM connection response content"
```

### Task 3: Refresh lazy-loaded Douyin collection covers

**Files:**
- Modify: `backend/tests/platforms/test_collections.py`
- Modify: `backend/app/platforms/douyin.py`

**Interfaces:**
- Consumes: `DouyinCollectionProvider.list_videos(collection_id, page, page_size)`.
- Produces: the same `tuple[CollectionVideo, ...]`, with cover URLs refreshed when lazy-loaded DOM attributes become available.

- [ ] **Step 1: Write a failing collector-script regression test**

Capture the JavaScript passed to `evaluate_all` and assert it no longer skips known links, reads `currentSrc` and lazy-load attributes, updates a prior card with a newly available nonblank cover, and bases stability on both card and covered-card counts.

```python
assert "cards.has(href)) continue" not in script
assert "currentSrc" in script
assert "data-src" in script
assert "coveredCount" in script
```

- [ ] **Step 2: Run the collection tests and verify RED**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\platforms\test_collections.py -q`

Expected: the script assertions fail against the current insert-once collector.

- [ ] **Step 3: Implement bounded card refresh semantics**

For every DOM pass, obtain the existing card by URL, derive the first nonblank cover from `currentSrc`, `src`, `data-src`, `data-original`, or the previous value, and call `cards.set` even for known URLs. Track a signature made from `cards.size` and `coveredCount`; stop once target cards all have covers, or after bounded stable/max rounds.

```javascript
const image = element.querySelector('img');
const previous = cards.get(href);
const coverUrl = image?.currentSrc || image?.src ||
  image?.getAttribute('data-src') || image?.getAttribute('data-original') ||
  previous?.cover_url || '';
cards.set(href, { ...previous, href, cover_url: coverUrl });
```

- [ ] **Step 4: Run collection tests and verify GREEN**

Run: `backend\.venv\Scripts\python.exe -m pytest backend\tests\platforms\test_collections.py -q`

Expected: all collection tests pass, including later-page slicing.

- [ ] **Step 5: Commit Task 3**

```powershell
git add backend/app/platforms/douyin.py backend/tests/platforms/test_collections.py
git commit -m "fix: refresh lazy Douyin collection covers"
```

### Task 4: Regression verification, technical record, and local installer

**Files:**
- Modify: `docs/technical-reference/2026-09-09-ai-response-fallback-and-douyin-cover-refresh/implementation-plan.md`
- Create: `docs/technical-reference/2026-09-09-ai-response-fallback-and-douyin-cover-refresh/verification.md`
- Create: `.runtime/build/release/视频文字稿工作台-0.1.0-localfix8-x64.exe`

**Interfaces:**
- Consumes: all changes from Tasks 1-3.
- Produces: reproducible verification evidence and a local installer for user testing.

- [ ] **Step 1: Run focused and full backend verification**

Run focused tests for the three modified areas, then the complete backend suite sequentially:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests\optimization\test_client.py backend\tests\test_health.py backend\tests\platforms\test_collections.py -q
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Expected: all tests pass with no failures.

- [ ] **Step 2: Run static and frontend verification**

```powershell
backend\.venv\Scripts\python.exe -m ruff check backend
npm --prefix frontend test -- --run
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Expected: every command exits 0.

- [ ] **Step 3: Build and self-test the local installer**

Use the repository's documented desktop build command to produce the next local-fix installer, then run the packaged desktop self-test. Do not overwrite the published GitHub installer.

- [ ] **Step 4: Record exact verification evidence**

Write `verification.md` with commit IDs, commands, pass counts, installer absolute path, size, SHA-256, known environment-only warnings, and explicit confirmation that neither `main` nor GitHub was changed. Do not include secrets, ASR text, reasoning, or raw provider output.

- [ ] **Step 5: Commit Task 4 documentation**

```powershell
git add docs/technical-reference/2026-09-09-ai-response-fallback-and-douyin-cover-refresh
git commit -m "docs: record AI fallback and cover refresh verification"
```

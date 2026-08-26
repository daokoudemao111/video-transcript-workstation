# ASR-Only Online Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a minimum-viable desktop release that trusts only Volcengine ASR, generates three-part optimized transcripts through the configured online API, and improves task deletion, collection import, and transient error UX.

**Architecture:** Keep legacy subtitle and fusion database structures for compatibility, but remove both stages from the active pipeline and both views from the frontend. Add a focused online-optimization module that normalizes Responses and Chat Completions into one validated structure serialized in the existing `optimized_text` column. Keep task and collection changes within their existing controller/API/component boundaries.

**Tech Stack:** Python 3.11, FastAPI, httpx, SQLAlchemy, pytest, Vue 3, TypeScript, Vitest, Electron 43, PyInstaller, electron-builder.

## Global Constraints

- Do not fetch, display, or use platform subtitles in the active release.
- Do not run or display subtitle fusion in the active release.
- Preserve legacy subtitle/fusion tables and rows; no destructive migration.
- Show only online API settings for transcript optimization; do not show local mode.
- Never expose API keys in database rows, logs, command-line arguments, frontend responses, or errors.
- Fall back from `/responses` to `/chat/completions` only for HTTP 404 or 405.
- Keep a previously saved optimization when generation fails or returns invalid data.
- A processing task must stop before its records and media are deleted.
- Top-level notices expire after 10 seconds; per-task failure reasons remain visible.

---

### Task 1: Remove platform subtitles and fusion from the active pipeline

**Files:**
- Modify: `backend/app/pipeline/service.py`
- Modify: `backend/tests/pipeline/test_service.py`
- Modify: `frontend/src/components/TranscriptPanel.vue`
- Modify: `frontend/src/components/TranscriptPanel.test.ts`
- Modify: `frontend/src/api.ts`
- Modify: `frontend/src/App.test.ts`

**Interfaces:**
- Consumes: existing `TranscriptionPipeline`, `ASRService`, and transcript detail response.
- Produces: an active pipeline with stages `preflight`, `metadata`, `download`, `extract_audio`, and `asr`; a detail UI with only `asr` and `optimized` tabs.

- [ ] **Step 1: Write failing backend tests proving subtitles and fusion are never called**

Add spies whose methods raise if called and assert the successful pipeline still downloads, extracts, and runs ASR:

```python
def test_pipeline_skips_platform_subtitles_and_fusion(tmp_path: Path) -> None:
    fixture = make_pipeline_fixture(tmp_path)
    fixture.adapter.fetch_subtitles = Mock(side_effect=AssertionError("subtitle fetch called"))
    fixture.components.fusion.run = Mock(side_effect=AssertionError("fusion called"))

    fixture.pipeline(fixture.context)

    fixture.adapter.fetch_subtitles.assert_not_called()
    fixture.components.fusion.run.assert_not_called()
    fixture.components.asr.run.assert_called_once()
    assert fixture.context.checkpoints[-1] == ("asr", 0.96)
```

- [ ] **Step 2: Run the focused backend test and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/pipeline/test_service.py -k skips_platform -v`

Expected: FAIL because `fetch_subtitles` and `fusion.run` are called by the current pipeline.

- [ ] **Step 3: Implement the ASR-only pipeline**

Change `STAGES` and remove the subtitle and merge blocks. Preserve metadata, media download, audio extraction, ASR error mapping, cancellation checkpoints, and finish at ASR:

```python
STAGES = (
    ("preflight", 0.02),
    ("metadata", 0.10),
    ("download", 0.42),
    ("extract_audio", 0.62),
    ("asr", 0.96),
)

# After metadata:
context.checkpoint("metadata", 0.10)
# Download and audio extraction remain unchanged with updated progress values.
# After components.asr.run(...):
context.checkpoint("asr", 0.96)
```

Delete unused fusion/subtitle exception imports from this file only.

- [ ] **Step 4: Write failing frontend tests for the two-tab transcript UI**

Replace four-view assertions with:

```ts
it('shows only ASR and optimized transcript tabs', async () => {
  const wrapper = mount(TranscriptPanel, { props: { detail, saving: false } })
  expect(wrapper.get('[data-testid="tab-asr"]').exists()).toBe(true)
  expect(wrapper.get('[data-testid="tab-optimized"]').exists()).toBe(true)
  expect(wrapper.find('[data-testid="tab-platform"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="tab-fused"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('平台字幕')
  expect(wrapper.text()).not.toContain('融合原始稿')
})
```

- [ ] **Step 5: Run the focused frontend test and verify RED**

Run: `npm test -- src/components/TranscriptPanel.test.ts`

Working directory: `frontend`

Expected: FAIL because platform and fused tabs still render.

- [ ] **Step 6: Implement the two-tab transcript UI**

Use this tab type and default:

```ts
type Tab = 'asr' | 'optimized'
const activeTab = ref<Tab>('asr')
```

Render only the ASR timeline and optimized workspace. Keep legacy `platform` and `fused` response fields in `frontend/src/api.ts` for backend compatibility, but remove all UI access to them. Update direct-detail and copy tests to assert ASR content.

- [ ] **Step 7: Run focused tests and verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/pipeline/test_service.py -v
Push-Location frontend; npm test -- src/components/TranscriptPanel.test.ts src/App.test.ts; Pop-Location
```

Expected: all selected tests pass.

- [ ] **Step 8: Commit**

```powershell
git add backend/app/pipeline/service.py backend/tests/pipeline/test_service.py frontend/src/components/TranscriptPanel.vue frontend/src/components/TranscriptPanel.test.ts frontend/src/api.ts frontend/src/App.test.ts
git commit -m "feat: run transcript tasks from ASR only"
```

---

### Task 2: Add structured optimized-transcript storage without a migration

**Files:**
- Create: `backend/app/optimization/__init__.py`
- Create: `backend/app/optimization/types.py`
- Modify: `backend/app/transcripts/types.py`
- Modify: `backend/app/transcripts/repository.py`
- Modify: `backend/tests/transcripts/test_repository.py`

**Interfaces:**
- Produces: `OptimizationChapter`, `OptimizationResult`, `serialize_optimization`, and `parse_optimization`; `TranscriptDetail.optimized` becomes a structured `OptimizedTranscriptView`.
- Consumes: existing `Transcript.optimized_text: str | None`.

- [ ] **Step 1: Write failing repository tests for structured and legacy values**

```python
def test_structured_optimization_round_trips_in_existing_column(tmp_path: Path) -> None:
    factory, task_id, _ = seed(tmp_path)
    result = OptimizationResult(
        summary="视频总结",
        chapters=(OptimizationChapter(0, 60000, "开场", "介绍背景"),),
        article="适合阅读的正文",
    )
    repository = TranscriptRepository(factory)
    repository.save_optimization(task_id, result)

    assert repository.get_detail(task_id).optimized == OptimizedTranscriptView(
        summary="视频总结",
        chapters=result.chapters,
        article="适合阅读的正文",
        available=True,
        legacy=False,
    )

def test_legacy_plain_text_becomes_article(tmp_path: Path) -> None:
    factory, task_id, _ = seed(tmp_path)
    optimized = TranscriptRepository(factory).get_detail(task_id).optimized
    assert optimized.article == "手工优化稿"
    assert optimized.summary is None
    assert optimized.chapters == ()
    assert optimized.legacy is True
```

- [ ] **Step 2: Run repository tests and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/transcripts/test_repository.py -k "structured_optimization or legacy_plain" -v`

Expected: FAIL because structured optimization types and methods do not exist.

- [ ] **Step 3: Implement immutable optimization types and strict validation**

Create `backend/app/optimization/types.py` with:

```python
@dataclass(frozen=True, slots=True)
class OptimizationChapter:
    start_ms: int
    end_ms: int
    title: str
    description: str

@dataclass(frozen=True, slots=True)
class OptimizationResult:
    summary: str
    chapters: tuple[OptimizationChapter, ...]
    article: str

def serialize_optimization(result: OptimizationResult) -> str:
    validate_optimization(result)
    return json.dumps({"version": 1, "summary": result.summary,
        "chapters": [asdict(item) for item in result.chapters],
        "article": result.article}, ensure_ascii=False, separators=(",", ":"))

def parse_optimization(raw: str | None) -> tuple[OptimizationResult | None, bool]:
    # None -> (None, False); valid versioned JSON -> (result, False);
    # any non-empty legacy string -> article-only result and legacy=True.
```

Validation must require non-empty summary/article/title/description, integer timestamps with `0 <= start_ms < end_ms`, ordered non-overlapping chapters, no booleans as integers, and serialized length no greater than 2,000,000 characters.

- [ ] **Step 4: Add structured transcript view and repository methods**

```python
@dataclass(frozen=True, slots=True)
class OptimizedTranscriptView:
    summary: str | None
    chapters: tuple[OptimizationChapter, ...]
    article: str | None
    available: bool
    legacy: bool
```

Change `TranscriptDetail.optimized` to this type. Add:

```python
def save_optimization(self, task_id: int, result: OptimizationResult) -> OptimizationResult:
    encoded = serialize_optimization(result)
    # Locate/create latest Transcript exactly as save_optimized does.
    # Assign only after validation, flush, and return result.
```

Keep `save_optimized` temporarily for backward API compatibility, storing legacy plain text. `get_detail` must parse versioned JSON and map old plain text to `article`.

- [ ] **Step 5: Run repository tests and verify GREEN**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/transcripts/test_repository.py -v`

Expected: all repository tests pass.

- [ ] **Step 6: Commit**

```powershell
git add backend/app/optimization backend/app/transcripts backend/tests/transcripts/test_repository.py
git commit -m "feat: store structured optimized transcripts"
```

---

### Task 3: Implement the online optimization client and long-text orchestration

**Files:**
- Create: `backend/app/optimization/client.py`
- Create: `backend/app/optimization/service.py`
- Create: `backend/tests/optimization/test_client.py`
- Create: `backend/tests/optimization/test_service.py`
- Modify: `backend/app/optimization/__init__.py`

**Interfaces:**
- Consumes: `EngineRuntimeChoice` with provider `openai_compatible`, ASR `TimelineSegmentView` values, and `httpx.Client`.
- Produces: `OnlineOptimizationClient.generate(prompt: str) -> OptimizationResult` and `TranscriptOptimizationService.generate(task_id: int) -> OptimizationResult`.

- [ ] **Step 1: Write failing protocol tests**

Cover Responses success, 404/405 fallback, no fallback for 401/429/500/timeouts, fenced JSON parsing, malformed payload rejection, and token redaction:

```python
def test_responses_404_falls_back_once_to_chat_completions() -> None:
    seen: list[str] = []
    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url).endswith('/responses'):
            return httpx.Response(404, request=request)
        return httpx.Response(200, json={"choices": [{"message": {"content": VALID_JSON}}]}, request=request)

    result = make_client(transport).generate("input")
    assert seen == ["https://api.example/v1/responses", "https://api.example/v1/chat/completions"]
    assert result.summary == "总结"
```

- [ ] **Step 2: Run client tests and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/optimization/test_client.py -v`

Expected: FAIL because the client module does not exist.

- [ ] **Step 3: Implement the compatible client**

Use `Authorization: Bearer <key>`, a 180-second timeout, and these endpoints:

```python
responses_payload = {
    "model": config.model,
    "input": [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ],
}
chat_payload = {
    "model": config.model,
    "messages": [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ],
    "response_format": {"type": "json_object"},
}
```

Parse Responses from top-level `output_text` or `output[*].content[*].text`; parse Chat Completions from `choices[0].message.content`. Strip a single Markdown JSON fence, load JSON, and construct validated `OptimizationResult`. Map authentication, quota/rate-limit, missing model, timeout, 5xx, and malformed result to sanitized Chinese `OptimizationError` messages.

- [ ] **Step 4: Write failing service tests for ASR input and chunking**

```python
def test_service_uses_asr_segments_and_preserves_old_result_on_failure(tmp_path: Path) -> None:
    repository = seeded_repository_with_asr_and_optimization(tmp_path)
    client = StubClient(error=OptimizationError("中转站暂时不可用"))
    service = TranscriptOptimizationService(repository, client, max_chunk_chars=20)
    with pytest.raises(OptimizationError):
        service.generate(1)
    assert repository.get_detail(1).optimized.summary == "旧总结"

def test_long_asr_is_split_on_segment_boundaries_and_merged(tmp_path: Path) -> None:
    client = RecordingClient()
    result = TranscriptOptimizationService(repository, client, max_chunk_chars=20).generate(1)
    assert len(client.prompts) > 1
    assert result.article == "\n\n".join(client.chunk_articles)
    assert result.chapters == tuple(chapter for chunk in client.results for chapter in chunk.chapters)
```

- [ ] **Step 5: Run service tests and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/optimization/test_service.py -v`

Expected: FAIL because orchestration is missing.

- [ ] **Step 6: Implement ASR-only optimization orchestration**

Add a repository method returning task ID, ASR full text, and ordered ASR segments. Split only between segments, using 24,000 characters in production. For one chunk, make one request. For multiple chunks, generate each chunk with its absolute timestamp range, join articles with blank lines, concatenate validated chapters, then make one final summary request from chunk summaries. Save only the fully assembled `OptimizationResult` after every request succeeds.

The system prompt must explicitly require Chinese output, valid JSON only, no invented facts, preserved names/numbers, absolute millisecond chapter times, and exactly `summary`, `chapters`, and `article` fields.

- [ ] **Step 7: Run optimization tests and verify GREEN**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/optimization -v`

Expected: all optimization tests pass.

- [ ] **Step 8: Commit**

```powershell
git add backend/app/optimization backend/tests/optimization backend/app/transcripts/repository.py
git commit -m "feat: generate optimized transcripts with online APIs"
```

---

### Task 4: Expose optimization API and build the three-section UI

**Files:**
- Modify: `backend/app/main.py`
- Modify: `backend/tests/test_health.py`
- Modify: `backend/tests/test_transcript_api.py`
- Modify: `frontend/src/api.ts`
- Modify: `frontend/src/components/TranscriptPanel.vue`
- Modify: `frontend/src/components/TranscriptPanel.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.test.ts`
- Modify: `frontend/src/components/DesktopSettings.vue`
- Modify: `frontend/src/components/DesktopSettings.test.ts`
- Modify: `frontend/src/components/DesktopSetupWizard.vue`
- Modify: `frontend/src/components/DesktopSetupWizard.test.ts`

**Interfaces:**
- Produces: `POST /api/tasks/{task_id}/transcript/optimize` returning `OptimizedTranscript`; frontend `generateOptimizedTranscript(id)`.
- Consumes: configured online LLM settings and saved encrypted `VTW_LLM_API_KEY`.

- [ ] **Step 1: Write failing backend endpoint tests**

```python
def test_generate_optimization_returns_three_sections(tmp_path: Path) -> None:
    optimizer = StubOptimizer(OptimizationResult("总结", (OptimizationChapter(0, 1000, "开场", "说明"),), "正文"))
    app = create_app(project_root=tmp_path, transcript_optimizer=optimizer)
    response = request(app, "POST", "/api/tasks/1/transcript/optimize")
    assert response.status_code == 200
    assert response.json()["summary"] == "总结"
    assert response.json()["chapters"][0]["start_ms"] == 0
    assert response.json()["article"] == "正文"
```

Also test missing online configuration returns 409, missing ASR returns 409, sanitized provider failure returns 502, and the API key is absent from response text.

- [ ] **Step 2: Run endpoint tests and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/test_transcript_api.py -k optimization -v`

Expected: FAIL with 404 for the missing endpoint.

- [ ] **Step 3: Wire the optimization service and endpoint**

Add optional `transcript_optimizer` injection to `create_app` for tests. In desktop runtime, construct it only when `engine_config.llm.mode == "api"`; otherwise return `409 文稿优化在线 API 尚未配置`. Map validation/configuration to 409 and provider/runtime errors to 502 without raw bodies.

- [ ] **Step 4: Write failing frontend tests for generation and rendering**

```ts
it('generates and renders summary chapters and readable article', async () => {
  vi.mocked(api.generateOptimizedTranscript).mockResolvedValue(optimizedResult)
  const wrapper = mount(TranscriptPanel, { props: { detail, generating: false } })
  await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
  await wrapper.get('[data-testid="generate-optimized"]').trigger('click')
  expect(wrapper.emitted('generate')).toHaveLength(1)
  await wrapper.setProps({ detail: { ...detail, optimized: optimizedResult } })
  expect(wrapper.get('[data-testid="optimization-summary"]').text()).toContain('总结')
  expect(wrapper.get('[data-testid="optimization-chapters"]').text()).toContain('00:00')
  expect(wrapper.get('[data-testid="optimization-article"]').text()).toContain('正文')
})
```

- [ ] **Step 5: Run frontend tests and verify RED**

Run: `npm test -- src/components/TranscriptPanel.test.ts src/App.test.ts src/components/DesktopSettings.test.ts src/components/DesktopSetupWizard.test.ts`

Working directory: `frontend`

Expected: FAIL because generation API/UI and online-only settings are absent.

- [ ] **Step 6: Implement frontend API, state, and online-only settings**

Add:

```ts
export interface OptimizationChapter {
  start_ms: number; end_ms: number; title: string; description: string
}
export interface OptimizedTranscript {
  summary: string | null
  chapters: OptimizationChapter[]
  article: string | null
  available: boolean
  legacy: boolean
}
export async function generateOptimizedTranscript(id: number): Promise<OptimizedTranscript> {
  return request(`/api/tasks/${id}/transcript/optimize`, { method: 'POST' })
}
```

Replace the manual optimized textarea with read-only result sections and an “AI 生成/重新生成” button. Show a confirmation before regenerating an existing result and a note that long videos may invoke the API multiple times. Remove both local-mode radio buttons; submit `llm.mode='api'` from settings and setup wizard.

- [ ] **Step 7: Run endpoint and UI tests and verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_transcript_api.py backend/tests/test_health.py -v
Push-Location frontend; npm test -- src/components/TranscriptPanel.test.ts src/App.test.ts src/components/DesktopSettings.test.ts src/components/DesktopSetupWizard.test.ts; Pop-Location
```

Expected: all selected tests pass.

- [ ] **Step 8: Commit**

```powershell
git add backend/app/main.py backend/tests/test_transcript_api.py backend/tests/test_health.py frontend/src
git commit -m "feat: add online AI transcript workspace"
```

---

### Task 5: Support deletion for every task state and translate transition errors

**Files:**
- Modify: `backend/app/tasks/deletion.py`
- Modify: `backend/app/tasks/controller.py`
- Modify: `backend/app/tasks/executor.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/tasks/test_deletion.py`
- Modify: `backend/tests/test_task_api.py`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.test.ts`

**Interfaces:**
- Produces: `TaskDeletionService.delete(task_id, stop_processing: Callable[[int], None] | None = None)` with stop-before-delete behavior; Chinese transition guidance at HTTP 409.
- Consumes: existing executor cancellation/checkpoint and repository deletion transaction.

- [ ] **Step 1: Write failing tests for every status and processing deletion**

```python
@pytest.mark.parametrize("status", [
    TaskStatus.WAITING, TaskStatus.PAUSED, TaskStatus.SUCCEEDED,
    TaskStatus.FAILED, TaskStatus.CANCELLED,
])
def test_delete_accepts_every_idle_status(tmp_path: Path, status: TaskStatus) -> None:
    service, task_id = seeded_deletion_service(tmp_path, status)
    service.delete(task_id)
    assert_task_and_files_removed(task_id)

def test_processing_delete_cancels_waits_then_removes(tmp_path: Path) -> None:
    service, task_id, stopper = seeded_processing_deletion_service(tmp_path)
    service.delete(task_id, stop_processing=stopper)
    stopper.assert_called_once_with(task_id)
    assert_task_and_files_removed(task_id)
```

- [ ] **Step 2: Run deletion tests and verify RED**

Run: `./.venv/Scripts/python.exe -m pytest backend/tests/tasks/test_deletion.py backend/tests/test_task_api.py -k "delete or transition" -v`

Expected: FAIL because active tasks are rejected and errors are English.

- [ ] **Step 3: Implement stop-before-delete and Chinese guidance**

Add an executor method that requests cancellation, waits for that task's future, and confirms the final state is not processing before deletion. Have the delete endpoint call this method only for processing tasks. Do not hold a database transaction while waiting on the worker.

Map invalid start states in `TaskController`:

```python
_START_MESSAGES = {
    TaskStatus.FAILED: '该任务已失败，请点击任务右侧的“重试”按钮。',
    TaskStatus.PROCESSING: '该任务正在处理中，请等待完成。',
    TaskStatus.SUCCEEDED: '该任务已经完成，无需再次开始。',
    TaskStatus.CANCELLED: '该任务已取消，可以删除后重新导入。',
}
```

- [ ] **Step 4: Write failing frontend test for delete buttons on all statuses**

Render one task per status, assert every card has `delete-{id}`, and assert a processing delete uses the stronger confirmation text “将先停止正在处理的任务”.

- [ ] **Step 5: Run frontend test and verify RED**

Run: `npm test -- src/App.test.ts -t "delete"`

Working directory: `frontend`

Expected: FAIL because delete is shown only for cancelled tasks.

- [ ] **Step 6: Render universal delete actions and keep retry for failed tasks**

Move the delete button outside the cancelled-only branch. Disable it while any mutation is active. Keep the retry button only for failed tasks. Refresh task history after deletion without losing an operation error.

- [ ] **Step 7: Run focused tests and verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/tasks/test_deletion.py backend/tests/test_task_api.py -v
Push-Location frontend; npm test -- src/App.test.ts; Pop-Location
```

Expected: all selected tests pass.

- [ ] **Step 8: Commit**

```powershell
git add backend/app/tasks backend/app/main.py backend/tests/tasks/test_deletion.py backend/tests/test_task_api.py frontend/src/App.vue frontend/src/App.test.ts
git commit -m "feat: delete tasks from every state"
```

---

### Task 6: Replace collection batch selection with per-video import cards

**Files:**
- Modify: `frontend/src/components/PlatformSessions.vue`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.test.ts`
- Modify: `frontend/src/styles.css`

**Interfaces:**
- Consumes: existing `CollectionVideo`, `importCollectionVideos(platform, videos)`, and task list `platform + video_id` identities.
- Produces: `PlatformSessions` event `import-video` carrying one `CollectionVideo`; disabled imported state from a `Set<string>` key `${platform}:${video_id}`.

- [ ] **Step 1: Write failing collection-card tests**

```ts
it('shows covers and imports one collection video at a time', async () => {
  const wrapper = mount(App)
  await openCollection(wrapper)
  const card = wrapper.get('[data-testid="collection-video-BV-page-one"]')
  expect(card.get('img').attributes('src')).toBe('https://i0.hdslb.com/cover.jpg')
  await card.get('[data-testid="import-collection-BV-page-one"]').trigger('click')
  expect(api.importCollectionVideos).toHaveBeenCalledWith('bilibili', [firstVideo])
  expect(wrapper.text()).not.toContain('导入选中视频')
  expect(wrapper.find('.collection-video input[type="checkbox"]').exists()).toBe(false)
})

it('disables a collection video already present in tasks', async () => {
  // Task list contains the same platform/video_id.
  expect(wrapper.get('[data-testid="import-collection-BV-page-one"]').text()).toBe('已导入')
  expect(wrapper.get('[data-testid="import-collection-BV-page-one"]').attributes('disabled')).toBeDefined()
})
```

- [ ] **Step 2: Run collection tests and verify RED**

Run: `npm test -- src/App.test.ts -t "collection"`

Working directory: `frontend`

Expected: FAIL because the current UI uses checkboxes and a bottom batch button.

- [ ] **Step 3: Implement per-video import state and cards**

Remove selection state across collection pages. Pass `importedVideoKeys` and `importingVideoKey` to `PlatformSessions`. Each row must render a no-referrer HTTPS-normalized cover, title, author, and one button:

```vue
<button
  :data-testid="`import-collection-${video.video_id}`"
  :disabled="importedVideoKeys.has(key(video)) || importingVideoKey === key(video)"
  @click="$emit('import-video', video)"
>
  {{ importedVideoKeys.has(key(video)) ? '已导入' : importingVideoKey === key(video) ? '导入中…' : '导入' }}
</button>
```

After a successful import, refresh tasks and derive imported state from the returned task list.

- [ ] **Step 4: Adjust the desktop split layout**

Increase the left workbench width enough for a 96x54 cover, multi-line title, author, and button. Reduce the right task area proportionally, retaining a minimum width that keeps task status/progress/actions visible. At the existing responsive breakpoint, stack panels instead of allowing horizontal overflow.

- [ ] **Step 5: Run collection and style tests and verify GREEN**

Run: `npm test -- src/App.test.ts src/styles.test.ts`

Working directory: `frontend`

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

```powershell
git add frontend/src/components/PlatformSessions.vue frontend/src/App.vue frontend/src/App.test.ts frontend/src/styles.css frontend/src/styles.test.ts
git commit -m "feat: import collection videos individually"
```

---

### Task 7: Auto-dismiss top-level notices after ten seconds

**Files:**
- Create: `frontend/src/composables/useTransientNotice.ts`
- Create: `frontend/src/composables/useTransientNotice.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.test.ts`

**Interfaces:**
- Produces: `useTransientNotice(durationMs = 10_000)` returning `message`, `show(value)`, and `clear()`.
- Consumes: all current assignments to the top-level `errorMessage`/operation notice.

- [ ] **Step 1: Write failing fake-timer tests**

```ts
it('clears a notice ten seconds after the latest show call', () => {
  vi.useFakeTimers()
  const notice = useTransientNotice()
  notice.show('第一个错误')
  vi.advanceTimersByTime(9_000)
  notice.show('第二个错误')
  vi.advanceTimersByTime(9_999)
  expect(notice.message.value).toBe('第二个错误')
  vi.advanceTimersByTime(1)
  expect(notice.message.value).toBe('')
})
```

Also mount/unmount a component and assert no timer callback mutates it after unmount.

- [ ] **Step 2: Run the composable test and verify RED**

Run: `npm test -- src/composables/useTransientNotice.test.ts`

Working directory: `frontend`

Expected: FAIL because the composable does not exist.

- [ ] **Step 3: Implement the composable and use it for top-level notices**

```ts
export function useTransientNotice(durationMs = 10_000) {
  const message = ref('')
  let timer: ReturnType<typeof setTimeout> | null = null
  const clear = () => { if (timer) clearTimeout(timer); timer = null; message.value = '' }
  const show = (value: string) => {
    if (timer) clearTimeout(timer)
    message.value = value
    timer = value ? setTimeout(clear, durationMs) : null
  }
  onUnmounted(() => { if (timer) clearTimeout(timer) })
  return { message, show, clear }
}
```

Replace top-level error assignments with `showError(...)`. Do not change `task.error_message` rendering.

- [ ] **Step 4: Run notice and App tests and verify GREEN**

Run: `npm test -- src/composables/useTransientNotice.test.ts src/App.test.ts`

Working directory: `frontend`

Expected: all selected tests pass.

- [ ] **Step 5: Commit**

```powershell
git add frontend/src/composables/useTransientNotice.ts frontend/src/composables/useTransientNotice.test.ts frontend/src/App.vue frontend/src/App.test.ts
git commit -m "feat: expire operation notices after ten seconds"
```

---

### Task 8: Full verification, packaged smoke check, and installer rebuild

**Files:**
- Modify only if verification exposes a release-blocking defect.
- Verify: `packaging/backend-dist/video-transcript-backend.exe`
- Build: `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe`

**Interfaces:**
- Consumes: all prior task deliverables.
- Produces: a verified Windows installer containing the exact newly built backend.

- [ ] **Step 1: Run static diff and stale-feature scans**

Run:

```powershell
git diff --check
rg -n "fetch_subtitles\(|components\.fusion\.run|tab-platform|tab-fused|导入选中视频|本地模式" backend/app/pipeline/service.py frontend/src
```

Expected: no active pipeline/UI match for the disabled features; documentation/test fixtures may still mention them.

- [ ] **Step 2: Run the unified project checks**

Run: `.\scripts\test.ps1`

Expected: runtime tests, all backend tests, Ruff, all frontend tests, and frontend production build pass with exit code 0.

- [ ] **Step 3: Run full desktop checks**

Run:

```powershell
Push-Location desktop
npm test
npm run typecheck
npm run build
Pop-Location
```

Expected: all desktop tests pass; TypeScript checks and build exit 0.

- [ ] **Step 4: Stop the currently running development/package instance**

Resolve only processes whose executable path is inside `.runtime/build/release/video-transcript-workstation-desktop`, stop the app process tree, and verify no matching process remains. Do not stop unrelated Python, Electron, or browser processes.

- [ ] **Step 5: Build the installer**

Run: `.\scripts\build-desktop.ps1 -Installer`

Expected: exit code 0 and a fresh `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe`.

- [ ] **Step 6: Verify packaged backend identity**

Before removing staging, compare SHA-256 of:

```text
packaging/backend-dist/video-transcript-backend.exe
.runtime/build/release/win-unpacked/resources/backend/video-transcript-backend.exe
```

Expected: identical hashes. Record installer path, byte size, timestamp, and SHA-256.

- [ ] **Step 7: Run a packaged smoke test**

Launch only the staged app long enough to verify the backend health endpoint, ASR-only detail tabs, online-only optimization settings, collection cards, and universal delete buttons. Close the process tree after the smoke test. Do not make a paid optimization request without explicit confirmation.

- [ ] **Step 8: Remove only the verified staging directory**

Resolve `.runtime/build/release/win-unpacked`, verify its parent is the exact release directory and its leaf name is `win-unpacked`, then delete it. Keep the installer and blockmap.

- [ ] **Step 9: Final verification evidence**

Re-run focused backend optimization/pipeline/task tests and focused frontend tests, then `git diff --check`. Confirm `win-unpacked` is absent and the installer hash is unchanged.

- [ ] **Step 10: Route any release defect back through its owning task**

If verification changes production behavior, return to the task that owns that file, add a failing regression test, observe RED, apply the minimal fix, observe GREEN, and use that task's explicit `git add` list and commit message. When verification requires no code change, finish without an extra commit.

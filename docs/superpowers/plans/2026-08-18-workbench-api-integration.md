# Workbench API Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect the existing Vue three-column workbench to the completed import, task history, batch control, and retry APIs so its primary controls visibly work.

**Architecture:** Add one typed `fetch` wrapper in `frontend/src/api.ts` and keep page state in the existing `App.vue`. The page loads task history on mount, derives filtered views and counts locally, refreshes authoritative task state after mutations, and displays short Chinese errors without exposing stack traces.

**Tech Stack:** Vue 3.5, TypeScript 5.9, Vite 7, Vitest 3, Vue Test Utils, browser Fetch API, FastAPI endpoints already present in the repository

## Global Constraints

- Do not start real media downloading, FFmpeg conversion, ASR, transcript loading, settings, exports, or favorites import in this batch.
- Do not download Whisper, CUDA components, models, browsers, or other large dependencies.
- Keep all generated caches, build outputs, database files, and temporary files under the E-drive project and its `.runtime` layout.
- Preserve the existing quiet three-column workbench; make only the styling additions required for functional task controls and responsive text.
- Use test-driven development: each production behavior must have a test that is observed failing for the expected reason before implementation.
- The frontend consumes the existing relative `/api` endpoints through the Vite proxy; no cloud service or paid API is used.
- User-visible errors must be concise Chinese messages and must not expose a technical stack trace or API key.

---

## File Structure

- Create `frontend/src/api.ts`: API response types, request helper, import/list/control functions, and user-facing error normalization.
- Create `frontend/src/api.test.ts`: focused contract tests for request paths, methods, bodies, query encoding, partial batch failures, and error normalization.
- Modify `frontend/src/App.vue`: task loading, import form, filters/search, selection, batch controls, retry, task list, and detail panel.
- Modify `frontend/src/App.test.ts`: user-level tests for loading, importing, validation, filtering, selection, batch actions, retry, details, and error display.
- Modify `frontend/src/styles.css`: restrained task rows, progress, status, error, loading, and detail presentation while preserving the existing layout.

### Task 1: Typed Frontend API Client

**Files:**
- Create: `frontend/src/api.ts`
- Create: `frontend/src/api.test.ts`

**Interfaces:**
- Consumes: existing endpoints `GET /api/tasks`, `POST /api/videos/import`, `POST /api/tasks/{id}/retry`, and `POST /api/task-batches/{command}?ids=...`.
- Produces: `TaskItem`, `TaskStatus`, `BatchCommand`, `listTasks(): Promise<TaskItem[]>`, `importVideos(urls: string[]): Promise<void>`, `controlBatch(command: BatchCommand, ids: number[]): Promise<BatchResult>`, and `retryTask(id: number): Promise<void>`.

- [ ] **Step 1: Write failing API contract tests**

Create `frontend/src/api.test.ts` with a restored `fetch` stub for each test. Assert that list, import, batch control, retry, JSON error details, network failures, and partial batch failures use the expected public behavior:

```ts
import { afterEach, describe, expect, it, vi } from 'vitest'
import { controlBatch, importVideos, listTasks, retryTask } from './api'

afterEach(() => vi.unstubAllGlobals())

function response(body: unknown, ok = true, status = 200) {
  return Promise.resolve({ ok, status, json: () => Promise.resolve(body) } as Response)
}

describe('workbench API', () => {
  it('loads task items', async () => {
    const fetchMock = vi.fn(() => response({ items: [{ id: 7, status: 'waiting' }] }))
    vi.stubGlobal('fetch', fetchMock)
    expect(await listTasks()).toEqual([{ id: 7, status: 'waiting' }])
    expect(fetchMock).toHaveBeenCalledWith('/api/tasks', expect.objectContaining({ headers: { Accept: 'application/json' } }))
  })

  it('imports the supplied links as JSON', async () => {
    const fetchMock = vi.fn(() => response({ items: [] }))
    vi.stubGlobal('fetch', fetchMock)
    await importVideos(['https://www.bilibili.com/video/BV1abCDefGhI'])
    expect(fetchMock).toHaveBeenCalledWith('/api/videos/import', expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ urls: ['https://www.bilibili.com/video/BV1abCDefGhI'] }),
    }))
  })

  it('encodes batch ids and reports partial failures', async () => {
    vi.stubGlobal('fetch', vi.fn(() => response({ succeeded: [1], failed: [{ id: 2, error: 'cannot pause waiting task' }] })))
    await expect(controlBatch('pause', [1, 2])).rejects.toThrow('1 个任务操作失败：cannot pause waiting task')
  })

  it('retries one task', async () => {
    const fetchMock = vi.fn(() => response({ id: 8, status: 'waiting' }))
    vi.stubGlobal('fetch', fetchMock)
    await retryTask(8)
    expect(fetchMock).toHaveBeenCalledWith('/api/tasks/8/retry', expect.objectContaining({ method: 'POST' }))
  })

  it('shows backend details and a friendly network error', async () => {
    vi.stubGlobal('fetch', vi.fn(() => response({ detail: '链接不受支持' }, false, 400)))
    await expect(importVideos(['bad'])).rejects.toThrow('链接不受支持')
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    await expect(listTasks()).rejects.toThrow('无法连接本机后端，请确认应用服务已经启动')
  })
})
```

- [ ] **Step 2: Run the API tests and verify RED**

Run: `Set-Location frontend; npm test -- src/api.test.ts`

Expected: FAIL because `./api` does not exist.

- [ ] **Step 3: Implement the minimal typed API client**

Create `frontend/src/api.ts` with the exact public types and functions below. `request` translates failed HTTP responses and network failures into short Chinese errors; `controlBatch` checks the successful HTTP response for item-level failures.

```ts
export type TaskStatus = 'waiting' | 'processing' | 'paused' | 'success' | 'failed' | 'cancelled'
export type BatchCommand = 'start' | 'pause' | 'cancel'

export interface TaskItem {
  id: number
  video_id: string
  platform: 'bilibili' | 'douyin'
  title: string
  author: string | null
  status: TaskStatus
  progress: number
  current_stage: string | null
  error_message: string | null
  retry_count: number
}

interface BatchFailure { id: number; error: string }
export interface BatchResult { succeeded: number[]; failed: BatchFailure[] }

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let result: Response
  try {
    result = await fetch(path, {
      ...init,
      headers: { Accept: 'application/json', ...init.headers },
    })
  } catch {
    throw new Error('无法连接本机后端，请确认应用服务已经启动')
  }
  const body = await result.json().catch(() => ({})) as { detail?: string }
  if (!result.ok) throw new Error(body.detail || '操作失败，请稍后重试')
  return body as T
}

export async function listTasks(): Promise<TaskItem[]> {
  return (await request<{ items: TaskItem[] }>('/api/tasks')).items
}

export async function importVideos(urls: string[]): Promise<void> {
  await request('/api/videos/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ urls }),
  })
}

export async function controlBatch(command: BatchCommand, ids: number[]): Promise<BatchResult> {
  const result = await request<BatchResult>(`/api/task-batches/${command}?ids=${ids.join(',')}`, { method: 'POST' })
  if (result.failed.length) {
    throw new Error(`${result.failed.length} 个任务操作失败：${result.failed[0].error}`)
  }
  return result
}

export async function retryTask(id: number): Promise<void> {
  await request(`/api/tasks/${id}/retry`, { method: 'POST' })
}
```

- [ ] **Step 4: Run API tests and verify GREEN**

Run: `Set-Location frontend; npm test -- src/api.test.ts`

Expected: all tests in `src/api.test.ts` PASS with no warnings.

- [ ] **Step 5: Commit the API client**

```powershell
git add frontend/src/api.ts frontend/src/api.test.ts
git commit -m "feat: add workbench API client"
```

### Task 2: Load, Search, Filter, and Import Tasks

**Files:**
- Modify: `frontend/src/App.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/styles.css`

**Interfaces:**
- Consumes: `TaskItem`, `listTasks()`, and `importVideos(urls)` from `frontend/src/api.ts`.
- Produces: a page that loads history on mount, renders task metadata, filters by status and search text, imports trimmed non-empty lines, selects a task for details, and exposes errors through `[role="alert"]`.

- [ ] **Step 1: Write failing page loading and importing tests**

Replace the current single shell test with imports mocked at module level and tests covering history loading, task details, filtering/search, link splitting, refresh after import, empty input, and load/import errors. Use `flushPromises()` after each asynchronous user action:

```ts
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.vue'
import * as api from './api'

vi.mock('./api', async (load) => {
  const actual = await load<typeof import('./api')>()
  return { ...actual, listTasks: vi.fn(), importVideos: vi.fn(), controlBatch: vi.fn(), retryTask: vi.fn() }
})

const waitingTask = {
  id: 1, video_id: 'BV1abCDefGhI', platform: 'bilibili' as const,
  title: '测试视频', author: '测试作者', status: 'waiting' as const,
  progress: 0, current_stage: null, error_message: null, retry_count: 0,
}

beforeEach(() => {
  vi.mocked(api.listTasks).mockReset().mockResolvedValue([waitingTask])
  vi.mocked(api.importVideos).mockReset().mockResolvedValue(undefined)
  vi.mocked(api.controlBatch).mockReset().mockResolvedValue({ succeeded: [], failed: [] })
  vi.mocked(api.retryTask).mockReset().mockResolvedValue(undefined)
})

describe('workstation', () => {
  it('loads task history and shows selected task details', async () => {
    const wrapper = mount(App)
    await flushPromises()
    expect(wrapper.text()).toContain('测试视频')
    expect(wrapper.text()).toContain('测试作者')
    expect(wrapper.text()).toContain('等待中')
    await wrapper.get('[data-testid="task-row-1"]').trigger('click')
    expect(wrapper.get('[data-testid="task-detail"]').text()).toContain('BV1abCDefGhI')
  })

  it('filters tasks by status and search text', async () => {
    vi.mocked(api.listTasks).mockResolvedValue([
      waitingTask,
      { ...waitingTask, id: 2, title: '抖音示例', platform: 'douyin', status: 'failed', error_message: '下载失败' },
    ])
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="filter-failed"]').trigger('click')
    expect(wrapper.text()).toContain('抖音示例')
    expect(wrapper.text()).not.toContain('测试视频')
    await wrapper.get('[aria-label="搜索视频"]').setValue('不存在')
    expect(wrapper.text()).toContain('没有符合条件的任务')
  })

  it('imports trimmed non-empty links and refreshes history', async () => {
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('#video-links').setValue(' https://b23.tv/abc \n\nhttps://v.douyin.com/xyz ')
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    await flushPromises()
    expect(api.importVideos).toHaveBeenCalledWith(['https://b23.tv/abc', 'https://v.douyin.com/xyz'])
    expect(api.listTasks).toHaveBeenCalledTimes(2)
    expect((wrapper.get('#video-links').element as HTMLTextAreaElement).value).toBe('')
  })

  it('rejects empty input without calling the backend', async () => {
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    expect(api.importVideos).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alert"]').text()).toBe('请先粘贴至少一个视频链接')
  })

  it('shows a friendly API error and keeps entered links', async () => {
    vi.mocked(api.importVideos).mockRejectedValue(new Error('链接不受支持'))
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('#video-links').setValue('https://example.com/video')
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('链接不受支持')
    expect((wrapper.get('#video-links').element as HTMLTextAreaElement).value).toContain('example.com')
  })
})
```

- [ ] **Step 2: Run the page tests and verify RED**

Run: `Set-Location frontend; npm test -- src/App.test.ts`

Expected: FAIL because the static shell never loads tasks, does not bind input state, and has no task rows or error region.

- [ ] **Step 3: Implement history, derived views, import, and details**

Modify `frontend/src/App.vue` to import Vue reactivity and the API functions, define status/filter labels, and add these state transitions:

```ts
import { computed, onMounted, ref } from 'vue'
import { importVideos, listTasks, type TaskItem, type TaskStatus } from './api'

const links = ref('')
const tasks = ref<TaskItem[]>([])
const selectedIds = ref<number[]>([])
const detailId = ref<number | null>(null)
const activeFilter = ref<TaskStatus | 'all'>('all')
const search = ref('')
const loading = ref(true)
const importing = ref(false)
const errorMessage = ref('')

const visibleTasks = computed(() => tasks.value.filter((task) => {
  const matchesStatus = activeFilter.value === 'all' || task.status === activeFilter.value
  const query = search.value.trim().toLocaleLowerCase()
  const matchesSearch = !query || `${task.title} ${task.author || ''}`.toLocaleLowerCase().includes(query)
  return matchesStatus && matchesSearch
}))
const detailTask = computed(() => tasks.value.find((task) => task.id === detailId.value) || null)

async function refreshTasks() {
  try {
    tasks.value = await listTasks()
    selectedIds.value = selectedIds.value.filter((id) => tasks.value.some((task) => task.id === id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '加载任务失败'
  } finally {
    loading.value = false
  }
}

async function submitLinks() {
  const urls = links.value.split(/\r?\n/).map((value) => value.trim()).filter(Boolean)
  if (!urls.length) {
    errorMessage.value = '请先粘贴至少一个视频链接'
    return
  }
  importing.value = true
  errorMessage.value = ''
  try {
    await importVideos(urls)
    links.value = ''
    await refreshTasks()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导入失败，请稍后重试'
  } finally {
    importing.value = false
  }
}

onMounted(refreshTasks)
```

Replace static counts and empty content with `v-model` bindings, loading/filtered empty states, clickable rows named `data-testid="task-row-${task.id}"`, and a `data-testid="task-detail"` detail panel. Render `title`, fallback author `未知作者`, platform label, translated status, rounded percentage `Math.round(task.progress * 100)`, stage, retry count, video ID, and error message. Keep transcript copy explicit: `文字稿内容将在后续处理管线接通后显示。`

Modify `frontend/src/styles.css` to add stable styles for `.notice-error`, `.task-list`, `.task-row`, `.task-main`, `.task-meta`, `.status-badge`, `.progress-track`, `.progress-value`, `.task-error`, `.detail-content`, and disabled buttons. Use the existing neutral gray, green, red, and amber colors, an 8px-or-less radius, and no decorative gradients.

- [ ] **Step 4: Run page and API tests and verify GREEN**

Run: `Set-Location frontend; npm test -- src/App.test.ts src/api.test.ts`

Expected: both files PASS; no Vue warnings appear.

- [ ] **Step 5: Commit loading and importing behavior**

```powershell
git add frontend/src/App.vue frontend/src/App.test.ts frontend/src/styles.css
git commit -m "feat: load and import workbench tasks"
```

### Task 3: Selection, Batch Controls, and Failed Retry

**Files:**
- Modify: `frontend/src/App.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/styles.css`

**Interfaces:**
- Consumes: `controlBatch(command, ids)` and `retryTask(id)` from `frontend/src/api.ts`, plus Task 2's `selectedIds`, `tasks`, `refreshTasks()`, and error region.
- Produces: checkbox task selection, disabled request-safe batch buttons, selection-preserving refresh, visible partial-failure errors, and a failed-task retry button.

- [ ] **Step 1: Write failing interaction tests**

Append tests that verify no selection disables batch actions, checking a row enables them, each batch button sends selected IDs, controls are disabled while a request is pending, failed tasks can retry, and a batch error remains visible after the list refresh:

```ts
it('selects tasks and sends the selected ids to batch start', async () => {
  const wrapper = mount(App)
  await flushPromises()
  const start = wrapper.get('[data-testid="batch-start"]')
  expect((start.element as HTMLButtonElement).disabled).toBe(true)
  await wrapper.get('[data-testid="task-select-1"]').setValue(true)
  expect((start.element as HTMLButtonElement).disabled).toBe(false)
  await start.trigger('click')
  await flushPromises()
  expect(api.controlBatch).toHaveBeenCalledWith('start', [1])
  expect(api.listTasks).toHaveBeenCalledTimes(2)
})

it.each([
  ['pause', 'batch-pause'],
  ['cancel', 'batch-cancel'],
] as const)('runs the %s batch command', async (command, testId) => {
  const wrapper = mount(App)
  await flushPromises()
  await wrapper.get('[data-testid="task-select-1"]').setValue(true)
  await wrapper.get(`[data-testid="${testId}"]`).trigger('click')
  await flushPromises()
  expect(api.controlBatch).toHaveBeenCalledWith(command, [1])
})

it('disables controls while a batch request is running', async () => {
  let resolveRequest!: (value: { succeeded: number[]; failed: [] }) => void
  vi.mocked(api.controlBatch).mockReturnValue(new Promise((resolve) => { resolveRequest = resolve }))
  const wrapper = mount(App)
  await flushPromises()
  await wrapper.get('[data-testid="task-select-1"]').setValue(true)
  await wrapper.get('[data-testid="batch-start"]').trigger('click')
  expect((wrapper.get('[data-testid="batch-start"]').element as HTMLButtonElement).disabled).toBe(true)
  resolveRequest({ succeeded: [1], failed: [] })
  await flushPromises()
})

it('retries a failed task and refreshes history', async () => {
  vi.mocked(api.listTasks).mockResolvedValue([{ ...waitingTask, status: 'failed', error_message: '下载失败' }])
  const wrapper = mount(App)
  await flushPromises()
  await wrapper.get('[data-testid="retry-1"]').trigger('click')
  await flushPromises()
  expect(api.retryTask).toHaveBeenCalledWith(1)
  expect(api.listTasks).toHaveBeenCalledTimes(2)
})

it('shows a partial batch failure after refreshing successful items', async () => {
  vi.mocked(api.controlBatch).mockRejectedValue(new Error('1 个任务操作失败：状态不允许'))
  const wrapper = mount(App)
  await flushPromises()
  await wrapper.get('[data-testid="task-select-1"]').setValue(true)
  await wrapper.get('[data-testid="batch-start"]').trigger('click')
  await flushPromises()
  expect(api.listTasks).toHaveBeenCalledTimes(2)
  expect(wrapper.get('[role="alert"]').text()).toContain('1 个任务操作失败')
})
```

- [ ] **Step 2: Run interaction tests and verify RED**

Run: `Set-Location frontend; npm test -- src/App.test.ts`

Expected: FAIL because the task checkboxes, batch handlers, request locks, and retry button do not exist yet.

- [ ] **Step 3: Implement batch controls and retry**

Extend `frontend/src/App.vue` with operation state and handlers:

```ts
import { controlBatch, retryTask, type BatchCommand } from './api'

const batchBusy = ref(false)
const retryingId = ref<number | null>(null)

async function runBatch(command: BatchCommand) {
  if (!selectedIds.value.length || batchBusy.value) return
  batchBusy.value = true
  errorMessage.value = ''
  try {
    await controlBatch(command, selectedIds.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量操作失败'
  } finally {
    await refreshTasks()
    batchBusy.value = false
  }
}

async function runRetry(id: number) {
  if (retryingId.value !== null) return
  retryingId.value = id
  errorMessage.value = ''
  try {
    await retryTask(id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重试失败'
  } finally {
    await refreshTasks()
    retryingId.value = null
  }
}
```

Bind the top buttons to `runBatch('start' | 'pause' | 'cancel')`, give them `data-testid="batch-start|batch-pause|batch-cancel"`, and disable them when `selectedIds.length === 0 || batchBusy`. Add each row's checkbox with `data-testid="task-select-${task.id}"`, `:value="task.id"`, and `v-model="selectedIds"`; stop its click from changing row selection. Only failed tasks render `data-testid="retry-${task.id}"`, disabled while any retry is running. Show `正在操作…` or `重试中…` without changing control dimensions.

Add focus-visible, selected-row, checkbox, action-row, and disabled-state styles in `frontend/src/styles.css`. Ensure long titles and errors wrap and never overlap controls at desktop, 900px, and 640px breakpoints.

- [ ] **Step 4: Run focused frontend tests and verify GREEN**

Run: `Set-Location frontend; npm test -- src/App.test.ts src/api.test.ts`

Expected: all frontend tests PASS with no warnings.

- [ ] **Step 5: Run the production frontend build**

Run: `Set-Location frontend; npm run build`

Expected: TypeScript and Vite finish successfully and write only `frontend/dist` under the E-drive project.

- [ ] **Step 6: Commit task controls**

```powershell
git add frontend/src/App.vue frontend/src/App.test.ts frontend/src/styles.css
git commit -m "feat: connect workbench task controls"
```

### Task 4: Full Regression and Manual Workbench Verification

**Files:**
- Modify only if a regression test exposes a defect in files already listed above.

**Interfaces:**
- Consumes: the completed frontend and existing FastAPI backend.
- Produces: verified frontend tests/build, backend regression, runtime policy checks, and a locally accessible workbench URL.

- [ ] **Step 1: Run the full repository verification**

Run from project root: `pwsh -NoProfile -File scripts/test.ps1`

Expected: runtime storage tests, backend tests, Ruff, frontend tests, and frontend build all PASS. The previously established backend count is at least 152 tests; report the actual count rather than assuming it.

- [ ] **Step 2: Start backend and frontend using project-local runtime paths**

Use the repository startup scripts if present; otherwise start the existing `.venv` FastAPI process on `127.0.0.1:8000` and `npm run dev` on an available localhost port. Keep `TEMP`, `TMP`, package caches, and generated files pointing inside `.runtime`.

Expected: both processes remain running and Vite prints a localhost URL, normally `http://127.0.0.1:5173/`.

- [ ] **Step 3: Verify the running workbench without platform access**

Open the local workbench and verify: three columns render; history request completes; an empty import shows Chinese validation; existing rows can be selected; available controls make API requests; right-side detail selection works; browser console has no uncaught errors. Do not claim Bilibili/Douyin download or ASR works from this check.

- [ ] **Step 4: Commit any verification-only fixes**

If no fixes were required, do not create an empty commit. If a test-first fix was required:

```powershell
git add frontend/src/App.vue frontend/src/App.test.ts frontend/src/api.ts frontend/src/api.test.ts frontend/src/styles.css
git commit -m "fix: harden workbench API integration"
```

## Self-Review Record

- Spec coverage: all behaviors in `docs/superpowers/specs/2026-08-17-workbench-api-integration-design.md` map to Tasks 1-4; transcript bodies and real processing remain explicitly out of scope.
- Placeholder scan: no `TBD`, `TODO`, “implement later”, unspecified error handling, or undefined cross-task functions remain.
- Type consistency: API uses backend values `waiting`, `processing`, `paused`, `success`, `failed`, `cancelled`; `progress` remains a backend float from 0 to 1 and is converted only for display; batch commands are exactly `start`, `pause`, and `cancel`.
- Storage review: no dependency or model installation is planned, and all test/build output stays inside the E-drive workspace and `.runtime` paths.

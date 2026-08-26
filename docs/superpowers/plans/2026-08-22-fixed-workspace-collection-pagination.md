# Fixed Workspace and Collection Pagination Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将首页改为无页面级滚动的三栏桌面工作区，并为平台收藏视频增加每页 10 条、跨页保留勾选的分页功能。

**Architecture:** 沿用现有收藏视频后端接口的 `page` 与 `page_size`，前端 API 改为保留响应分页元数据；`PlatformSessions` 管理当前收藏夹、页码和以视频键索引的跨页选择。首页网格删除右侧详情栏，任务点击统一进入已有独立详情页，局部列表承担各自滚动。

**Tech Stack:** Vue 3、TypeScript、Vitest、Vue Test Utils、CSS Grid、Vite、Electron。

## Global Constraints

- 收藏视频每页固定 10 条。
- 翻页时保留勾选；成功导入、切换平台或收藏夹时清空。
- 深色导航栏约 90px，平台收藏栏使用 `clamp(360px, 24vw, 420px)`，任务栏占满剩余宽度。
- 首页删除最右侧详情栏，窗口本身不得出现滚动条，只允许局部内容区滚动。
- 不下载 Whisper、CUDA、Ollama、Chromium 或其他大型模型。

---

### Task 1: Preserve collection page metadata in the frontend API

**Files:**
- Modify: `frontend/src/api.ts`
- Test: `frontend/src/api.test.ts`

**Interfaces:**
- Produces: `CollectionVideoPage { items, page, page_size }`
- Produces: `listCollectionVideos(platform, collectionId, page?, pageSize?): Promise<CollectionVideoPage>`

- [ ] **Step 1: Write the failing API test**

Change the collection response fixture to include `page` and `page_size`, then assert the complete object is returned:

```ts
const collectionPage = { items: [collectionVideo], page: 2, page_size: 10 }
expect(await listCollectionVideos('bilibili', '12', 2, 10)).toEqual(collectionPage)
```

- [ ] **Step 2: Run the test and verify RED**

Run: `npm test -- --run src/api.test.ts`

Expected: FAIL because the current function returns only `response.items`.

- [ ] **Step 3: Add the response type and return it unchanged**

```ts
export interface CollectionVideoPage {
  items: CollectionVideo[]
  page: number
  page_size: number
}

export async function listCollectionVideos(...): Promise<CollectionVideoPage> {
  return request<CollectionVideoPage>(url)
}
```

- [ ] **Step 4: Run the targeted test and verify GREEN**

Run: `npm test -- --run src/api.test.ts`

Expected: the API test file passes.

### Task 2: Add collection pagination with cross-page selection

**Files:**
- Modify: `frontend/src/components/PlatformSessions.vue`
- Test: `frontend/src/App.test.ts`

**Interfaces:**
- Consumes: `CollectionVideoPage` and `listCollectionVideos(platform, collectionId, page, 10)` from Task 1.
- Produces: pagination controls with test IDs `collection-page-previous` and `collection-page-next`.
- Produces: selection storage keyed by `${platform}:${video_id}`.

- [ ] **Step 1: Write failing pagination and cross-page-selection tests**

Add a test that logs in, returns a B站 collection with `count: 12`, opens page 1, selects a video, opens page 2, selects another video and imports:

```ts
expect(api.listCollectionVideos).toHaveBeenLastCalledWith('bilibili', 'favorite', 2, 10)
expect(wrapper.get('[aria-label="收藏夹分页"]').text()).toContain('第 2 / 2 页')
expect(api.importCollectionVideos).toHaveBeenCalledWith('bilibili', [firstVideo, secondVideo])
```

Also assert page navigation does not uncheck the first item, while changing collection or platform clears the selection count.

- [ ] **Step 2: Run the targeted component test and verify RED**

Run: `npm test -- --run src/App.test.ts`

Expected: FAIL because collection pagination controls and cross-page selected video storage do not exist.

- [ ] **Step 3: Implement page and selection state**

Add `activeCollection`, `collectionPage`, `collectionTotalPages`, and a `Map<string, CollectionVideo>`-backed selection. Implement:

```ts
const collectionPageSize = 10
const collectionTotalPages = computed(() =>
  activeCollection.value?.count == null
    ? null
    : Math.max(1, Math.ceil(activeCollection.value.count / collectionPageSize)),
)

async function changeCollectionPage(page: number) {
  if (!activeCollection.value || page < 1) return
  await loadCollectionPage(activeCollection.value, page)
}
```

Use explicit checkbox `checked` and `@change` handling so changing `videos` does not discard earlier selections. `importSelected` must submit `Array.from(selectedVideos.values())` and only clear on success.

- [ ] **Step 4: Add pagination UI**

Render below the current page list:

```vue
<nav v-if="activeCollection" class="collection-pagination" aria-label="收藏夹分页">
  <button data-testid="collection-page-previous">上一页</button>
  <span>第 {{ collectionPage }}<template v-if="collectionTotalPages"> / {{ collectionTotalPages }}</template> 页</span>
  <button data-testid="collection-page-next">下一页</button>
</nav>
```

Disable previous/next during requests and at known boundaries. For unknown totals, disable next when the returned page has fewer than 10 items.

- [ ] **Step 5: Run the targeted test and verify GREEN**

Run: `npm test -- --run src/App.test.ts`

Expected: pagination, selection retention, clearing and import assertions pass.

### Task 3: Convert the workbench to a fixed three-column layout

**Files:**
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/styles.css`
- Test: `frontend/src/App.test.ts`

**Interfaces:**
- Consumes: existing `openTaskDetail(taskId)` and `TaskDetailView` route.
- Produces: workspace regions `navigation-rail`, `left-panel`, and `center-panel`; no `right-panel`.

- [ ] **Step 1: Replace the existing region test with a failing three-column assertion**

```ts
expect(wrapper.get('[data-testid="navigation-rail"]').exists()).toBe(true)
expect(wrapper.get('[data-testid="left-panel"]').exists()).toBe(true)
expect(wrapper.get('[data-testid="center-panel"]').exists()).toBe(true)
expect(wrapper.find('[data-testid="right-panel"]').exists()).toBe(false)
```

Update task-click tests to expect navigation to `/tasks/:id` and `task-detail-page`, including failed or waiting tasks that previously used the inline right panel.

- [ ] **Step 2: Run the targeted test and verify RED**

Run: `npm test -- --run src/App.test.ts`

Expected: FAIL because the right panel still renders and non-completed tasks do not open the independent detail route.

- [ ] **Step 3: Remove the right panel and route all task detail clicks**

Delete the `<aside class="right-panel">` block. Keep `detailId` for the independent detail route and transcript loading, but change the click handler to:

```ts
function selectDetail(taskId: number) {
  if (detailId.value !== taskId && transcriptDirty.value && !window.confirm(message)) return
  detailId.value = taskId
  currentRoute.value = openTaskDetail(taskId)
}
```

Remove inline selected-row styling that exists only to identify the deleted right panel.

- [ ] **Step 4: Implement fixed viewport and local scrolling**

Set the shell and workspace chain to fixed viewport sizing and hidden page overflow. Change the grid to:

```css
.workspace {
  grid-template-columns: 90px clamp(360px, 24vw, 420px) minmax(0, 1fr);
  min-height: 0;
  overflow: hidden;
}
```

Set the navigation rail to `overflow: hidden`; make `.left-panel` itself hidden and its active `.tool-panel`, `.collection-list`, and `.collection-videos` participate in a bounded flex/grid height. Keep `.task-list` as the center panel's only scrollable body and the task pagination fixed at its bottom. Remove `.right-panel` selectors and responsive rules that restore whole-workspace scrolling.

- [ ] **Step 5: Run targeted tests and production build**

Run: `npm test -- --run src/App.test.ts`

Expected: all App tests pass.

Run: `npm run build`

Expected: Vite production build exits 0.

### Task 4: Full regression, desktop build, package, and installed-app verification

**Files:**
- Verify: `frontend/`, `backend/`, `desktop/`
- Output: `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe`

**Interfaces:**
- Consumes: completed frontend source and existing packaging scripts.
- Produces: tested Windows installer and installed-app health result.

- [ ] **Step 1: Run complete automated tests**

Run backend with a project-local temporary directory:

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp=.runtime\pytest-final-verification
```

Run `npm test` in both `frontend` and `desktop`, then run `npm run typecheck` and `npm run build` in `desktop`.

Expected: all suites exit 0 with no failed tests.

- [ ] **Step 2: Build the Windows installer without downloading models or browsers**

Use the existing project packaging workflow and existing local dependencies only. Confirm no command invokes Whisper, CUDA, Ollama, Playwright browser download, or model download.

Expected: `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe` is regenerated.

- [ ] **Step 3: Install and smoke-test the packaged desktop application**

Install silently over the project-local installation target, start the desktop executable, detect its random backend port, call `/api/health`, and confirm the application window starts. Close only processes launched by this verification.

Expected: health returns `ok`, the desktop process starts, and no project-owned process remains after cleanup.

- [ ] **Step 4: Report artifact details**

Report the installer's absolute path, byte size, MiB size, SHA256, automated test totals, build results, and installed health/startup result.

# Manual Collection Loading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make platform switching clear stale collection content without reading the newly selected platform until the user clicks “读取收藏夹”.

**Architecture:** Keep `loadCollections` as the only function that calls collection APIs. Add a separate synchronous `switchCollectionPlatform` handler that only clears component-local collection, video, selection, and notice state, then bind the platform selector to that handler.

**Tech Stack:** Vue 3, TypeScript, Vitest, Vue Test Utils

## Global Constraints

- Switching between B站 and 抖音 must not call a collection API.
- Switching must clear the previous platform’s collection directory, video list, and selected videos.
- Only the “读取收藏夹” button may start collection loading.
- Login, QR login, first-directory opening after a manual read, and importing behavior remain unchanged.

---

### Task 1: Make collection loading explicitly manual

**Files:**
- Modify: `frontend/src/components/PlatformSessions.vue`
- Test: `frontend/src/App.test.ts`

**Interfaces:**
- Consumes: existing `activePlatform`, `collections`, `videos`, `selected`, `error`, and `loadCollections()` component state.
- Produces: `switchCollectionPlatform(): void`, used only by the collection platform selector’s `change` event.

- [x] **Step 1: Write the failing regression test**

Update the existing collection test so selecting 抖音 alone does not read, then clicking the button performs the read:

```ts
await wrapper.get('select[aria-label="收藏夹平台"]').setValue('douyin')
await flushPromises()

expect(api.listCollections).not.toHaveBeenCalled()
expect(api.listCollectionVideos).not.toHaveBeenCalled()

const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
await read!.trigger('click')
await flushPromises()

expect(api.listCollections).toHaveBeenCalledWith('douyin')
expect(api.listCollectionVideos).toHaveBeenCalledWith('douyin', 'default')
expect(wrapper.text()).toContain('抖音收藏视频')
```

Add a second assertion path that first loads a B站 collection, switches to 抖音, and verifies the B站 directory/video text is no longer rendered before any 抖音 request.

- [x] **Step 2: Run the focused test and verify it fails for the intended reason**

Run:

```powershell
$env:npm_config_cache=(Resolve-Path '..\.runtime\cache\npm').Path
npm test -- --run src/App.test.ts
```

Expected: the manual-loading test fails because changing the selector currently calls `listCollections('douyin')`.

- [x] **Step 3: Implement the minimal switch handler**

Add this function in `PlatformSessions.vue`:

```ts
function switchCollectionPlatform() {
  collections.value = []
  videos.value = []
  selected.value = []
  error.value = ''
}
```

Change the selector binding from:

```vue
<select v-model="activePlatform" aria-label="收藏夹平台" @change="loadCollections">
```

to:

```vue
<select v-model="activePlatform" aria-label="收藏夹平台" @change="switchCollectionPlatform">
```

- [x] **Step 4: Run focused and full frontend verification**

Run:

```powershell
$env:npm_config_cache=(Resolve-Path '..\.runtime\cache\npm').Path
npm test -- --run src/App.test.ts
npm test -- --run
npm run build
```

Expected: the focused test, all frontend tests, and the Vite production build pass.

- [x] **Step 5: Commit the implementation**

```powershell
git add frontend/src/components/PlatformSessions.vue frontend/src/App.test.ts docs/superpowers/plans/2026-08-20-manual-collection-loading.md
git commit -m "fix: require manual collection loading"
```

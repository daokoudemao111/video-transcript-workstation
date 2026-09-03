<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'

import PlatformSessions from './components/PlatformSessions.vue'
import DesktopSetupWizard from './components/DesktopSetupWizard.vue'
import DesktopSettings from './components/DesktopSettings.vue'
import { desktopBridge } from './desktop'
import { useTaskPolling } from './composables/useTaskPolling'
import { useTransientNotice } from './composables/useTransientNotice'
import { openTaskDetail, readRoute, returnToWorkbench } from './router'
import TaskDetailView from './views/TaskDetailView.vue'
import {
  controlBatch,
  deleteTask,
  generateOptimizedTranscript,
  getTranscript,
  importVideos,
  importCollectionVideos,
  listTasks,
  retryTask,
  type BatchCommand,
  type CollectionVideo,
  type TaskItem,
  type TaskStatus,
  type TranscriptDetail,
} from './api'

type TaskFilter = TaskStatus | 'all'
type SidebarTool = 'tasks' | 'import' | 'collections' | 'settings'

const filters: Array<{ value: TaskFilter; label: string }> = [
  { value: 'all', label: '全部任务' },
  { value: 'processing', label: '处理中' },
  { value: 'waiting', label: '等待中' },
  { value: 'paused', label: '已暂停' },
  { value: 'succeeded', label: '已完成' },
  { value: 'failed', label: '失败' },
  { value: 'cancelled', label: '已取消' },
]

const sidebarToolTitles: Record<SidebarTool, string> = {
  tasks: '任务筛选',
  import: '导入视频',
  collections: '平台收藏',
  settings: '软件设置',
}

const statusLabels: Record<TaskStatus, string> = {
  waiting: '等待中',
  processing: '处理中',
  paused: '已暂停',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const stageLabels: Record<string, string> = {
  download: '下载媒体',
  extract_audio: '提取音频',
  subtitles: '读取平台字幕',
  asr: '识别完整音频',
  merge: '融合字幕与识别结果',
  optimize: '整理文字稿',
  export: '生成导出文件',
}

const links = ref('')
const activeSidebarTool = ref<SidebarTool>('tasks')
const tasks = ref<TaskItem[]>([])
const selectedIds = ref<number[]>([])
const detailId = ref<number | null>(null)
const activeFilter = ref<TaskFilter>('all')
const search = ref('')
const loading = ref(true)
const syncError = ref('')
const importing = ref(false)
const batchBusy = ref(false)
const retryingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)
const importingVideoKey = ref<string | null>(null)
const currentPage = ref(1)
const totalTasks = ref(0)
const totalPages = ref(0)
const coverFailedIds = ref<Set<number>>(new Set())
const { message: errorMessage, show: showError, clear: clearError } = useTransientNotice()
const transcriptDetail = ref<TranscriptDetail | null>(null)
const transcriptLoading = ref(false)
const transcriptError = ref('')
const transcriptGenerating = ref(false)
const currentRoute = ref(readRoute())
const setupChecking = ref(Boolean(desktopBridge()))
const setupRequired = ref(false)
let refreshRequestId = 0
let transcriptRequestId = 0

const mutationBusy = computed(
  () =>
    importing.value ||
    batchBusy.value ||
    retryingId.value !== null ||
    deletingId.value !== null,
)

const visibleTasks = computed(() => tasks.value)
const importedVideoKeys = computed(() => new Set(tasks.value.map((task) => `${task.platform}:${task.video_id}`)))

const detailTask = computed(
  () => tasks.value.find((task) => task.id === detailId.value) || null,
)

function filterCount(filter: TaskFilter) {
  return filter === activeFilter.value ? totalTasks.value : ''
}

function progressPercent(task: TaskItem) {
  return Math.max(0, Math.min(100, Math.round(task.progress * 100)))
}

function stageLabel(stage: string | null) {
  if (!stage) return '尚未开始'
  return stageLabels[stage] || stage
}

async function refreshTasks(
  options: { reportError?: boolean } = {},
): Promise<Error | null> {
  const requestId = ++refreshRequestId
  try {
    const result = await listTasks({
      page: currentPage.value,
      pageSize: 10,
      status: activeFilter.value === 'all' ? undefined : activeFilter.value,
      query: search.value.trim() || undefined,
    })
    if (requestId !== refreshRequestId) return null

    tasks.value = result.items
    currentPage.value = result.page
    totalTasks.value = result.total
    totalPages.value = result.total_pages
    selectedIds.value = selectedIds.value.filter((id) =>
      tasks.value.some((task) => task.id === id),
    )
    if (
      detailId.value !== null &&
      !tasks.value.some((task) => task.id === detailId.value) &&
      currentRoute.value.name !== 'task-detail'
    ) {
      detailId.value = null
    }
    return null
  } catch (error) {
    if (requestId !== refreshRequestId) return null

    const refreshError =
      error instanceof Error
        ? error
        : new Error('加载任务失败，请稍后重试')
    if (options.reportError !== false) {
      showError(refreshError.message)
    }
    return refreshError
  } finally {
    if (requestId === refreshRequestId) loading.value = false
  }
}

async function submitLinks() {
  const urls = links.value
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter(Boolean)
  if (!urls.length) {
    showError('请先粘贴至少一个视频链接')
    return
  }
  if (mutationBusy.value) return

  importing.value = true
  clearError()
  try {
    await importVideos(urls)
    links.value = ''
    await refreshTasks()
  } catch (error) {
    showError(error instanceof Error ? error.message : '导入失败，请稍后重试')
  } finally {
    importing.value = false
  }
}

async function importCollectionVideo(video: CollectionVideo) {
  const key = `${video.platform}:${video.video_id}`
  if (importingVideoKey.value || importedVideoKeys.value.has(key)) return
  importingVideoKey.value = key
  clearError()
  try {
    await importCollectionVideos(video.platform, [video])
    await refreshTasks()
  } catch (error) {
    showError(error instanceof Error ? error.message : '收藏视频导入失败')
  } finally {
    importingVideoKey.value = null
  }
}

async function runBatch(command: BatchCommand) {
  if (!selectedIds.value.length || mutationBusy.value) return

  batchBusy.value = true
  clearError()
  let operationError: string | null = null
  try {
    await controlBatch(command, selectedIds.value)
  } catch (error) {
    operationError =
      error instanceof Error ? error.message : '批量操作失败，请稍后重试'
  } finally {
    const refreshError = await refreshTasks({ reportError: false })
    if (operationError) {
      showError(refreshError
        ? `${operationError}；刷新任务列表失败：${refreshError.message}`
        : operationError)
    } else if (refreshError) {
      showError(`操作已提交，但刷新任务列表失败：${refreshError.message}`)
    }
    batchBusy.value = false
    poller.start(false)
  }
}

async function runRetry(id: number) {
  if (mutationBusy.value) return

  retryingId.value = id
  clearError()
  let operationError: string | null = null
  try {
    await retryTask(id)
  } catch (error) {
    operationError =
      error instanceof Error ? error.message : '重试失败，请稍后重试'
  } finally {
    const refreshError = await refreshTasks({ reportError: false })
    if (operationError) {
      showError(refreshError
        ? `${operationError}；刷新任务列表失败：${refreshError.message}`
        : operationError)
    } else if (refreshError) {
      showError(`重试已提交，但刷新任务列表失败：${refreshError.message}`)
    }
    retryingId.value = null
    poller.start(false)
  }
}

async function runDelete(id: number) {
  if (mutationBusy.value) return
  const task = tasks.value.find((item) => item.id === id)
  const message = task?.status === 'processing'
    ? '将先停止正在处理的任务，再彻底删除文字稿和本机媒体文件。此操作无法撤销，确定删除吗？'
    : '将彻底删除这个任务、文字稿和本机媒体文件，此操作无法撤销。确定删除吗？'
  if (!window.confirm(message)) {
    return
  }

  deletingId.value = id
  clearError()
  try {
    await deleteTask(id)
    selectedIds.value = selectedIds.value.filter((taskId) => taskId !== id)
    if (detailId.value === id) detailId.value = null
    if (tasks.value.length === 1 && currentPage.value > 1) {
      currentPage.value -= 1
    }
    await refreshTasks()
  } catch (error) {
    showError(error instanceof Error ? error.message : '删除失败，请稍后重试')
  } finally {
    deletingId.value = null
  }
}

async function changePage(page: number) {
  if (page < 1 || page > totalPages.value || page === currentPage.value) return
  currentPage.value = page
  selectedIds.value = []
  detailId.value = null
  await refreshTasks()
}

function markCoverFailed(taskId: number) {
  coverFailedIds.value = new Set([...coverFailedIds.value, taskId])
}

function coverSource(url: string) {
  try {
    const parsed = new URL(url)
    if (
      parsed.protocol === 'http:' &&
      (parsed.hostname === 'hdslb.com' || parsed.hostname.endsWith('.hdslb.com'))
    ) {
      parsed.protocol = 'https:'
      return parsed.toString()
    }
  } catch {
    return url
  }
  return url
}

async function loadTranscript(taskId: number | null = detailId.value, background = false) {
  const requestId = ++transcriptRequestId
  transcriptError.value = ''
  if (taskId === null) {
    transcriptDetail.value = null
    transcriptLoading.value = false
    return
  }
  transcriptLoading.value = !background || transcriptDetail.value?.task_id !== taskId
  try {
    const detail = await getTranscript(taskId)
    if (requestId === transcriptRequestId && detailId.value === taskId) {
      transcriptDetail.value = detail
    }
  } catch (error) {
    if (requestId === transcriptRequestId && detailId.value === taskId) {
      transcriptError.value =
        error instanceof Error ? error.message : '读取文字稿失败，请稍后重试'
    }
  } finally {
    if (requestId === transcriptRequestId) transcriptLoading.value = false
  }
}

function selectDetail(taskId: number) {
  detailId.value = taskId
  currentRoute.value = openTaskDetail(taskId)
}

function closeDetailPage() {
  currentRoute.value = returnToWorkbench()
}

function syncRoute() {
  currentRoute.value = readRoute()
  if (currentRoute.value.name === 'task-detail') {
    detailId.value = currentRoute.value.taskId
  }
}

async function generateTranscript() {
  if (detailId.value === null || transcriptGenerating.value) return
  const taskId = detailId.value
  transcriptGenerating.value = true
  transcriptError.value = ''
  try {
    await generateOptimizedTranscript(taskId)
    await loadTranscript(taskId)
  } catch (error) {
    transcriptError.value =
      error instanceof Error ? error.message : '生成优化稿失败，请稍后重试'
  } finally {
    transcriptGenerating.value = false
  }
}

async function pollingRefresh() {
  const failure = await refreshTasks({ reportError: false })
  syncError.value = failure ? `暂时无法获取最新任务状态，正在自动重新连接；当前显示为上次结果。${failure.message}` : ''
  if (failure) throw failure
  if (detailId.value !== null) await loadTranscript(detailId.value, true)
}

const poller = useTaskPolling(
  pollingRefresh,
  () => tasks.value.some((task) => task.status === 'processing' || task.status === 'waiting'),
  2000,
  10000,
)

watch(detailId, (taskId) => void loadTranscript(taskId))
watch([activeFilter, search], () => {
  currentPage.value = 1
  selectedIds.value = []
  detailId.value = null
  void refreshTasks()
})
onMounted(async () => {
  const desktop = desktopBridge()
  if (desktop) {
    try {
      setupRequired.value = !(await desktop.getSetupState()).setupComplete
    } catch {
      setupRequired.value = true
    } finally {
      setupChecking.value = false
    }
    if (setupRequired.value) return
  }
  window.addEventListener('popstate', syncRoute)
  if (currentRoute.value.name === 'task-detail') {
    detailId.value = currentRoute.value.taskId
  }
  poller.start()
})
onUnmounted(() => window.removeEventListener('popstate', syncRoute))

function finishDesktopSetup() {
  window.location.reload()
}
</script>

<template>
  <div v-if="setupChecking" class="setup-loading">正在读取桌面设置…</div>
  <DesktopSetupWizard v-else-if="setupRequired" @complete="finishDesktopSetup" />
  <TaskDetailView
    v-else-if="currentRoute.name === 'task-detail'"
    :task="detailTask"
    :detail="transcriptDetail"
    :loading="transcriptLoading"
    :error="transcriptError"
    :generating="transcriptGenerating"
    @back="closeDetailPage"
    @generate="generateTranscript"
  />

  <div v-else class="app-shell">
    <header class="topbar" data-testid="top-actions">
      <div class="brand">
        <span class="brand-mark">稿</span>
        <span>视频文字稿</span>
      </div>
      <div class="batch-actions" aria-label="批量操作">
        <button
          class="button button-primary"
          data-testid="batch-start"
          type="button"
          :disabled="selectedIds.length === 0 || mutationBusy"
          @click="runBatch('start')"
        >
          {{ batchBusy ? '正在操作…' : '批量开始' }}
        </button>
        <button
          class="button"
          data-testid="batch-pause"
          type="button"
          :disabled="selectedIds.length === 0 || mutationBusy"
          @click="runBatch('pause')"
        >
          暂停
        </button>
        <button
          class="button button-danger"
          data-testid="batch-cancel"
          type="button"
          :disabled="selectedIds.length === 0 || mutationBusy"
          @click="runBatch('cancel')"
        >
          取消
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="global-notice notice-error" role="alert">
      {{ errorMessage }}
    </p>
    <p v-else-if="syncError" class="global-notice notice-error" role="status">{{ syncError }}</p>

    <main class="workspace">
      <nav class="navigation-rail" data-testid="navigation-rail" aria-label="工作台导航">
        <button
          class="rail-button"
          :class="{ active: activeSidebarTool === 'tasks' }"
          data-testid="nav-tasks"
          type="button"
          title="任务筛选"
          @click="activeSidebarTool = 'tasks'"
        >
          <span class="rail-glyph" aria-hidden="true">任</span>
          <span>任务</span>
        </button>
        <button
          class="rail-button"
          :class="{ active: activeSidebarTool === 'import' }"
          data-testid="nav-import"
          type="button"
          title="导入链接"
          @click="activeSidebarTool = 'import'"
        >
          <span class="rail-glyph" aria-hidden="true">链</span>
          <span>导入</span>
        </button>
        <button
          class="rail-button"
          :class="{ active: activeSidebarTool === 'collections' }"
          data-testid="nav-collections"
          type="button"
          title="平台收藏"
          @click="activeSidebarTool = 'collections'"
        >
          <span class="rail-glyph" aria-hidden="true">藏</span>
          <span>收藏</span>
        </button>
        <span class="rail-spacer"></span>
        <button class="rail-button" :class="{ active: activeSidebarTool === 'settings' }" type="button" aria-label="打开设置" title="设置" @click="activeSidebarTool = 'settings'">
          <span class="rail-glyph" aria-hidden="true">设</span>
          <span>设置</span>
        </button>
      </nav>

      <aside class="left-panel" data-testid="left-panel">
        <header class="tool-panel-heading">
          <span>工作台</span>
          <h2>{{ sidebarToolTitles[activeSidebarTool] }}</h2>
        </header>

        <section
          v-show="activeSidebarTool === 'import'"
          class="tool-panel import-section"
          data-testid="tool-panel-import"
        >
          <label for="video-links">导入视频链接</label>
          <textarea
            id="video-links"
            v-model="links"
            placeholder="每行粘贴一个抖音或 B 站链接"
          ></textarea>
          <button
            class="button button-primary full-width"
            data-testid="import-button"
            type="button"
            :disabled="mutationBusy"
            @click="submitLinks"
          >
            {{ importing ? '正在导入…' : '识别链接' }}
          </button>
        </section>

        <div
          v-show="activeSidebarTool === 'collections'"
          class="tool-panel"
          data-testid="tool-panel-collections"
        >
          <PlatformSessions :imported-video-keys="importedVideoKeys" :importing-video-key="importingVideoKey" @import-video="importCollectionVideo" />
        </div>

        <nav
          v-show="activeSidebarTool === 'tasks'"
          class="tool-panel filters"
          data-testid="tool-panel-tasks"
          aria-label="任务筛选"
        >
          <p class="section-title">任务</p>
          <button
            v-for="filter in filters"
            :key="filter.value"
            class="filter-button"
            :class="{ active: activeFilter === filter.value }"
            :data-testid="`filter-${filter.value}`"
            type="button"
            @click="activeFilter = filter.value"
          >
            <span>{{ filter.label }}</span>
            <span class="count">{{ filterCount(filter.value) }}</span>
          </button>
        </nav>
        <div v-show="activeSidebarTool === 'settings'" class="tool-panel" data-testid="tool-panel-settings">
          <DesktopSettings v-if="desktopBridge()" />
          <p v-else class="muted-copy">桌面软件中可配置数据目录、本地模型和在线 API。</p>
        </div>
      </aside>

      <section class="center-panel" data-testid="center-panel">
        <div class="panel-heading">
          <div>
            <h1>视频任务</h1>
            <p>共 {{ totalTasks }} 个视频</p>
          </div>
          <input
            v-model="search"
            aria-label="搜索视频"
            class="search"
            placeholder="搜索标题或作者"
            type="search"
          />
        </div>

        <div v-if="loading" class="empty-state">
          <div class="empty-icon">文</div>
          <h2>正在读取任务</h2>
          <p>请稍候</p>
        </div>

        <div
          v-else-if="tasks.length === 0 && activeFilter === 'all' && !search.trim()"
          class="empty-state"
        >
          <div class="empty-icon">文</div>
          <h2>还没有视频任务</h2>
          <p>从左侧粘贴链接开始导入</p>
        </div>

        <div v-else-if="tasks.length === 0" class="empty-state">
          <div class="empty-icon">文</div>
          <h2>没有符合条件的任务</h2>
          <p>可以更换筛选条件或搜索文字</p>
        </div>

        <div v-else class="task-list" data-testid="task-list">
          <article
            v-for="task in visibleTasks"
            :key="task.id"
            class="task-row"

            :data-testid="`task-row-${task.id}`"
          >
            <input
              v-model="selectedIds"
              class="task-checkbox"
              :data-testid="`task-select-${task.id}`"
              type="checkbox"
              :value="task.id"
              :aria-label="`选择任务：${task.title}`"
              @click.stop
            />
            <img
              v-if="task.cover_url && !coverFailedIds.has(task.id)"
              class="task-cover"
              :data-testid="`task-cover-${task.id}`"
              :src="coverSource(task.cover_url)"
              alt=""
              loading="lazy"
              referrerpolicy="no-referrer"
              @error="markCoverFailed(task.id)"
            />
            <div
              v-else
              class="task-cover task-cover-placeholder"
              :data-testid="`task-cover-placeholder-${task.id}`"
              aria-hidden="true"
            >
              {{ task.platform === 'bilibili' ? 'B' : '抖' }}
            </div>
            <div class="task-main">
              <button
                class="task-detail-trigger"
                :data-testid="`task-detail-${task.id}`"
                type="button"
                @click="selectDetail(task.id)"
              >
                <span class="task-title-line">
                  <span class="task-title">{{ task.title }}</span>
                  <span class="status-badge" :class="`status-${task.status}`">
                    {{ statusLabels[task.status] }}
                  </span>
                </span>
                <span class="task-meta">
                  <span>{{ task.platform === 'bilibili' ? 'B站' : '抖音' }}</span>
                  <span>{{ task.author || '未知作者' }}</span>
                  <span>{{ stageLabel(task.current_stage) }}</span>
                </span>
                <span class="progress-line">
                  <span class="progress-track" aria-hidden="true">
                    <span
                      class="progress-value"
                      :style="{ width: `${progressPercent(task)}%` }"
                    ></span>
                  </span>
                  <span>{{ progressPercent(task) }}%</span>
                </span>
                <span v-if="task.error_message" class="task-error">
                  {{ task.error_message }}
                </span>
              </button>
              <div class="task-actions">
                <button
                  v-if="task.status === 'failed'"
                  class="button button-compact"
                  :data-testid="`retry-${task.id}`"
                  type="button"
                  :disabled="mutationBusy"
                  @click.stop="runRetry(task.id)"
                >
                  {{ retryingId === task.id ? '重试中…' : '重试' }}
                </button>
                <button
                  class="button button-compact button-danger"
                  :data-testid="`delete-${task.id}`"
                  type="button"
                  :disabled="mutationBusy"
                  @click.stop="runDelete(task.id)"
                >
                  {{ deletingId === task.id ? '删除中…' : '删除' }}
                </button>
              </div>
            </div>
          </article>
        </div>

        <nav v-if="totalPages > 1" class="task-pagination" aria-label="任务分页">
          <button
            class="button button-compact"
            data-testid="page-previous"
            type="button"
            :disabled="currentPage <= 1 || loading"
            @click="changePage(currentPage - 1)"
          >
            上一页
          </button>
          <span>第 {{ currentPage }} / {{ totalPages }} 页</span>
          <button
            class="button button-compact"
            data-testid="page-next"
            type="button"
            :disabled="currentPage >= totalPages || loading"
            @click="changePage(currentPage + 1)"
          >
            下一页
          </button>
        </nav>
      </section>


    </main>
  </div>
</template>

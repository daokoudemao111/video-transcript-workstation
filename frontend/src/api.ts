export type TaskStatus =
  | 'waiting'
  | 'processing'
  | 'paused'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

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
  cover_url: string | null
}

export interface TaskPage {
  items: TaskItem[]
  page: number
  page_size: number
  total: number
  total_pages: number
}

export interface TaskListOptions {
  page?: number
  pageSize?: number
  status?: TaskStatus
  query?: string
}

export type Platform = 'bilibili' | 'douyin'

export interface PlatformSessionItem {
  platform: Platform
  status: 'logged_out' | 'logging_in' | 'logged_in' | 'cached' | 'expired' | 'verification_required'
  message?: string
}

export interface PlatformQRLoginResult extends PlatformSessionItem {
  qr_image: string | null
  message: string
}

export interface CollectionSummary {
  platform: Platform
  collection_id: string
  name: string
  count: number | null
}

export interface CollectionVideo {
  platform: Platform
  video_id: string
  title: string
  url: string
  cover_url: string | null
  duration_seconds: number | null
  author: string | null
}

export interface CollectionVideoPage {
  items: CollectionVideo[]
  page: number
  page_size: number
}

interface BatchFailure {
  id: number
  error: string
}

export interface BatchResult {
  succeeded: number[]
  failed: BatchFailure[]
}

export interface TimelineSegment {
  start_ms: number
  end_ms: number
  text: string
  confidence: number | null
  source: string | null
  has_conflict: boolean
}

export interface TranscriptConflict {
  id: number
  start_ms: number
  end_ms: number
  platform_text: string | null
  asr_text: string | null
  selected_text: string | null
  reason: string
  status: string
}

export interface TranscriptView {
  text: string | null
  segments: TimelineSegment[]
  available: boolean
  empty_message: string
}

export interface FusedTranscriptView extends TranscriptView {
  conflicts: TranscriptConflict[]
}

export interface OptimizationChapter {
  start_ms: number
  end_ms: number
  title: string
  description: string
}

export interface OptimizedTranscript {
  summary: string | null
  chapters: OptimizationChapter[]
  article: string | null
  available: boolean
  legacy: boolean
}

export interface TranscriptDetail {
  task_id: number
  video_id: string
  /** Retained for backend response compatibility; not rendered by the UI. */
  platform: TranscriptView
  asr: TranscriptView
  /** Retained for backend response compatibility; not rendered by the UI. */
  fused: FusedTranscriptView
  optimized: OptimizedTranscript
  language: string | null
  model_info: Record<string, unknown>
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...init.headers,
      },
    })
  } catch {
    throw new Error('无法连接本机后端，请确认应用服务已经启动')
  }

  const body: unknown = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body
        ? String(body.detail)
        : ''
    throw new Error(detail || '操作失败，请稍后重试')
  }
  return body as T
}

export async function listTasks(options: TaskListOptions = {}): Promise<TaskPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 10),
  })
  if (options.status) query.set('status', options.status)
  if (options.query?.trim()) query.set('query', options.query.trim())
  return request<TaskPage>(`/api/tasks?${query.toString()}`)
}

export async function importVideos(urls: string[]): Promise<void> {
  await request('/api/videos/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ urls }),
  })
}

export async function controlBatch(
  command: BatchCommand,
  ids: number[],
): Promise<BatchResult> {
  const query = new URLSearchParams({ ids: ids.join(',') })
  const result = await request<BatchResult>(
    `/api/task-batches/${command}?${query.toString()}`,
    { method: 'POST' },
  )
  if (result.failed.length) {
    throw new Error(
      `${result.failed.length} 个任务操作失败：${result.failed[0].error}`,
    )
  }
  return result
}

export async function retryTask(id: number): Promise<void> {
  await request(`/api/tasks/${id}/retry`, { method: 'POST' })
}

export async function deleteTask(id: number): Promise<void> {
  await request(`/api/tasks/${id}`, { method: 'DELETE' })
}

export async function getTranscript(id: number): Promise<TranscriptDetail> {
  return request<TranscriptDetail>(`/api/tasks/${id}/transcript`)
}

export async function saveOptimizedTranscript(
  id: number,
  text: string,
): Promise<string | null> {
  const result = await request<{ text: string | null }>(
    `/api/tasks/${id}/transcript/optimized`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    },
  )
  return result.text
}

export async function generateOptimizedTranscript(
  id: number,
): Promise<OptimizedTranscript> {
  return request<OptimizedTranscript>(`/api/tasks/${id}/transcript/optimize`, {
    method: 'POST',
  })
}

export async function listPlatformSessions(): Promise<PlatformSessionItem[]> {
  const response = await request<{ items: PlatformSessionItem[] }>('/api/platform-sessions')
  return response.items
}

export async function startPlatformLogin(platform: Platform): Promise<PlatformSessionItem> {
  return request<PlatformSessionItem>(`/api/platform-sessions/${platform}/login`, { method: 'POST' })
}

export async function checkPlatformSession(platform: Platform): Promise<PlatformSessionItem> {
  return request<PlatformSessionItem>(`/api/platform-sessions/${platform}/check`, { method: 'POST' })
}

export async function startPlatformQRLogin(
  platform: Platform,
): Promise<PlatformQRLoginResult> {
  return request<PlatformQRLoginResult>(
    `/api/platform-sessions/${platform}/qr-login`,
    { method: 'POST' },
  )
}

export async function pollPlatformQRLogin(
  platform: Platform,
): Promise<PlatformQRLoginResult> {
  return request<PlatformQRLoginResult>(`/api/platform-sessions/${platform}/qr-login`)
}

export async function cancelPlatformQRLogin(platform: Platform): Promise<void> {
  await request(`/api/platform-sessions/${platform}/qr-login`, { method: 'DELETE' })
}

export async function logoutPlatformSession(platform: Platform): Promise<void> {
  await request(`/api/platform-sessions/${platform}`, { method: 'DELETE' })
}

export async function listCollections(platform: Platform): Promise<CollectionSummary[]> {
  const response = await request<{ items: CollectionSummary[] }>(
    `/api/platforms/${platform}/collections`,
  )
  return response.items
}

export async function listCollectionVideos(
  platform: Platform,
  collectionId: string,
  page = 1,
  pageSize = 10,
): Promise<CollectionVideoPage> {
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
  return request<CollectionVideoPage>(
    `/api/platforms/${platform}/collections/${encodeURIComponent(collectionId)}/videos?${query}`,
  )

}

export async function importCollectionVideos(
  platform: Platform,
  videos: CollectionVideo[],
): Promise<{ created: string[]; existing: string[] }> {
  return request(`/api/collections/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ platform, videos }),
  })
}

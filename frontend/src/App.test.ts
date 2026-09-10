import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.vue'
import * as api from './api'
import type { TaskItem } from './api'

vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>()
  return {
    ...actual,
    listTasks: vi.fn(),
    importVideos: vi.fn(),
    controlBatch: vi.fn(),
    retryTask: vi.fn(),
    getTranscript: vi.fn(),
    generateOptimizedTranscript: vi.fn(),
    listPlatformSessions: vi.fn(),
    startPlatformLogin: vi.fn(),
    startPlatformQRLogin: vi.fn(),
    pollPlatformQRLogin: vi.fn(),
    cancelPlatformQRLogin: vi.fn(),
    logoutPlatformSession: vi.fn(),
    checkPlatformSession: vi.fn(),
    listCollections: vi.fn(),
    listCollectionVideos: vi.fn(),
    importCollectionVideos: vi.fn(),
    deleteTask: vi.fn(),
  }
})

const waitingTask: TaskItem = {
  id: 1,
  video_id: 'BV1abCDefGhI',
  platform: 'bilibili',
  title: '测试视频',
  author: '测试作者',
  status: 'waiting',
  progress: 0,
  current_stage: null,
  error_message: null,
  retry_count: 0,
  cover_url: null,
}

function taskPage(
  items: TaskItem[],
  options: { page?: number; total?: number; totalPages?: number } = {},
): api.TaskPage {
  return {
    items,
    page: options.page ?? 1,
    page_size: 10,
    total: options.total ?? items.length,
    total_pages: options.totalPages ?? (items.length ? 1 : 0),
  }
}

const emptyTranscript: api.TranscriptDetail = {
  task_id: 1,
  video_id: 'BV1abCDefGhI',
  language: null,
  model_info: {},
  platform: { text: null, segments: [], available: false, empty_message: '尚未读取到平台字幕' },
  asr: { text: 'ASR 内容', segments: [], available: true, empty_message: '尚未完成完整音频识别' },
  fused: { text: null, segments: [], conflicts: [], available: false, empty_message: '尚未生成融合原始稿' },
  optimized: { summary: null, chapters: [], article: null, available: false, legacy: false },
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, resolve, reject }
}

beforeEach(() => {
  window.history.replaceState({}, '', '/')
  vi.mocked(api.listTasks).mockReset().mockResolvedValue(taskPage([waitingTask]))
  vi.mocked(api.importVideos).mockReset().mockResolvedValue(undefined)
  vi.mocked(api.controlBatch)
    .mockReset()
    .mockResolvedValue({ succeeded: [], failed: [] })
  vi.mocked(api.retryTask).mockReset().mockResolvedValue(undefined)
  vi.mocked(api.getTranscript).mockReset().mockResolvedValue(emptyTranscript)
  vi.mocked(api.generateOptimizedTranscript).mockReset().mockResolvedValue({ summary: '总结', chapters: [], article: '正文', available: true, legacy: false })
  vi.mocked(api.listPlatformSessions).mockReset().mockResolvedValue([
    { platform: 'bilibili', status: 'logged_out' },
    { platform: 'douyin', status: 'logged_out' },
  ])
  vi.mocked(api.startPlatformLogin).mockReset().mockResolvedValue({ platform: 'bilibili', status: 'logging_in' })
  vi.mocked(api.startPlatformQRLogin).mockReset().mockResolvedValue({
    platform: 'bilibili',
    status: 'logging_in',
    qr_image: 'data:image/png;base64,cXI=',
    message: '请扫码',
  })
  vi.mocked(api.pollPlatformQRLogin).mockReset().mockResolvedValue({
    platform: 'bilibili',
    status: 'logging_in',
    qr_image: null,
    message: '等待扫码',
  })
  vi.mocked(api.cancelPlatformQRLogin).mockReset().mockResolvedValue(undefined)
  vi.mocked(api.logoutPlatformSession).mockReset().mockResolvedValue(undefined)
  vi.mocked(api.checkPlatformSession).mockReset().mockResolvedValue({ platform: 'bilibili', status: 'logged_out' })
  vi.mocked(api.listCollections).mockReset().mockResolvedValue([])
  vi.mocked(api.listCollectionVideos).mockReset().mockResolvedValue({ items: [], page: 1, page_size: 10 })
  vi.mocked(api.importCollectionVideos).mockReset().mockResolvedValue({ created: [], existing: [] })
  vi.mocked(api.deleteTask).mockReset().mockResolvedValue(undefined)
})

describe('workstation', () => {
  it('keeps the main view live after retry first returns waiting', async () => {
    vi.useFakeTimers()
    let status: TaskItem['status'] = 'failed'
    vi.mocked(api.listTasks).mockImplementation(async () => taskPage([{ ...waitingTask, status }]))
    const wrapper = mount(App)
    try {
      await flushPromises()
      status = 'waiting'
      await wrapper.get('[data-testid="retry-1"]').trigger('click')
      await flushPromises()
      status = 'processing'
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
      expect(wrapper.get('[data-testid="task-row-1"]').text()).toContain('处理中')
      status = 'succeeded'
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
      expect(wrapper.get('[data-testid="task-row-1"]').text()).toContain('已完成')
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })
  it('shows the top actions and three workspace regions', () => {
    const wrapper = mount(App)

    expect(wrapper.get('[data-testid="top-actions"]').text()).toContain(
      '批量开始',
    )
    expect(wrapper.get('[data-testid="left-panel"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="center-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="right-panel"]').exists()).toBe(false)
  })

  it('uses the modern task-center rail to switch utility panels', async () => {
    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.get('[data-testid="navigation-rail"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="tool-panel-tasks"]').attributes('style')).toBeUndefined()
    expect(wrapper.get('[data-testid="tool-panel-import"]').attributes('style')).toContain('display: none')

    await wrapper.get('[data-testid="nav-import"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-testid="nav-import"]').classes()).toContain('active')
    expect(wrapper.get('[data-testid="tool-panel-import"]').attributes('style')).not.toContain('display: none')
    expect(wrapper.get('[data-testid="tool-panel-tasks"]').attributes('style')).toContain('display: none')

    await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain('BV1abCDefGhI')
  })

  it('explains that login must be completed before checking or reading collections', async () => {
    const wrapper = mount(App)
    await flushPromises()

    const loginButton = wrapper.findAll('button').find((button) => button.text() === '扫码登录')
    expect(loginButton).toBeDefined()
    await loginButton!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('等待扫码')
    expect(wrapper.get('[data-testid="qr-login-dialog"]').text()).toContain('B站扫码登录')
    expect(wrapper.get('[data-testid="qr-login-image"]').attributes('src')).toBe(
      'data:image/png;base64,cXI=',
    )

    const readButton = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    expect(readButton).toBeDefined()
    await readButton!.trigger('click')
    expect(wrapper.text()).toContain('请先完成B站登录，再读取收藏夹')
  })

  it('shows the safe backend reason when a login check is inconclusive', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'cached' },
    ])
    vi.mocked(api.checkPlatformSession).mockResolvedValue({
      platform: 'douyin',
      status: 'cached',
      message: '平台页面结构已变化，无法确认账号状态；已保留登录信息',
    })
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="nav-collections"]').trigger('click')
    await flushPromises()
    const checks = wrapper.findAll('button').filter(button => button.text() === '检查')
    await checks[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('平台页面结构已变化，无法确认账号状态')
  })

  it('updates a confirmed login without showing the success message as an error', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'cached' },
    ])
    vi.mocked(api.checkPlatformSession).mockResolvedValue({
      platform: 'douyin',
      status: 'logged_in',
      message: '已通过平台页面在线确认登录',
    })
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="nav-collections"]').trigger('click')
    const checks = wrapper.findAll('button').filter(button => button.text() === '检查')
    await checks[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('抖音已登录')
    expect(wrapper.text()).not.toContain('已通过平台页面在线确认登录')
  })

  it('closes the embedded QR dialog without affecting the workbench', async () => {
    const wrapper = mount(App)
    await flushPromises()
    const loginButton = wrapper.findAll('button').find((button) => button.text() === '扫码登录')
    await loginButton!.trigger('click')
    await flushPromises()

    await wrapper.get('[aria-label="关闭扫码登录"]').trigger('click')
    await flushPromises()

    expect(api.cancelPlatformQRLogin).toHaveBeenCalledWith('bilibili')
    expect(wrapper.find('[data-testid="qr-login-dialog"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="left-panel"]').exists()).toBe(true)
  })

  it('automatically closes the QR dialog after login succeeds', async () => {
    vi.useFakeTimers()
    try {
      vi.mocked(api.pollPlatformQRLogin).mockResolvedValue({
        platform: 'bilibili',
        status: 'logged_in',
        qr_image: null,
        message: '登录成功',
      })
      const wrapper = mount(App)
      await flushPromises()
      const loginButton = wrapper.findAll('button').find((button) => button.text() === '扫码登录')
      await loginButton!.trigger('click')
      await flushPromises()

      await vi.advanceTimersByTimeAsync(1000)
      await flushPromises()

      expect(api.pollPlatformQRLogin).toHaveBeenCalledWith('bilibili')
      expect(wrapper.find('[data-testid="qr-login-dialog"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('已登录')
      expect(wrapper.find('.notice-error').exists()).toBe(false)
      wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('cancels platform logout without changing the session', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'logged_in' },
    ])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const wrapper = mount(App)
    await flushPromises()

    const logout = wrapper.findAll('button').find((button) => button.text() === '退出登录')
    expect(logout).toBeDefined()
    await logout!.trigger('click')
    await flushPromises()

    expect(confirm).toHaveBeenCalledWith('确定退出B站登录吗？下次使用需要重新扫码。')
    expect(api.logoutPlatformSession).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已登录')
    confirm.mockRestore()
  })

  it('logs out the selected platform and clears its visible collections', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'logged_in' },
    ])
    vi.mocked(api.listCollections).mockResolvedValue([
      { platform: 'bilibili', collection_id: 'favorite', name: '退出前收藏夹', count: 1 },
    ])
    vi.mocked(api.listCollectionVideos).mockResolvedValue({ items: [
      {
        platform: 'bilibili',
        video_id: 'BV1logout',
        title: '退出前收藏视频',
        url: 'https://www.bilibili.com/video/BV1logout',
        cover_url: null,
        duration_seconds: null,
        author: null,
      },
    ], page: 1, page_size: 10 })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const wrapper = mount(App)
    await flushPromises()
    const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    await read!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('退出前收藏视频')

    const logout = wrapper.findAll('button').find((button) => button.text() === '退出登录')
    await logout!.trigger('click')
    await flushPromises()

    expect(api.logoutPlatformSession).toHaveBeenCalledWith('bilibili')
    expect(wrapper.text()).not.toContain('退出前收藏夹')
    expect(wrapper.text()).not.toContain('退出前收藏视频')
    expect(wrapper.text()).toContain('未登录')
    confirm.mockRestore()
  })

  it('keeps login and check available while a collection request is pending', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'logged_out' },
    ])
    const pending = deferred<api.CollectionSummary[]>()
    vi.mocked(api.listCollections).mockReturnValue(pending.promise)
    const wrapper = mount(App)
    await flushPromises()
    const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    await read!.trigger('click')
    await flushPromises()

    const sessionButtons = wrapper.findAll('button').filter(
      (button) => button.text() === '扫码登录' || button.text() === '检查',
    )
    expect(sessionButtons.every((button) => button.attributes('disabled') === undefined)).toBe(true)
    pending.resolve([])
    await flushPromises()
  })

  it('opens the first collection after one click on read collections', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_out' },
      { platform: 'douyin', status: 'logged_in' },
    ])
    vi.mocked(api.listCollections).mockResolvedValue([
      { platform: 'douyin', collection_id: 'default', name: '我的收藏', count: null },
    ])
    vi.mocked(api.listCollectionVideos).mockResolvedValue({ items: [
      {
        platform: 'douyin',
        video_id: '7380000000000000000',
        title: '抖音收藏视频',
        url: 'https://www.douyin.com/video/7380000000000000000',
        cover_url: null,
        duration_seconds: null,
        author: null,
      },
    ], page: 1, page_size: 10 })
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('select[aria-label="收藏夹平台"]').setValue('douyin')
    await flushPromises()

    expect(api.listCollections).not.toHaveBeenCalled()
    expect(api.listCollectionVideos).not.toHaveBeenCalled()

    const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    expect(read).toBeDefined()
    await read!.trigger('click')
    await flushPromises()

    expect(api.listCollections).toHaveBeenCalledWith('douyin')
    expect(api.listCollectionVideos).toHaveBeenCalledWith('douyin', 'default', 1, 10)
    expect(wrapper.text()).toContain('抖音收藏视频')
  })


  it('paginates collection videos and keeps selections across pages', async () => {
    const firstVideo: api.CollectionVideo = {
      platform: 'bilibili',
      video_id: 'BV-page-one',
      title: '第一页收藏视频',
      url: 'https://www.bilibili.com/video/BV-page-one',
      cover_url: null,
      duration_seconds: null,
      author: '作者一',
    }
    const secondVideo: api.CollectionVideo = {
      platform: 'bilibili',
      video_id: 'BV-page-two',
      title: '第二页收藏视频',
      url: 'https://www.bilibili.com/video/BV-page-two',
      cover_url: null,
      duration_seconds: null,
      author: '作者二',
    }
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'logged_out' },
    ])
    vi.mocked(api.listCollections).mockResolvedValue([
      {
        platform: 'bilibili',
        collection_id: 'favorite',
        name: '分页收藏夹',
        count: 12,
      },
    ])
    vi.mocked(api.listCollectionVideos)
      .mockResolvedValueOnce({ items: [firstVideo], page: 1, page_size: 10 })
      .mockResolvedValueOnce({ items: [secondVideo], page: 2, page_size: 10 })

    const wrapper = mount(App)
    await flushPromises()
    const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    await read!.trigger('click')
    await flushPromises()

    expect(api.listCollectionVideos).toHaveBeenLastCalledWith(
      'bilibili',
      'favorite',
      1,
      10,
    )
    await wrapper.get(`[data-testid="import-collection-${firstVideo.video_id}"]`).trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="collection-page-next"]').trigger('click')
    await flushPromises()

    expect(api.listCollectionVideos).toHaveBeenLastCalledWith(
      'bilibili',
      'favorite',
      2,
      10,
    )
    expect(wrapper.get('[aria-label="收藏夹分页"]').text()).toContain('第 2 / 2 页')
    await wrapper.get(`[data-testid="import-collection-${secondVideo.video_id}"]`).trigger('click')
    await flushPromises()

    expect(api.importCollectionVideos).toHaveBeenNthCalledWith(1, 'bilibili', [firstVideo])
    expect(api.importCollectionVideos).toHaveBeenNthCalledWith(2, 'bilibili', [secondVideo])
  })

  it('clears the previous platform without reading after switching collections', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'logged_in' },
      { platform: 'douyin', status: 'logged_in' },
    ])
    vi.mocked(api.listCollections).mockResolvedValue([
      { platform: 'bilibili', collection_id: 'favorite', name: 'B站旧收藏夹', count: 1 },
    ])
    vi.mocked(api.listCollectionVideos).mockResolvedValue({ items: [
      {
        platform: 'bilibili',
        video_id: 'BV1oldFavorite',
        title: 'B站旧收藏视频',
        url: 'https://www.bilibili.com/video/BV1oldFavorite',
        cover_url: null,
        duration_seconds: null,
        author: null,
      },
    ], page: 1, page_size: 10 })
    const wrapper = mount(App)
    await flushPromises()

    const read = wrapper.findAll('button').find((button) => button.text() === '读取收藏夹')
    await read!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('B站旧收藏夹')
    expect(wrapper.text()).toContain('B站旧收藏视频')

    await wrapper.get('select[aria-label="收藏夹平台"]').setValue('douyin')
    await flushPromises()

    expect(api.listCollections).toHaveBeenCalledTimes(1)
    expect(api.listCollections).toHaveBeenCalledWith('bilibili')
    expect(wrapper.text()).not.toContain('B站旧收藏夹')
    expect(wrapper.text()).not.toContain('B站旧收藏视频')
  })

  it('loads task history and shows selected task details', async () => {
    const wrapper = mount(App)
    await flushPromises()

    expect(api.listTasks).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('测试视频')
    expect(wrapper.text()).toContain('测试作者')
    expect(wrapper.text()).toContain('等待中')

    await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
    await flushPromises()

    expect(window.location.pathname).toBe('/tasks/1')
    const detail = wrapper.get('[data-testid="task-detail-page"]')
    expect(detail.text()).toContain('BV1abCDefGhI')
    expect(api.getTranscript).toHaveBeenCalledWith(1)
    expect(detail.text()).toContain('ASR 内容')
  })

  it('filters tasks by status and search text', async () => {
    const failedTask: TaskItem = {
      ...waitingTask,
      id: 2,
      video_id: '1234567890',
      title: '抖音示例',
      platform: 'douyin',
      status: 'failed',
      error_message: '下载失败',
    }
    vi.mocked(api.listTasks)
      .mockResolvedValueOnce(taskPage([waitingTask, failedTask]))
      .mockResolvedValueOnce(taskPage([failedTask]))
      .mockResolvedValueOnce(taskPage([]))
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="filter-failed"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="task-list"]').text()).toContain('抖音示例')
    expect(wrapper.get('[data-testid="task-list"]').text()).not.toContain(
      '测试视频',
    )

    await wrapper.get('[aria-label="搜索视频"]').setValue('不存在')
    await flushPromises()
    expect(wrapper.text()).toContain('没有符合条件的任务')
  })

  it('shows and filters the backend succeeded status', async () => {
    const completedTask: TaskItem = {
      ...waitingTask,
      status: 'succeeded',
      progress: 1,
    }
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([completedTask]))
    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.get('[data-testid="task-row-1"]').text()).toContain('已完成')
    await wrapper.get('[data-testid="filter-succeeded"]').trigger('click')
    expect(wrapper.get('[data-testid="task-list"]').text()).toContain('测试视频')
  })

  it('opens a completed task in its own view and restores list state on return', async () => {
    const completedTask: TaskItem = {
      ...waitingTask,
      id: 11,
      video_id: 'BV-complete',
      title: '完成的视频',
      status: 'succeeded',
      progress: 1,
    }
    vi.mocked(api.listTasks).mockImplementation(async (options = {}) =>
      taskPage([completedTask], {
        page: options.page ?? 1,
        total: 11,
        totalPages: 2,
      }),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="filter-succeeded"]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="搜索视频"]').setValue('完成')
    await flushPromises()
    await wrapper.get('[data-testid="page-next"]').trigger('click')
    await flushPromises()

    await wrapper.get('[data-testid="task-detail-11"]').trigger('click')
    await flushPromises()

    expect(window.location.pathname).toBe('/tasks/11')
    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain(
      '完成的视频',
    )
    expect(wrapper.find('[data-testid="left-panel"]').exists()).toBe(false)

    await wrapper.get('[data-testid="detail-back"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[aria-label="搜索视频"]').element).toHaveProperty(
      'value',
      '完成',
    )
    expect(wrapper.get('[data-testid="filter-succeeded"]').classes()).toContain(
      'active',
    )
    expect(wrapper.get('[aria-label="任务分页"]').text()).toContain('第 2 / 2 页')
  })

  it('loads transcript content when a detail URL is opened directly', async () => {
    window.history.replaceState({}, '', '/tasks/99')
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([]))
    vi.mocked(api.getTranscript).mockResolvedValue({
      ...emptyTranscript,
      task_id: 99,
      video_id: 'BV-direct',
      asr: {
        ...emptyTranscript.asr,
        text: '直接打开的 ASR 结果',
        available: true,
      },
    })

    const wrapper = mount(App)
    await flushPromises()

    expect(api.getTranscript).toHaveBeenCalledWith(99)
    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain(
      '直接打开的 ASR 结果',
    )
    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain(
      'BV-direct',
    )
    expect(wrapper.text()).not.toContain('当前列表中没有这条任务的信息')
  })

  it('loads Bilibili covers without leaking the local page as referrer', async () => {
    vi.mocked(api.listTasks).mockResolvedValue(
      taskPage([
        {
          ...waitingTask,
          cover_url: 'http://i0.hdslb.com/bfs/archive/video.jpg',
        },
        { ...waitingTask, id: 2, video_id: 'BV-no-cover', title: '无封面视频' },
      ]),
    )
    const wrapper = mount(App)
    await flushPromises()

    const taskCover = wrapper.get('[data-testid="task-cover-1"]')
    expect(taskCover.attributes('src')).toBe(
      'https://i0.hdslb.com/bfs/archive/video.jpg',
    )
    expect(taskCover.attributes('referrerpolicy')).toBe('no-referrer')
    expect(wrapper.get('[data-testid="task-cover-placeholder-2"]').exists()).toBe(true)


  })

  it('loads the next ten tasks and clears selected items when changing page', async () => {
    const nextTask = { ...waitingTask, id: 11, video_id: 'BV-page-2', title: '第二页视频' }
    vi.mocked(api.listTasks)
      .mockResolvedValueOnce(
        taskPage([waitingTask], { page: 1, total: 11, totalPages: 2 }),
      )
      .mockResolvedValueOnce(
        taskPage([nextTask], { page: 2, total: 11, totalPages: 2 }),
      )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="task-select-1"]').setValue(true)

    await wrapper.get('[data-testid="page-next"]').trigger('click')
    await flushPromises()

    expect(api.listTasks).toHaveBeenLastCalledWith({
      page: 2,
      pageSize: 10,
      status: undefined,
      query: undefined,
    })
    expect(wrapper.text()).toContain('第二页视频')
    expect(
      (wrapper.get('[data-testid="batch-start"]').element as HTMLButtonElement)
        .disabled,
    ).toBe(true)
  })

  it('asks for confirmation before permanently deleting a cancelled task', async () => {
    vi.mocked(api.listTasks).mockResolvedValue(
      taskPage([{ ...waitingTask, status: 'cancelled' }]),
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="delete-1"]').trigger('click')
    await flushPromises()

    expect(confirm).toHaveBeenCalledWith(
      '将彻底删除这个任务、文字稿和本机媒体文件，此操作无法撤销。确定删除吗？',
    )
    expect(api.deleteTask).toHaveBeenCalledWith(1)
    expect(api.listTasks).toHaveBeenCalledTimes(2)
    confirm.mockRestore()
  })

  it('imports trimmed non-empty links and refreshes history', async () => {
    const wrapper = mount(App)
    await flushPromises()

    await wrapper
      .get('#video-links')
      .setValue(' https://b23.tv/abc \n\nhttps://v.douyin.com/xyz ')
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    await flushPromises()

    expect(api.importVideos).toHaveBeenCalledWith([
      'https://b23.tv/abc',
      'https://v.douyin.com/xyz',
    ])
    expect(api.listTasks).toHaveBeenCalledTimes(2)
    expect(
      (wrapper.get('#video-links').element as HTMLTextAreaElement).value,
    ).toBe('')
  })

  it('rejects empty input without calling the backend', async () => {
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="import-button"]').trigger('click')

    expect(api.importVideos).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alert"]').text()).toBe(
      '请先粘贴至少一个视频链接',
    )
  })

  it('shows an API error and keeps entered links', async () => {
    vi.mocked(api.importVideos).mockRejectedValue(new Error('链接不受支持'))
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('#video-links').setValue('https://example.com/video')
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('链接不受支持')
    expect(
      (wrapper.get('#video-links').element as HTMLTextAreaElement).value,
    ).toContain('example.com')
  })

  it('shows a history loading error', async () => {
    vi.mocked(api.listTasks).mockRejectedValue(
      new Error('无法连接本机后端，请确认应用服务已经启动'),
    )
    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toContain('无法连接本机后端')
  })

  it('ignores an older history response that finishes after an import refresh', async () => {
    const initialRequest = deferred<api.TaskPage>()
    vi.mocked(api.listTasks)
      .mockReset()
      .mockReturnValueOnce(initialRequest.promise)
      .mockResolvedValueOnce(taskPage([waitingTask]))
    const wrapper = mount(App)

    await wrapper.get('#video-links').setValue('https://b23.tv/abc')
    await wrapper.get('[data-testid="import-button"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('测试视频')

    initialRequest.resolve(taskPage([]))
    await flushPromises()
    expect(wrapper.text()).toContain('测试视频')
  })

  it('selects tasks and sends selected ids to batch start', async () => {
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
    vi.mocked(api.controlBatch).mockReturnValue(
      new Promise((resolve) => {
        resolveRequest = resolve
      }),
    )
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="task-select-1"]').setValue(true)
    await wrapper.get('[data-testid="batch-start"]').trigger('click')

    expect(
      (wrapper.get('[data-testid="batch-start"]').element as HTMLButtonElement)
        .disabled,
    ).toBe(true)
    expect(wrapper.get('[data-testid="batch-start"]').text()).toBe('正在操作…')

    resolveRequest({ succeeded: [1], failed: [] })
    await flushPromises()
  })

  it('retries a failed task and refreshes history', async () => {
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([
      { ...waitingTask, status: 'failed', error_message: '下载失败' },
    ]))
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="retry-1"]').trigger('click')
    await flushPromises()

    expect(api.retryTask).toHaveBeenCalledWith(1)
    expect(api.listTasks).toHaveBeenCalledTimes(2)
  })

  it('shows a partial batch failure after refreshing successful items', async () => {
    vi.mocked(api.controlBatch).mockRejectedValue(
      new Error('1 个任务操作失败：状态不允许'),
    )
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="task-select-1"]').setValue(true)
    await wrapper.get('[data-testid="batch-start"]').trigger('click')
    await flushPromises()

    expect(api.listTasks).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[role="alert"]').text()).toContain('1 个任务操作失败')
  })

  it('preserves a batch failure when the following refresh also fails', async () => {
    vi.mocked(api.listTasks)
      .mockResolvedValueOnce(taskPage([waitingTask]))
      .mockRejectedValueOnce(new Error('无法刷新任务列表'))
    vi.mocked(api.controlBatch).mockRejectedValue(
      new Error('1 个任务操作失败：状态不允许'),
    )
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="task-select-1"]').setValue(true)
    await wrapper.get('[data-testid="batch-start"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain(
      '1 个任务操作失败：状态不允许',
    )
  })

  it('locks batch and retry controls while importing', async () => {
    const importRequest = deferred<void>()
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([
      { ...waitingTask, status: 'failed', error_message: '下载失败' },
    ]))
    vi.mocked(api.importVideos).mockReturnValue(importRequest.promise)
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="task-select-1"]').setValue(true)
    await wrapper.get('#video-links').setValue('https://b23.tv/abc')
    await wrapper.get('[data-testid="import-button"]').trigger('click')

    expect(
      (wrapper.get('[data-testid="batch-start"]').element as HTMLButtonElement)
        .disabled,
    ).toBe(true)
    expect(
      (wrapper.get('[data-testid="retry-1"]').element as HTMLButtonElement)
        .disabled,
    ).toBe(true)

    importRequest.resolve()
    await flushPromises()
  })

  it('shows a retry error after refreshing the task', async () => {
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([
      { ...waitingTask, status: 'failed', error_message: '下载失败' },
    ]))
    vi.mocked(api.retryTask).mockRejectedValue(new Error('当前状态不能重试'))
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="retry-1"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('当前状态不能重试')
  })

  it('uses a native button to open task details', async () => {
    const wrapper = mount(App)
    await flushPromises()

    const trigger = wrapper.get('[data-testid="task-detail-1"]')
    expect(trigger.element.tagName).toBe('BUTTON')
    expect(trigger.attributes('type')).toBe('button')
    await trigger.trigger('click')

    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain(
      'BV1abCDefGhI',
    )
  })

  it('allows saved sessions to attempt collection loading without logging in again', async () => {
    vi.mocked(api.listPlatformSessions).mockResolvedValue([
      { platform: 'bilibili', status: 'cached' },
      { platform: 'douyin', status: 'cached' },
    ])
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '读取收藏夹')!.trigger('click')
    await flushPromises()
    expect(api.listCollections).toHaveBeenCalledWith('bilibili')
    expect(wrapper.text()).not.toContain('请先完成B站登录')
    wrapper.unmount()
  })

  it('keeps transcript DOM mounted while background polling reloads it', async () => {
    vi.useFakeTimers()
    const wrapper = mount(App)
    try {
      await flushPromises()
      await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
      await flushPromises()
      const tab = wrapper.get('[data-testid="tab-asr"]').element
      const pending = deferred<api.TranscriptDetail>()
      vi.mocked(api.getTranscript).mockReturnValue(pending.promise)
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
      expect(wrapper.text()).toContain('ASR 内容')
      expect(wrapper.get('[data-testid="tab-asr"]').element).toBe(tab)
      pending.resolve(emptyTranscript)
      await flushPromises()
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('generates an optimized transcript and reloads it', async () => {
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
    await wrapper.get('[data-testid="generate-optimized"]').trigger('click')
    await flushPromises()

    expect(api.generateOptimizedTranscript).toHaveBeenCalledWith(1)
    expect(api.getTranscript).toHaveBeenCalledTimes(2)
  })

  it('ignores stale transcript detail after selecting another task', async () => {
    const older = deferred<api.TranscriptDetail>()
    const secondTask = { ...waitingTask, id: 2, video_id: 'BV-second', title: '第二个视频' }
    vi.mocked(api.listTasks).mockResolvedValue(taskPage([waitingTask, secondTask]))
    vi.mocked(api.getTranscript)
      .mockReset()
      .mockReturnValueOnce(older.promise)
      .mockResolvedValueOnce({ ...emptyTranscript, task_id: 2, video_id: 'BV-second' })
    const wrapper = mount(App)
    await flushPromises()

    await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="detail-back"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="task-detail-2"]').trigger('click')
    await flushPromises()
    older.resolve({ ...emptyTranscript, optimized: { ...emptyTranscript.optimized, article: '旧响应', available: true } })
    await flushPromises()

    expect(wrapper.get('[data-testid="task-detail-page"]').text()).toContain('BV-second')
    expect(wrapper.text()).not.toContain('旧响应')
  })

  it('asks before regenerating an existing optimized transcript', async () => {
    vi.mocked(api.getTranscript).mockResolvedValue({ ...emptyTranscript, optimized: { summary: '旧总结', chapters: [], article: '旧正文', available: true, legacy: false } })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[data-testid="task-detail-1"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
    await wrapper.get('[data-testid="generate-optimized"]').trigger('click')

    expect(confirm).toHaveBeenCalledOnce()
    expect(api.generateOptimizedTranscript).not.toHaveBeenCalled()
    confirm.mockRestore()
  })
})

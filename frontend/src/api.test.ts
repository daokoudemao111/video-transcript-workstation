import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  checkPlatformSession,
  cancelPlatformQRLogin,
  controlBatch,
  deleteTask,
  getTranscript,
  importCollectionVideos,
  importVideos,
  listCollections,
  listCollectionVideos,
  listPlatformSessions,
  listTasks,
  logoutPlatformSession,
  retryTask,
  saveOptimizedTranscript,
  pollPlatformQRLogin,
  startPlatformQRLogin,
  startPlatformLogin,
} from './api'

afterEach(() => vi.unstubAllGlobals())

function response(body: unknown, ok = true, status = 200) {
  return Promise.resolve({ ok, status, json: () => Promise.resolve(body) } as Response)
}

describe('workbench API', () => {
  it('loads platform sessions and collection pages', async () => {
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(() =>
        response({ items: [{ platform: 'bilibili', status: 'logged_out' }] }),
      )
      .mockImplementationOnce(() =>
        response({ platform: 'bilibili', status: 'logging_in' }),
      )
      .mockImplementationOnce(() =>
        response({ platform: 'bilibili', status: 'logged_in' }),
      )
      .mockImplementationOnce(() =>
        response({
          items: [
            {
              collection_id: '12',
              name: '收藏',
              platform: 'bilibili',
              count: 1,
            },
          ],
        }),
      )
      .mockImplementationOnce(() =>
        response({
          items: [{ video_id: 'BV1', title: '视频' }],
          page: 2,
          page_size: 10,
        }),
      )
      .mockImplementationOnce(() =>
        response({ created: ['BV1'], existing: [] }),
      )
    vi.stubGlobal('fetch', fetchMock)

    expect(await listPlatformSessions()).toHaveLength(1)
    expect(await startPlatformLogin('bilibili')).toMatchObject({
      status: 'logging_in',
    })
    expect(await checkPlatformSession('bilibili')).toMatchObject({
      status: 'logged_in',
    })
    expect(await listCollections('bilibili')).toHaveLength(1)
    expect(await listCollectionVideos('bilibili', '12', 2, 10)).toEqual({
      items: [{ video_id: 'BV1', title: '视频' }],
      page: 2,
      page_size: 10,
    })
    expect(
      await importCollectionVideos('bilibili', [
        {
          platform: 'bilibili',
          video_id: 'BV1',
          title: '视频',
          url: 'https://bilibili.com/video/BV1',
          cover_url: null,
          duration_seconds: null,
          author: null,
        },
      ]),
    ).toEqual({ created: ['BV1'], existing: [] })
    expect(fetchMock).toHaveBeenNthCalledWith(
      5,
      '/api/platforms/bilibili/collections/12/videos?page=2&page_size=10',
      expect.objectContaining({ headers: { Accept: 'application/json' } }),
    )
  })

  it('starts polls and closes an embedded QR login', async () => {
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(() => response({ platform: 'bilibili', status: 'logging_in', qr_image: 'data:image/png;base64,cXI=', message: '请扫码' }))
      .mockImplementationOnce(() => response({ platform: 'bilibili', status: 'logged_in', qr_image: null, message: '登录成功' }))
      .mockImplementationOnce(() => response({}, true, 204))
    vi.stubGlobal('fetch', fetchMock)

    expect(await startPlatformQRLogin('bilibili')).toMatchObject({ qr_image: 'data:image/png;base64,cXI=' })
    expect(await pollPlatformQRLogin('bilibili')).toMatchObject({ status: 'logged_in' })
    await cancelPlatformQRLogin('bilibili')

    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/platform-sessions/bilibili/qr-login', expect.objectContaining({ method: 'POST' }))
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/platform-sessions/bilibili/qr-login', expect.objectContaining({ headers: { Accept: 'application/json' } }))
    expect(fetchMock).toHaveBeenNthCalledWith(3, '/api/platform-sessions/bilibili/qr-login', expect.objectContaining({ method: 'DELETE' }))
  })

  it('logs out one platform session', async () => {
    const fetchMock = vi.fn(() => response({}, true, 204))
    vi.stubGlobal('fetch', fetchMock)

    await logoutPlatformSession('douyin')

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/platform-sessions/douyin',
      expect.objectContaining({ method: 'DELETE' }),
    )
  })

  it('loads task items', async () => {
    const page = {
      items: [{ id: 7, status: 'waiting' }],
      page: 2,
      page_size: 10,
      total: 12,
      total_pages: 2,
    }
    const fetchMock = vi.fn(() => response(page))
    vi.stubGlobal('fetch', fetchMock)

    expect(
      await listTasks({ page: 2, pageSize: 10, status: 'failed', query: '测试' }),
    ).toEqual(page)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/tasks?page=2&page_size=10&status=failed&query=%E6%B5%8B%E8%AF%95',
      expect.objectContaining({ headers: { Accept: 'application/json' } }),
    )
  })

  it('deletes one cancelled task', async () => {
    const fetchMock = vi.fn(() => response({}, true, 204))
    vi.stubGlobal('fetch', fetchMock)

    await deleteTask(9)

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/tasks/9',
      expect.objectContaining({ method: 'DELETE' }),
    )
  })

  it('imports the supplied links as JSON', async () => {
    const fetchMock = vi.fn(() => response({ items: [] }))
    vi.stubGlobal('fetch', fetchMock)

    await importVideos(['https://www.bilibili.com/video/BV1abCDefGhI'])

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/videos/import',
      expect.objectContaining({
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          urls: ['https://www.bilibili.com/video/BV1abCDefGhI'],
        }),
      }),
    )
  })

  it('encodes batch ids', async () => {
    const fetchMock = vi.fn(() => response({ succeeded: [1, 2], failed: [] }))
    vi.stubGlobal('fetch', fetchMock)

    expect(await controlBatch('pause', [1, 2])).toEqual({ succeeded: [1, 2], failed: [] })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/task-batches/pause?ids=1%2C2',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('reports partial batch failures', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        response({
          succeeded: [1],
          failed: [{ id: 2, error: 'cannot pause waiting task' }],
        }),
      ),
    )

    await expect(controlBatch('pause', [1, 2])).rejects.toThrow(
      '1 个任务操作失败：cannot pause waiting task',
    )
  })

  it('retries one task', async () => {
    const fetchMock = vi.fn(() => response({ id: 8, status: 'waiting' }))
    vi.stubGlobal('fetch', fetchMock)

    await retryTask(8)

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/tasks/8/retry',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('loads transcript detail and saves optimized text', async () => {
    const detail = { task_id: 7, optimized: { text: null } }
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementationOnce(() => response({ text: '手工优化稿' }))
    vi.stubGlobal('fetch', fetchMock)

    expect(await getTranscript(7)).toEqual(detail)
    expect(await saveOptimizedTranscript(7, '手工优化稿')).toBe('手工优化稿')
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      '/api/tasks/7/transcript/optimized',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({ text: '手工优化稿' }),
      }),
    )
  })

  it('shows the backend error detail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => response({ detail: '链接不受支持' }, false, 400)),
    )

    await expect(importVideos(['bad'])).rejects.toThrow('链接不受支持')
  })

  it('shows a friendly network error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))),
    )

    await expect(listTasks()).rejects.toThrow(
      '无法连接本机后端，请确认应用服务已经启动',
    )
  })
})

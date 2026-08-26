import { describe, expect, it, vi } from 'vitest'
import {
  browserWindowOptions,
  desktopPreloadPath,
  forwardAsrConnection,
  isAllowedNavigation,
  shouldInterceptClose,
} from '../src/main.js'

describe('desktop window security', () => {
  it('uses context isolation without renderer Node access', () => {
    const options = browserWindowOptions('E:\\App\\preload.js')

    expect(options.webPreferences).toMatchObject({
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    })
  })

  it('loads a CommonJS preload script compatible with Electron sandboxing', () => {
    expect(desktopPreloadPath('E:\\App\\dist')).toBe('E:\\App\\dist\\preload.cjs')
  })

  it('allows only the current local backend origin', () => {
    expect(isAllowedNavigation('http://127.0.0.1:49152/tasks/1', 'http://127.0.0.1:49152')).toBe(true)
    expect(isAllowedNavigation('https://example.com', 'http://127.0.0.1:49152')).toBe(false)
    expect(isAllowedNavigation('http://127.0.0.1:8000', 'http://127.0.0.1:49152')).toBe(false)
  })

  it('intercepts window close so the app can hide to the system tray', () => {
    expect(shouldInterceptClose(false)).toBe(true)
    expect(shouldInterceptClose(true)).toBe(false)
  })
  it('forwards Volcengine test credentials only to the active random loopback backend', async () => {
    const fetcher = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true, text: '测试连接成功' }),
    })
    await expect(
      forwardAsrConnection('http://127.0.0.1:49152', {
        provider: 'volcengine',
        appId: 'app',
        accessToken: 'token',
        resourceId: 'volc.seedasr.auc',
        confirmCharge: true,
      }, fetcher),
    ).resolves.toEqual({ ok: true, text: '测试连接成功' })
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/desktop/asr/test-connection',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          provider: 'volcengine',
          app_id: 'app',
          access_token: 'token',
          resource_id: 'volc.seedasr.auc',
          confirm_charge: true,
        }),
      }),
    )
  })

  it('rejects connection tests without an active random loopback backend', async () => {
    const fetcher = vi.fn()
    const request = {
      provider: 'volcengine' as const,
      appId: 'app',
      accessToken: 'token',
      resourceId: 'volc.seedasr.auc' as const,
      confirmCharge: true,
    }
    await expect(forwardAsrConnection(null, request, fetcher)).rejects.toThrow('本地后端')
    await expect(forwardAsrConnection('https://example.com', request, fetcher)).rejects.toThrow('本地后端')
    expect(fetcher).not.toHaveBeenCalled()
  })

  it('redacts the Access Token from backend connection-test errors', async () => {
    const fetcher = vi.fn().mockResolvedValue({
      ok: false,
      json: async () => ({ detail: 'authentication failed for token' }),
    })
    await expect(
      forwardAsrConnection('http://127.0.0.1:49152', {
        provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true,
      }, fetcher),
    ).rejects.toThrow('<redacted>')
  })
  it('redacts an Access Token included in a successful backend connection result', async () => {
    const fetcher = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true, text: 'token' }),
    })
    await expect(
      forwardAsrConnection('http://127.0.0.1:49152', {
        provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true,
      }, fetcher),
    ).resolves.toEqual({ ok: true, text: '<redacted>' })
  })
})

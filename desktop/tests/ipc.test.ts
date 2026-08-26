import { describe, expect, it, vi } from 'vitest'
import { registerDesktopIpc, validateDataRoot, validateSetupInput } from '../src/ipc.js'

describe('desktop IPC validation', () => {
  it('accepts an absolute data directory and independent engine choices', () => {
    expect(
      validateSetupInput({
        dataRoot: 'E:\\VideoTranscriptData',
        asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', apiKey: 'secret', allowUpload: true },
        llm: { mode: 'local' },
      }),
    ).toMatchObject({ dataRoot: 'E:\\VideoTranscriptData' })
  })

  it('rejects relative and drive-root data paths', () => {
    expect(() => validateDataRoot('relative/data')).toThrow('绝对路径')
    expect(() => validateDataRoot('E:\\')).toThrow('磁盘根目录')
  })

  it('rejects insecure remote API addresses', () => {
    expect(() =>
      validateSetupInput({
        dataRoot: 'E:\\Data',
        asr: { mode: 'api', baseUrl: 'http://api.example/v1', model: 'whisper-1', apiKey: 'secret', allowUpload: true },
        llm: { mode: 'local' },
      }),
    ).toThrow('HTTPS')
  })

  it('accepts Volcengine ASR with upload consent', () => {
    expect(
      validateSetupInput({
        dataRoot: 'E:\\Data',
        asr: {
          mode: 'api',
          provider: 'volcengine',
          appId: '5722013751',
          accessToken: 'access-token',
          resourceId: 'volc.seedasr.auc',
          allowUpload: true,
        },
        llm: { mode: 'local' },
      }).asr,
    ).toMatchObject({ provider: 'volcengine', appId: '5722013751' })
  })

  it('rejects Volcengine ASR without explicit upload consent', () => {
    expect(() =>
      validateSetupInput({
        dataRoot: 'E:\\Data',
        asr: {
          mode: 'api',
          provider: 'volcengine',
          appId: '5722013751',
          accessToken: 'access-token',
          resourceId: 'volc.seedasr.auc',
          allowUpload: false,
        },
        llm: { mode: 'local' },
      }),
    ).toThrow('同意上传音频')
  })
  it('requires explicit charge confirmation and forwards Volcengine credentials only to the connection tester', async () => {
    const handlers = new Map<string, (_event: unknown, value: unknown) => Promise<unknown>>()
    const testConnection = vi.fn().mockResolvedValue({ ok: true, text: '连接成功' })
    registerDesktopIpc({
      ipcMain: { handle: (channel, handler) => handlers.set(channel, handler as never) },
      dialog: { showOpenDialog: vi.fn() },
      store: {} as never,
      onSetupSaved: vi.fn(),
      onTestAsrConnection: testConnection,
    })

    const handler = handlers.get('desktop:test-asr-connection')!
    await expect(
      handler({}, { provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: false }),
    ).rejects.toThrow('确认')
    await expect(
      handler({}, { provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true }),
    ).resolves.toEqual({ ok: true, text: '连接成功' })

    expect(testConnection).toHaveBeenCalledWith(expect.objectContaining({ accessToken: 'token' }))
  })

  it('redacts the Access Token from connection-test errors', async () => {
    const handlers = new Map<string, (_event: unknown, value: unknown) => Promise<unknown>>()
    registerDesktopIpc({
      ipcMain: { handle: (channel, handler) => handlers.set(channel, handler as never) },
      dialog: { showOpenDialog: vi.fn() },
      store: {} as never,
      onSetupSaved: vi.fn(),
      onTestAsrConnection: vi.fn().mockRejectedValue(new Error('token rejected: token')),
    })

    const failure = handlers
      .get('desktop:test-asr-connection')!({}, { provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true })
    await expect(failure).rejects.toThrow('<redacted>')
    await expect(failure).rejects.not.toThrow('token')
  })
  it('never returns an Access Token when a connection tester includes it in a success response', async () => {
    const handlers = new Map<string, (_event: unknown, value: unknown) => Promise<unknown>>()
    registerDesktopIpc({
      ipcMain: { handle: (channel, handler) => handlers.set(channel, handler as never) },
      dialog: { showOpenDialog: vi.fn() },
      store: {} as never,
      onSetupSaved: vi.fn(),
      onTestAsrConnection: vi.fn().mockResolvedValue({ ok: true, text: 'token' }),
    })

    await expect(
      handlers.get('desktop:test-asr-connection')!({}, {
        provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true,
      }),
    ).resolves.toEqual({ ok: true, text: '<redacted>' })
  })

  it('does not reuse a Volcengine token as an OpenAI-compatible ASR key', async () => {
    const handlers = new Map<string, (_event: unknown, value: unknown) => Promise<unknown>>()
    const store = {
      load: vi.fn().mockResolvedValue({
        schemaVersion: 1, dataRoot: 'E:\\Data', setupComplete: true,
        asr: { mode: 'api', provider: 'volcengine', appId: 'app', resourceId: 'volc.seedasr.auc', hasKey: true, allowUpload: true },
        llm: { mode: 'local' },
      }),
      getSecret: vi.fn().mockResolvedValue('volc-token'), setSecret: vi.fn(), save: vi.fn(),
    }
    registerDesktopIpc({
      ipcMain: { handle: (channel, handler) => handlers.set(channel, handler as never) },
      dialog: { showOpenDialog: vi.fn() }, store: store as never, onSetupSaved: vi.fn(), onTestAsrConnection: vi.fn(),
    })

    await expect(handlers.get('desktop:save-engine-settings')!({}, {
      asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', apiKey: '', allowUpload: true },
      llm: { mode: 'local' },
    })).rejects.toThrow('API 设置不完整')
    expect(store.getSecret).not.toHaveBeenCalledWith('asr')
  })

  it('does not reuse an OpenAI-compatible key as a Volcengine token', async () => {
    const handlers = new Map<string, (_event: unknown, value: unknown) => Promise<unknown>>()
    const store = {
      load: vi.fn().mockResolvedValue({
        schemaVersion: 1, dataRoot: 'E:\\Data', setupComplete: true,
        asr: { mode: 'api', provider: 'openai_compatible', baseUrl: 'https://api.example/v1', model: 'whisper-1', hasKey: true, allowUpload: true },
        llm: { mode: 'local' },
      }),
      getSecret: vi.fn().mockResolvedValue('openai-key'), setSecret: vi.fn(), save: vi.fn(),
    }
    registerDesktopIpc({
      ipcMain: { handle: (channel, handler) => handlers.set(channel, handler as never) },
      dialog: { showOpenDialog: vi.fn() }, store: store as never, onSetupSaved: vi.fn(), onTestAsrConnection: vi.fn(),
    })

    await expect(handlers.get('desktop:save-engine-settings')!({}, {
      asr: { mode: 'api', provider: 'volcengine', appId: 'app', accessToken: '', resourceId: 'volc.seedasr.auc', allowUpload: true },
      llm: { mode: 'local' },
    })).rejects.toThrow('火山引擎 APP ID、Access Token 或资源配置不完整')
    expect(store.getSecret).not.toHaveBeenCalledWith('asr')
  })
})

import { constants } from 'node:fs'
import { access, mkdir, statfs } from 'node:fs/promises'
import { isAbsolute, parse, resolve } from 'node:path'
import {
  ConfigStore,
  type AsrEngineChoice,
  type DesktopConfig,
  type EngineChoice,
} from './config-store.js'

export type SetupEngineInput =
  | { mode: 'local' }
  | { mode: 'api'; provider?: 'openai_compatible'; baseUrl: string; model: string; apiKey: string; allowUpload?: boolean }

export type SetupAsrInput =
  | SetupEngineInput
  | {
      mode: 'api'
      provider: 'volcengine'
      appId: string
      accessToken: string
      resourceId: 'volc.seedasr.auc'
      allowUpload: boolean
    }

export interface SetupInput {
  dataRoot: string
  asr: SetupAsrInput
  llm: SetupEngineInput
}

export function validateDataRoot(value: unknown): string {
  if (typeof value !== 'string' || !value.trim() || !isAbsolute(value)) {
    throw new Error('数据目录必须是绝对路径')
  }
  const normalized = resolve(value)
  if (normalized === parse(normalized).root) throw new Error('不能直接选择磁盘根目录')
  return normalized
}

function validateEngine(value: unknown, requireUploadConsent: boolean): SetupEngineInput {
  if (!value || typeof value !== 'object') throw new Error('引擎设置无效')
  const engine = value as Record<string, unknown>
  if (engine.mode === 'local') return { mode: 'local' }
  if (
    engine.mode !== 'api' ||
    typeof engine.baseUrl !== 'string' ||
    typeof engine.model !== 'string' ||
    typeof engine.apiKey !== 'string' ||
    !engine.model.trim() ||
    !engine.apiKey.trim()
  ) {
    throw new Error('API 设置不完整')
  }
  const url = new URL(engine.baseUrl)
  const localHttp =
    url.protocol === 'http:' && ['127.0.0.1', 'localhost', '::1'].includes(url.hostname)
  if (url.protocol !== 'https:' && !localHttp) {
    throw new Error('远程 API 地址必须使用 HTTPS')
  }
  if (requireUploadConsent && engine.allowUpload !== true) {
    throw new Error('使用在线语音识别前必须明确同意上传音频')
  }
  return {
    mode: 'api',
    baseUrl: url.toString().replace(/\/$/, ''),
    model: engine.model.trim(),
    apiKey: engine.apiKey,
    allowUpload: requireUploadConsent ? true : undefined,
  }
}

function validateAsr(value: unknown): SetupAsrInput {
  if (value && typeof value === 'object') {
    const engine = value as Record<string, unknown>
    if (engine.mode === 'api' && engine.provider === 'volcengine') {
      if (
        typeof engine.appId !== 'string' ||
        !engine.appId.trim() ||
        typeof engine.accessToken !== 'string' ||
        !engine.accessToken.trim() ||
        engine.resourceId !== 'volc.seedasr.auc'
      ) {
        throw new Error('火山引擎 APP ID、Access Token 或资源配置不完整')
      }
      if (engine.allowUpload !== true) {
        throw new Error('使用火山引擎前必须明确同意上传音频')
      }
      return {
        mode: 'api',
        provider: 'volcengine',
        appId: engine.appId.trim(),
        accessToken: engine.accessToken,
        resourceId: 'volc.seedasr.auc',
        allowUpload: true,
      }
    }
  }
  return validateEngine(value, true)
}

export function validateSetupInput(value: unknown): SetupInput {
  if (!value || typeof value !== 'object') throw new Error('首次设置内容无效')
  const input = value as Record<string, unknown>
  return {
    dataRoot: validateDataRoot(input.dataRoot),
    asr: validateAsr(input.asr),
    llm: validateEngine(input.llm, false),
  }
}

export function publicEngine(engine: SetupEngineInput): EngineChoice {
  if (engine.mode === 'local') return engine
  return {
    mode: 'api',
    baseUrl: engine.baseUrl,
    model: engine.model,
    hasKey: true,
    allowUpload: engine.allowUpload,
  }
}

export function publicAsr(engine: SetupAsrInput): AsrEngineChoice {
  if (engine.mode === 'local') return engine
  if (engine.provider === 'volcengine') {
    return {
      mode: 'api',
      provider: 'volcengine',
      appId: engine.appId,
      resourceId: engine.resourceId,
      hasKey: true,
      allowUpload: true,
    }
  }
  return { ...publicEngine(engine), provider: 'openai_compatible' } as AsrEngineChoice
}

function asrSecret(engine: SetupAsrInput): string | null {
  if (engine.mode === 'local') return null
  return engine.provider === 'volcengine' ? engine.accessToken : engine.apiKey
}

export interface AsrConnectionTestInput {
  provider: 'volcengine'
  appId: string
  accessToken: string
  resourceId: 'volc.seedasr.auc'
  confirmCharge: true
}

function validateAsrConnectionTestInput(value: unknown): AsrConnectionTestInput {
  if (!value || typeof value !== 'object') throw new Error('连接测试参数无效')
  const input = value as Record<string, unknown>
  if (input.confirmCharge !== true) throw new Error('请先确认本次测试会产生一次小额语音识别调用')
  if (
    input.provider !== 'volcengine' ||
    typeof input.appId !== 'string' ||
    !input.appId.trim() ||
    typeof input.accessToken !== 'string' ||
    !input.accessToken.trim() ||
    input.resourceId !== 'volc.seedasr.auc'
  ) {
    throw new Error('火山引擎连接测试参数不完整')
  }
  return {
    provider: 'volcengine',
    appId: input.appId.trim(),
    accessToken: input.accessToken,
    resourceId: 'volc.seedasr.auc',
    confirmCharge: true,
  }
}

function redactAccessToken(message: string, accessToken: string): string {
  return message.split(accessToken).join('<redacted>')
}
interface IpcMainLike {
  handle(channel: string, listener: (_event: unknown, ...args: unknown[]) => unknown): void
}

interface DialogLike {
  showOpenDialog(options: object): Promise<{ canceled: boolean; filePaths: string[] }>
}

export async function prepareDataRoot(path: string): Promise<void> {
  await mkdir(path, { recursive: true })
  await access(path, constants.R_OK | constants.W_OK)
  const space = await statfs(path)
  const available = Number(space.bavail) * Number(space.bsize)
  if (available < 512 * 1024 * 1024) throw new Error('所选磁盘剩余空间不足 512 MB')
}

export function registerDesktopIpc(options: {
  ipcMain: IpcMainLike
  dialog: DialogLike
  store: ConfigStore
  onSetupSaved: (config: DesktopConfig) => Promise<void>
  onTestAsrConnection: (input: AsrConnectionTestInput) => Promise<{ ok: true; text: string }>
  onTestLlmConnection?: (input: { baseUrl: string; model: string; apiKey: string }) => Promise<{ ok: true; text: string }>
}): void {
  const { ipcMain, dialog, store, onSetupSaved, onTestAsrConnection, onTestLlmConnection } = options
  ipcMain.handle('desktop:get-setup-state', async () => {
    const config = await store.load()
    return { setupComplete: config.setupComplete, dataRoot: config.dataRoot }
  })
  ipcMain.handle('desktop:choose-data-root', async () => {
    const selected = await dialog.showOpenDialog({
      title: '选择视频文字稿数据保存位置',
      properties: ['openDirectory', 'createDirectory'],
    })
    return selected.canceled ? null : selected.filePaths[0] ?? null
  })
  ipcMain.handle('desktop:get-component-state', async () => [])
  ipcMain.handle('desktop:get-config', async () => {
    const config = await store.load()
    return { dataRoot: config.dataRoot, asr: config.asr, llm: config.llm }
  })
  ipcMain.handle('desktop:test-asr-connection', async (_event, value) => {
    const raw = value && typeof value === 'object' ? value as Record<string, unknown> : {}
    let resolved = raw
    if (typeof raw.accessToken !== 'string' || !raw.accessToken.trim()) {
      const current = await store.load()
      const mayReuseStoredToken =
        current.asr.mode === 'api' &&
        current.asr.provider === 'volcengine' &&
        raw.provider === 'volcengine' &&
        raw.appId === current.asr.appId &&
        raw.resourceId === current.asr.resourceId
      if (mayReuseStoredToken) {
        resolved = { ...raw, accessToken: (await store.getSecret('asr')) ?? '' }
      }
    }
    const input = validateAsrConnectionTestInput(resolved)
    try {
      const result = await onTestAsrConnection(input)
      return { ok: true, text: redactAccessToken(result.text, input.accessToken) }
    } catch (error) {
      const message = error instanceof Error ? error.message : '连接测试失败'
      throw new Error(redactAccessToken(message, input.accessToken))
    }
  })
  ipcMain.handle('desktop:test-llm-connection', async (_event, value) => {
    if (!value || typeof value !== 'object') throw new Error('文稿优化连接测试参数无效')
    const raw = value as Record<string, unknown>
    let apiKey = typeof raw.apiKey === 'string' ? raw.apiKey : ''
    if (!apiKey.trim()) {
      const current = await store.load()
      const reusable = current.llm.mode === 'api' && raw.baseUrl === current.llm.baseUrl && raw.model === current.llm.model
      if (reusable) apiKey = (await store.getSecret('llm')) ?? ''
    }
    if (typeof raw.baseUrl !== 'string' || !raw.baseUrl.trim() || typeof raw.model !== 'string' || !raw.model.trim() || !apiKey.trim()) {
      throw new Error('请完整填写文稿优化 Base URL、模型名称和 API Key')
    }
    if (!onTestLlmConnection) throw new Error('文稿优化连接测试不可用')
    return onTestLlmConnection({ baseUrl: raw.baseUrl.trim().replace(/\/$/, ''), model: raw.model.trim(), apiKey })
  })
  ipcMain.handle('desktop:save-setup', async (_event, value) => {
    const input = validateSetupInput(value)
    await prepareDataRoot(input.dataRoot)
    const asrKey = asrSecret(input.asr)
    if (asrKey) await store.setSecret('asr', asrKey)
    if (input.llm.mode === 'api') await store.setSecret('llm', input.llm.apiKey)
    const config: DesktopConfig = {
      schemaVersion: 1,
      dataRoot: input.dataRoot,
      setupComplete: true,
      asr: publicAsr(input.asr),
      llm: publicEngine(input.llm),
    }
    await store.save(config)
    await onSetupSaved(config)
  })
  ipcMain.handle('desktop:save-engine-settings', async (_event, value) => {
    const current = await store.load()
    if (!current.dataRoot || !value || typeof value !== 'object') {
      throw new Error('桌面设置尚未完成')
    }
    const raw = value as Record<string, unknown>
    const withStoredKey = async (kind: 'asr' | 'llm') => {
      const candidate = raw[kind]
      if (!candidate || typeof candidate !== 'object') return candidate
      const engine = candidate as Record<string, unknown>
      if (engine.mode !== 'api') return candidate
      const existingAsrProvider =
        current.asr.mode === 'api'
          ? current.asr.provider === 'volcengine'
            ? 'volcengine'
            : 'openai_compatible'
          : null
      const submittedAsrProvider = engine.provider === 'volcengine' ? 'volcengine' : 'openai_compatible'
      const canReuseAsrSecret =
        kind !== 'asr' || (existingAsrProvider !== null && existingAsrProvider === submittedAsrProvider)
      if (kind === 'asr' && engine.provider === 'volcengine') {
        if (typeof engine.accessToken === 'string' && engine.accessToken.trim()) return candidate
        return canReuseAsrSecret ? { ...engine, accessToken: (await store.getSecret('asr')) ?? '' } : candidate
      }
      if (typeof engine.apiKey === 'string' && engine.apiKey.trim()) return candidate
      return canReuseAsrSecret ? { ...engine, apiKey: (await store.getSecret(kind)) ?? '' } : candidate
    }
    const input = validateSetupInput({
      dataRoot: current.dataRoot,
      asr: await withStoredKey('asr'),
      llm: await withStoredKey('llm'),
    })
    const supplied = value as {
      asr?: { provider?: unknown; apiKey?: unknown; accessToken?: unknown }
      llm?: { apiKey?: unknown }
    }
    if (
      input.asr.mode === 'api' &&
      input.asr.provider === 'volcengine' &&
      typeof supplied.asr?.accessToken === 'string' &&
      supplied.asr.accessToken
    ) {
      await store.setSecret('asr', supplied.asr.accessToken)
    } else if (
      input.asr.mode === 'api' &&
      typeof supplied.asr?.apiKey === 'string' &&
      supplied.asr.apiKey
    ) {
      await store.setSecret('asr', supplied.asr.apiKey)
    }
    if (input.llm.mode === 'api' && typeof supplied.llm?.apiKey === 'string' && supplied.llm.apiKey) {
      await store.setSecret('llm', supplied.llm.apiKey)
    }
    await store.save({
      ...current,
      asr: publicAsr(input.asr),
      llm: publicEngine(input.llm),
    })
  })
}

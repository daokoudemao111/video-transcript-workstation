import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { randomUUID } from 'node:crypto'

export type EngineChoice =
  | { mode: 'local' }
  | {
      mode: 'api'
      provider?: 'openai_compatible'
      baseUrl: string
      model: string
      hasKey: boolean
      allowUpload?: boolean
    }

export type AsrEngineChoice =
  | EngineChoice
  | {
      mode: 'api'
      provider: 'volcengine'
      appId: string
      resourceId: 'volc.seedasr.auc'
      hasKey: boolean
      allowUpload: boolean
    }

export interface DesktopConfig {
  schemaVersion: 1
  dataRoot: string | null
  setupComplete: boolean
  asr: AsrEngineChoice
  llm: EngineChoice
}

export interface SecretCrypto {
  available(): boolean
  encrypt(value: string): Buffer
  decrypt(value: Buffer): string
}

const defaults = (): DesktopConfig => ({
  schemaVersion: 1,
  dataRoot: null,
  setupComplete: false,
  asr: { mode: 'local' },
  llm: { mode: 'local' },
})

function parseEngine(value: unknown): EngineChoice {
  if (!value || typeof value !== 'object') throw new Error('引擎配置无效')
  const engine = value as Record<string, unknown>
  if (engine.mode === 'local') return { mode: 'local' }
  if (
    engine.mode === 'api' &&
    typeof engine.baseUrl === 'string' &&
    typeof engine.model === 'string' &&
    typeof engine.hasKey === 'boolean'
  ) {
    return {
      mode: 'api',
      baseUrl: engine.baseUrl,
      model: engine.model,
      hasKey: engine.hasKey,
      allowUpload: engine.allowUpload === true,
    }
  }
  throw new Error('引擎配置无效')
}

function parseAsrEngine(value: unknown): AsrEngineChoice {
  if (value && typeof value === 'object') {
    const engine = value as Record<string, unknown>
    if (
      engine.mode === 'api' &&
      engine.provider === 'volcengine' &&
      typeof engine.appId === 'string' &&
      typeof engine.hasKey === 'boolean' &&
      engine.resourceId === 'volc.seedasr.auc'
    ) {
      return {
        mode: 'api',
        provider: 'volcengine',
        appId: engine.appId,
        resourceId: 'volc.seedasr.auc',
        hasKey: engine.hasKey,
        allowUpload: engine.allowUpload === true,
      }
    }
  }
  const engine = parseEngine(value)
  return engine.mode === 'api'
    ? { ...engine, provider: 'openai_compatible' }
    : engine
}

function parseConfig(value: unknown): DesktopConfig {
  if (!value || typeof value !== 'object') throw new Error('桌面配置无效')
  const data = value as Record<string, unknown>
  if (
    data.schemaVersion !== 1 ||
    (data.dataRoot !== null && typeof data.dataRoot !== 'string') ||
    typeof data.setupComplete !== 'boolean'
  ) {
    throw new Error('桌面配置无效')
  }
  return {
    schemaVersion: 1,
    dataRoot: data.dataRoot as string | null,
    setupComplete: data.setupComplete,
    asr: parseAsrEngine(data.asr),
    llm: parseEngine(data.llm),
  }
}

export class ConfigStore {
  private readonly configPath: string
  private readonly secretsPath: string

  constructor(
    private readonly root: string,
    private readonly crypto: SecretCrypto,
  ) {
    this.configPath = join(root, 'desktop-config.json')
    this.secretsPath = join(root, 'secrets.json')
  }

  async load(): Promise<DesktopConfig> {
    try {
      return parseConfig(JSON.parse(await readFile(this.configPath, 'utf8')))
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return defaults()
      const corruptPath = `${this.configPath}.corrupt-${Date.now()}`
      await rename(this.configPath, corruptPath).catch(() => undefined)
      throw new Error('桌面配置文件已损坏，已隔离原文件', { cause: error })
    }
  }

  async save(config: DesktopConfig): Promise<void> {
    const validated = parseConfig(config)
    await mkdir(this.root, { recursive: true })
    await this.atomicWrite(this.configPath, JSON.stringify(validated, null, 2))
  }

  async setSecret(kind: 'asr' | 'llm', value: string): Promise<void> {
    if (!this.crypto.available()) throw new Error('系统加密不可用，无法安全保存 API Key')
    const secrets = await this.loadSecrets()
    secrets[kind] = this.crypto.encrypt(value).toString('base64')
    await mkdir(this.root, { recursive: true })
    await this.atomicWrite(this.secretsPath, JSON.stringify(secrets))
  }

  async getSecret(kind: 'asr' | 'llm'): Promise<string | null> {
    const encoded = (await this.loadSecrets())[kind]
    if (!encoded) return null
    if (!this.crypto.available()) throw new Error('系统加密不可用，无法读取 API Key')
    return this.crypto.decrypt(Buffer.from(encoded, 'base64'))
  }

  private async loadSecrets(): Promise<Partial<Record<'asr' | 'llm', string>>> {
    try {
      return JSON.parse(await readFile(this.secretsPath, 'utf8')) as Partial<
        Record<'asr' | 'llm', string>
      >
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return {}
      throw new Error('加密密钥文件已损坏', { cause: error })
    }
  }

  private async atomicWrite(path: string, content: string): Promise<void> {
    const temporary = `${path}.${randomUUID()}.tmp`
    await writeFile(temporary, content, { encoding: 'utf8', mode: 0o600 })
    await rename(temporary, path)
  }
}

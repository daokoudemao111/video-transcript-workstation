import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { ConfigStore, type SecretCrypto } from '../src/config-store.js'

const roots: string[] = []

async function temporaryRoot() {
  const root = await mkdtemp(join(tmpdir(), 'vtw-desktop-config-'))
  roots.push(root)
  return root
}

const crypto: SecretCrypto = {
  available: () => true,
  encrypt: (value) => Buffer.from(`encrypted:${value}`, 'utf8'),
  decrypt: (value) => value.toString('utf8').replace(/^encrypted:/, ''),
}

afterEach(async () => {
  await Promise.all(roots.splice(0).map((root) => rm(root, { recursive: true, force: true })))
})

describe('ConfigStore', () => {
  it('returns safe defaults when no configuration exists', async () => {
    const store = new ConfigStore(await temporaryRoot(), crypto)

    expect(await store.load()).toEqual({
      schemaVersion: 1,
      dataRoot: null,
      setupComplete: false,
      asr: { mode: 'local' },
      llm: { mode: 'local' },
    })
  })

  it('saves configuration atomically and validates engine fields', async () => {
    const root = await temporaryRoot()
    const store = new ConfigStore(root, crypto)

    await store.save({
      schemaVersion: 1,
      dataRoot: 'E:\\VideoTranscriptData',
      setupComplete: true,
      asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', hasKey: true },
      llm: { mode: 'local' },
    })

    expect((await store.load()).setupComplete).toBe(true)
    expect(await readFile(join(root, 'desktop-config.json'), 'utf8')).toContain('whisper-1')
  })

  it('migrates a legacy API ASR choice to the OpenAI-compatible provider', async () => {
    const root = await temporaryRoot()
    await writeFile(
      join(root, 'desktop-config.json'),
      JSON.stringify({
        schemaVersion: 1,
        dataRoot: 'E:\\Data',
        setupComplete: true,
        asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', hasKey: true },
        llm: { mode: 'local' },
      }),
      'utf8',
    )

    expect((await new ConfigStore(root, crypto).load()).asr).toMatchObject({
      mode: 'api',
      provider: 'openai_compatible',
    })
  })

  it('persists Volcengine identifiers without writing the access token', async () => {
    const root = await temporaryRoot()
    const store = new ConfigStore(root, crypto)

    await store.save({
      schemaVersion: 1,
      dataRoot: 'E:\\VideoTranscriptData',
      setupComplete: true,
      asr: {
        mode: 'api',
        provider: 'volcengine',
        appId: '5722013751',
        resourceId: 'volc.seedasr.auc',
        hasKey: true,
        allowUpload: true,
      },
      llm: { mode: 'local' },
    })
    await store.setSecret('asr', 'volc-access-token')

    const publicConfig = await readFile(join(root, 'desktop-config.json'), 'utf8')
    expect(publicConfig).toContain('5722013751')
    expect(publicConfig).not.toContain('volc-access-token')
  })

  it('encrypts API keys and never writes plaintext', async () => {
    const root = await temporaryRoot()
    const store = new ConfigStore(root, crypto)

    await store.setSecret('asr', 'sk-private-value')

    expect(await store.getSecret('asr')).toBe('sk-private-value')
    expect(await readFile(join(root, 'secrets.json'), 'utf8')).not.toContain('sk-private-value')
  })

  it('rejects secret persistence when OS encryption is unavailable', async () => {
    const store = new ConfigStore(await temporaryRoot(), {
      available: () => false,
      encrypt: () => Buffer.alloc(0),
      decrypt: () => '',
    })

    await expect(store.setSecret('llm', 'secret')).rejects.toThrow('系统加密不可用')
  })

  it('moves corrupt configuration aside instead of accepting it', async () => {
    const root = await temporaryRoot()
    await writeFile(join(root, 'desktop-config.json'), '{broken', 'utf8')
    const store = new ConfigStore(root, crypto)

    await expect(store.load()).rejects.toThrow('桌面配置文件已损坏')
  })
})

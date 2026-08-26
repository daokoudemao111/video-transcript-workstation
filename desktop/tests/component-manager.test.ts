import { describe, expect, it } from 'vitest'
import { ComponentManager, type ComponentManifest } from '../src/component-manager.js'

const manifest: ComponentManifest = {
  id: 'whisper-large-v3', version: '1.0.0', source: 'https://huggingface.co/example/model',
  expectedDownloadBytes: 3_000_000_000, expectedInstalledBytes: 3_000_000_000,
  targetSubdir: 'models/whisper', integrity: 'sha256-abc',
}

describe('ComponentManager', () => {
  it('requires approval bound to the exact manifest before install', async () => {
    const manager = new ComponentManager('E:\\VideoData', [manifest], { fetch: async () => { throw new Error('network') } })
    expect(manager.plan('whisper-large-v3')).toMatchObject({ id: manifest.id, expectedDownloadBytes: manifest.expectedDownloadBytes })
    await expect(manager.install('whisper-large-v3')).rejects.toThrow('尚未批准')
    const approval = manager.approve('whisper-large-v3', manager.manifestDigest(manifest))
    expect(approval).toBe(true)
    await expect(manager.install('whisper-large-v3')).rejects.toThrow('network')
  })

  it('does not plan AI components for API-only engines', () => {
    const manager = new ComponentManager('E:\\VideoData', [manifest])
    expect(manager.requiredFor({ asr: 'api', llm: 'api' })).toEqual([])
    expect(manager.requiredFor({ asr: 'local', llm: 'api' })).toEqual([manifest.id])
  })
})

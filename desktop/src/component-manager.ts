import { createHash } from 'node:crypto'
import { mkdir, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'

export interface ComponentManifest {
  id: string; version: string; source: string; expectedDownloadBytes: number
  expectedInstalledBytes: number; targetSubdir: string; integrity: string
}

interface FetchLike { (url: string, init?: { headers?: Record<string, string> }): Promise<{ ok: boolean; arrayBuffer(): Promise<ArrayBuffer> }> }

export class ComponentManager {
  private readonly approved = new Set<string>()
  constructor(private readonly dataRoot: string, private readonly manifests: ComponentManifest[], private readonly deps: { fetch?: FetchLike } = {}) {}

  plan(id: string): ComponentManifest {
    const manifest = this.manifests.find((item) => item.id === id)
    if (!manifest) throw new Error('组件不存在')
    return { ...manifest }
  }

  manifestDigest(manifest: ComponentManifest): string {
    return createHash('sha256').update(JSON.stringify(manifest)).digest('hex')
  }

  approve(id: string, digest: string): boolean {
    const manifest = this.plan(id)
    if (this.manifestDigest(manifest) !== digest) throw new Error('组件清单已变化，请重新确认下载信息')
    this.approved.add(id)
    return true
  }

  requiredFor(choice: { asr: 'local' | 'api'; llm: 'local' | 'api' }): string[] {
    const result: string[] = []
    if (choice.asr === 'local' && this.manifests.some((item) => item.id === 'whisper-large-v3')) result.push('whisper-large-v3')
    if (choice.llm === 'local' && this.manifests.some((item) => item.id === 'local-llm')) result.push('local-llm')
    return result
  }

  async install(id: string): Promise<string> {
    if (!this.approved.has(id)) throw new Error('组件尚未批准下载')
    const manifest = this.plan(id)
    const source = new URL(manifest.source)
    if (source.protocol !== 'https:') throw new Error('组件来源必须使用 HTTPS')
    const target = resolve(this.dataRoot, manifest.targetSubdir)
    if (!target.toLowerCase().startsWith(resolve(this.dataRoot).toLowerCase() + '\\')) throw new Error('组件目标目录越界')
    const response = await (this.deps.fetch ?? fetch)(manifest.source)
    if (!response.ok) throw new Error('组件下载失败')
    await mkdir(target, { recursive: true })
    const part = join(target, `${manifest.id}.part`)
    await writeFile(part, Buffer.from(await response.arrayBuffer()))
    return part
  }
}

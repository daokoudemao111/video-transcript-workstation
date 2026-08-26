import { spawn as nodeSpawn } from 'node:child_process'
import { createServer } from 'node:net'
import { once } from 'node:events'

export interface ChildProcessLike extends NodeJS.EventEmitter {
  pid?: number
  exitCode: number | null
  stderr: NodeJS.EventEmitter | null
  kill(signal?: NodeJS.Signals): boolean
}

export interface BackendLaunch {
  executable: string
  runtimeRoot: string
  frontendRoot: string
  toolsRoot?: string
  cwd?: string
  engineConfig?: string
  asrApiKey?: string | null
  llmApiKey?: string | null
}

interface SupervisorDependencies {
  reservePort(): Promise<number>
  spawn(executable: string, args: string[], options: Record<string, unknown>): ChildProcessLike
  healthCheck(origin: string): Promise<boolean>
  terminateTree(pid: number): Promise<void>
  delay(milliseconds: number): Promise<void>
}

function sanitize(value: string): string {
  return value
    .replace(/(authorization|api[_-]?key|token|cookie)(\s*[:=]\s*)\S+/gi, '$1$2<redacted>')
    .slice(-2000)
}

async function reserveLoopbackPort(): Promise<number> {
  const server = createServer()
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('无法分配本机端口')
  const port = address.port
  server.close()
  await once(server, 'close')
  return port
}

async function terminateWindowsTree(pid: number): Promise<void> {
  const child = nodeSpawn('taskkill', ['/PID', String(pid), '/T', '/F'], {
    windowsHide: true,
    stdio: 'ignore',
    shell: false,
  })
  await once(child, 'exit')
}

const defaults: SupervisorDependencies = {
  reservePort: reserveLoopbackPort,
  spawn: (executable, args, options) => nodeSpawn(executable, args, options),
  healthCheck: async (origin) => {
    try {
      const response = await fetch(`${origin}/api/health`, { signal: AbortSignal.timeout(1500) })
      return response.ok
    } catch {
      return false
    }
  },
  terminateTree: terminateWindowsTree,
  delay: (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
}

export class BackendSupervisor {
  private child: ChildProcessLike | null = null
  private readonly stderr: string[] = []

  constructor(
    private readonly launch: BackendLaunch,
    private readonly dependencies: SupervisorDependencies = defaults,
  ) {}

  async start(): Promise<{ origin: string; pid: number }> {
    if (this.child) throw new Error('本机后台服务已经启动')
    const port = await this.dependencies.reservePort()
    const origin = `http://127.0.0.1:${port}`
    const args = [
      '--host',
      '127.0.0.1',
      '--port',
      String(port),
      '--runtime-root',
      this.launch.runtimeRoot,
      '--frontend-root',
      this.launch.frontendRoot,
      ...(this.launch.toolsRoot ? ['--tools-root', this.launch.toolsRoot] : []),
      '--parent-stdin-watch',
    ]
    const child = this.dependencies.spawn(this.launch.executable, args, {
      cwd: this.launch.cwd,
      env: {
        ...process.env,
        VTW_DESKTOP: '1',
        ...(this.launch.engineConfig ? { VTW_ENGINE_CONFIG: this.launch.engineConfig } : {}),
        ...(this.launch.asrApiKey ? { VTW_ASR_API_KEY: this.launch.asrApiKey } : {}),
        ...(this.launch.llmApiKey ? { VTW_LLM_API_KEY: this.launch.llmApiKey } : {}),
      },
      shell: false,
      windowsHide: true,
      // Windows closes this pipe if Electron exits normally, crashes, or is terminated.
      stdio: ['pipe', 'ignore', 'pipe'],
    })
    if (!child.pid) throw new Error('本机后台服务未能创建进程')
    this.child = child
    child.stderr?.on('data', (chunk) => this.stderr.push(sanitize(String(chunk))))

    for (let attempt = 0; attempt < 120; attempt += 1) {
      if (await this.dependencies.healthCheck(origin)) return { origin, pid: child.pid }
      if (child.exitCode !== null) {
        const detail = this.stderr.join('').trim() || `退出码 ${child.exitCode}`
        this.child = null
        throw new Error(`本机后台服务启动失败：${detail}`)
      }
      await this.dependencies.delay(250)
    }
    await this.stop(0)
    throw new Error('本机后台服务启动超时，请查看运行日志')
  }

  async stop(graceMs = 3000): Promise<void> {
    const child = this.child
    this.child = null
    if (!child?.pid || child.exitCode !== null) return
    child.kill('SIGTERM')
    if (graceMs > 0) await this.dependencies.delay(graceMs)
    if (child.exitCode === null) await this.dependencies.terminateTree(child.pid)
  }
}

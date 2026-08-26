import { EventEmitter } from 'node:events'
import { describe, expect, it, vi } from 'vitest'
import { BackendSupervisor, type ChildProcessLike } from '../src/backend-supervisor.js'

class FakeChild extends EventEmitter implements ChildProcessLike {
  pid = 4321
  exitCode: number | null = null
  stderr = new EventEmitter()
  kill = vi.fn(() => true)
}

describe('BackendSupervisor', () => {
  it('starts the backend on a dynamic loopback port and waits for health', async () => {
    const child = new FakeChild()
    const spawn = vi.fn(() => child)
    const supervisor = new BackendSupervisor(
      {
        executable: 'backend.exe',
        runtimeRoot: 'E:\\Data',
        frontendRoot: 'E:\\App\\frontend',
        toolsRoot: 'E:\\App\\tools',
        engineConfig: '{"asr":{"mode":"local"},"llm":{"mode":"local"}}',
        asrApiKey: 'secret-asr',
        llmApiKey: 'secret-llm',
      },
      {
        reservePort: async () => 49152,
        spawn,
        healthCheck: async (origin) => origin === 'http://127.0.0.1:49152',
        terminateTree: async () => undefined,
        delay: async () => undefined,
      },
    )

    await expect(supervisor.start()).resolves.toEqual({
      origin: 'http://127.0.0.1:49152',
      pid: 4321,
    })
    expect(spawn).toHaveBeenCalledWith(
      'backend.exe',
      expect.arrayContaining(['--host', '127.0.0.1', '--port', '49152']),
      expect.objectContaining({ shell: false, windowsHide: true }),
    )
    expect(spawn.mock.calls[0][1]).toEqual(expect.arrayContaining(['--tools-root', 'E:\\App\\tools']))
    expect(spawn.mock.calls[0][1]).toContain('--parent-stdin-watch')
    const spawnCall = spawn.mock.calls[0]
    expect(spawnCall[1].join(' ')).not.toContain('secret-asr')
    expect(spawnCall[2]).toMatchObject({
      stdio: ['pipe', 'ignore', 'pipe'],
      env: expect.objectContaining({
        VTW_ASR_API_KEY: 'secret-asr',
        VTW_LLM_API_KEY: 'secret-llm',
      }),
    })
  })

  it('reports sanitized stderr when backend exits before health is ready', async () => {
    const child = new FakeChild()
    const supervisor = new BackendSupervisor(
      { executable: 'backend.exe', runtimeRoot: 'E:\\Data', frontendRoot: 'E:\\Frontend' },
      {
        reservePort: async () => 49153,
        spawn: () => child,
        healthCheck: async () => {
          child.stderr.emit('data', 'authorization: secret-value')
          child.exitCode = 1
          return false
        },
        terminateTree: async () => undefined,
        delay: async () => undefined,
      },
    )

    await expect(supervisor.start()).rejects.toThrow('authorization: <redacted>')
  })

  it('terminates only the owned process tree when stopping', async () => {
    const child = new FakeChild()
    const terminateTree = vi.fn(async () => undefined)
    const supervisor = new BackendSupervisor(
      { executable: 'backend.exe', runtimeRoot: 'E:\\Data', frontendRoot: 'E:\\Frontend' },
      {
        reservePort: async () => 49154,
        spawn: () => child,
        healthCheck: async () => true,
        terminateTree,
        delay: async () => undefined,
      },
    )
    await supervisor.start()

    await supervisor.stop(0)

    expect(terminateTree).toHaveBeenCalledWith(4321)
  })
})

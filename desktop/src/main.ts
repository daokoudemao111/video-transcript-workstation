import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { BrowserWindowConstructorOptions } from 'electron'
import { BackendSupervisor } from './backend-supervisor.js'
import { ConfigStore } from './config-store.js'
import { registerDesktopIpc, type AsrConnectionTestInput } from './ipc.js'

export function desktopPreloadPath(moduleRoot: string): string {
  return join(moduleRoot, 'preload.cjs')
}


interface FetchResponseLike {
  ok: boolean
  status?: number
  json(): Promise<unknown>
}

type FetchLike = (url: string, init: RequestInit) => Promise<FetchResponseLike>

function isRandomLoopbackOrigin(origin: string | null): origin is string {
  if (!origin) return false
  try {
    const parsed = new URL(origin)
    const port = Number(parsed.port)
    return (
      parsed.protocol === 'http:' &&
      parsed.hostname === '127.0.0.1' &&
      Number.isInteger(port) &&
      port >= 1 &&
      port <= 65535 &&
      parsed.origin === origin
    )
  } catch {
    return false
  }
}

function redactAccessToken(message: string, accessToken: string): string {
  return message.split(accessToken).join('<redacted>')
}

export async function forwardAsrConnection(
  activeOrigin: string | null,
  input: AsrConnectionTestInput,
  fetcher: FetchLike = fetch,
): Promise<{ ok: true; text: string }> {
  if (!isRandomLoopbackOrigin(activeOrigin)) {
    throw new Error('本地后端尚未启动，无法测试连接')
  }
  let response: FetchResponseLike
  try {
    response = await fetcher(`${activeOrigin}/api/desktop/asr/test-connection`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        provider: input.provider,
        app_id: input.appId,
        access_token: input.accessToken,
        resource_id: input.resourceId,
        confirm_charge: input.confirmCharge,
      }),
      signal: AbortSignal.timeout(10_000),
    })
  } catch (error) {
    const message = error instanceof Error ? error.message : '连接测试失败'
    throw new Error(redactAccessToken(message, input.accessToken))
  }
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // The desktop process never exposes raw backend response bodies to the renderer.
  }
  if (
    response.ok &&
    body &&
    typeof body === 'object' &&
    (body as { ok?: unknown }).ok === true &&
    typeof (body as { text?: unknown }).text === 'string'
  ) {
    return { ok: true, text: redactAccessToken((body as { text: string }).text, input.accessToken) }
  }
  const detail =
    body && typeof body === 'object' && typeof (body as { detail?: unknown }).detail === 'string'
      ? (body as { detail: string }).detail
      : '连接测试失败，请检查火山引擎配置后重试'
  throw new Error(redactAccessToken(detail, input.accessToken))
}

export async function forwardLlmConnection(
  activeOrigin: string | null,
  input: { baseUrl: string; model: string; apiKey: string },
  fetcher: FetchLike = fetch,
): Promise<{ ok: true; text: string }> {
  if (!isRandomLoopbackOrigin(activeOrigin)) throw new Error('本地后端尚未启动，无法测试连接')
  const response = await fetcher(`${activeOrigin}/api/desktop/llm/test-connection`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ base_url: input.baseUrl, model: input.model, api_key: input.apiKey }),
    signal: AbortSignal.timeout(20_000),
  })
  const body = await response.json().catch(() => null) as { ok?: boolean; text?: string; detail?: string } | null
  if (response.ok && body?.ok === true && typeof body.text === 'string') return { ok: true, text: body.text }
  throw new Error(typeof body?.detail === 'string' ? body.detail : '文稿优化连接测试失败')
}

export function browserWindowOptions(preload: string): BrowserWindowConstructorOptions {
  return {
    width: 1440,
    height: 900,
    minWidth: 1080,
    minHeight: 680,
    show: false,
    backgroundColor: '#f1f4f7',
    webPreferences: {
      preload,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  }
}

export function isAllowedNavigation(target: string, origin: string): boolean {
  try {
    return new URL(target).origin === origin
  } catch {
    return false
  }
}

export function shouldInterceptClose(quitting: boolean): boolean {
  return !quitting
}

export async function launchDesktop(): Promise<void> {
  const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, safeStorage } = await import('electron')
  if (!app.requestSingleInstanceLock()) {
    app.quit()
    return
  }
  await app.whenReady()
  // Remove Electron's platform default File/Edit/View/Window menu.
  Menu.setApplicationMenu(null)
  const moduleRoot = dirname(fileURLToPath(import.meta.url))
  const resources = process.resourcesPath
  const window = new BrowserWindow(browserWindowOptions(desktopPreloadPath(moduleRoot)))
  const frontendRoot = app.isPackaged
    ? join(resources, 'frontend')
    : join(dirname(moduleRoot), '..', 'frontend', 'dist')
  let supervisor: BackendSupervisor | null = null
  let activeOrigin: string | null = null
  let quitting = false
  let tray: InstanceType<typeof Tray> | null = null
  const configStore = new ConfigStore(app.getPath('userData'), {
    available: () => safeStorage.isEncryptionAvailable(),
    encrypt: (value) => safeStorage.encryptString(value),
    decrypt: (value) => safeStorage.decryptString(value),
  })

  const showWindow = () => {
    if (window.isMinimized()) window.restore()
    window.show()
    window.focus()
  }

  const quitCompletely = () => {
    if (quitting) return
    quitting = true
    void Promise.resolve(supervisor?.stop()).finally(() => {
      tray?.destroy()
      window.destroy()
      app.quit()
    })
  }

  const createTray = async () => {
    // Extract the executable's shell icon first. Tray treats a raw .exe path as
    // an image file and rejects it on Windows.
    const icon = await app.getFileIcon(process.execPath, { size: 'small' })
    if (icon.isEmpty()) throw new Error('系统托盘图标提取失败')
    tray = new Tray(icon)
    tray.setToolTip('视频文字稿工作台')
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: '打开主界面', click: showWindow },
      { type: 'separator' },
      { label: '彻底退出', click: quitCompletely },
    ]))
    tray.on('double-click', showWindow)
  }

  async function startWorkbench(runtimeRoot: string): Promise<void> {
    await supervisor?.stop()
    const config = await configStore.load()
    const engineConfig = JSON.stringify({
      asr:
        config.asr.mode === 'local'
          ? { mode: 'local' }
          : config.asr.provider === 'volcengine'
            ? {
                mode: 'api',
                provider: 'volcengine',
                app_id: config.asr.appId,
                resource_id: config.asr.resourceId,
                allow_upload: config.asr.allowUpload,
              }
            : {
                mode: 'api',
                provider: 'openai_compatible',
                base_url: config.asr.baseUrl,
                model: config.asr.model,
                allow_upload: config.asr.allowUpload === true,
              },
      llm:
        config.llm.mode === 'local'
          ? { mode: 'local' }
          : { mode: 'api', base_url: config.llm.baseUrl, model: config.llm.model },
    })
    supervisor = new BackendSupervisor({
      executable: app.isPackaged
        ? join(resources, 'backend', 'video-transcript-backend.exe')
        : join(dirname(moduleRoot), '..', '.venv', 'Scripts', 'python.exe'),
      runtimeRoot,
      frontendRoot,
      toolsRoot: app.isPackaged
        ? join(resources, 'tools')
        : join(dirname(moduleRoot), '..', 'packaging', 'tools'),
      cwd: app.isPackaged ? resources : join(dirname(moduleRoot), '..'),
      engineConfig,
      asrApiKey: config.asr.mode === 'api' ? await configStore.getSecret('asr') : null,
      llmApiKey: config.llm.mode === 'api' ? await configStore.getSecret('llm') : null,
    })
    const backend = await supervisor.start()
    activeOrigin = backend.origin
    await window.loadURL(backend.origin)
  }

  registerDesktopIpc({
    ipcMain,
    dialog,
    store: configStore,
    onSetupSaved: async (config) => {
      if (!config.dataRoot) throw new Error('尚未选择数据目录')
      await startWorkbench(config.dataRoot)
    },
    onTestAsrConnection: (input) => forwardAsrConnection(activeOrigin, input),
    onTestLlmConnection: (input) => forwardLlmConnection(activeOrigin, input),
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', (event, target) => {
    if (activeOrigin && !isAllowedNavigation(target, activeOrigin)) event.preventDefault()
  })
  try {
    const config = await configStore.load()
    if (config.setupComplete && config.dataRoot) {
      await startWorkbench(config.dataRoot)
    } else {
      await window.loadFile(join(frontendRoot, 'index.html'))
    }
    window.show()
    await createTray()
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    dialog.showErrorBox('视频文字稿工作台启动失败', message)
    quitting = true
    const failedSupervisor = supervisor as BackendSupervisor | null
    await failedSupervisor?.stop()
    window.destroy()
    app.quit()
    return
  }
  app.on('second-instance', () => {
    showWindow()
  })
  window.on('close', (event) => {
    if (!shouldInterceptClose(quitting)) return
    event.preventDefault()
    window.hide()
  })
  app.on('before-quit', (event) => {
    if (!quitting) {
      event.preventDefault()
      quitCompletely()
    }
  })
}

if (process.env.NODE_ENV !== 'test') {
  void launchDesktop().catch((error) => {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`)
    process.exitCode = 1
  })
}

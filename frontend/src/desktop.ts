export type DesktopEngineInput =
  | { mode: 'local' }
  | { mode: 'api'; baseUrl: string; model: string; apiKey: string; allowUpload?: boolean }

export type DesktopAsrInput =
  | DesktopEngineInput
  | {
      mode: 'api'
      provider: 'volcengine'
      appId: string
      accessToken: string
      resourceId: 'volc.seedasr.auc'
      allowUpload: boolean
    }

export type DesktopAsrConfig =
  | { mode: 'local' }
  | { mode: 'api'; provider?: 'openai_compatible'; baseUrl: string; model: string; hasKey: boolean; allowUpload?: boolean }
  | { mode: 'api'; provider: 'volcengine'; appId: string; resourceId: 'volc.seedasr.auc'; hasKey: boolean; allowUpload: boolean }

export interface DesktopSetupInput {
  dataRoot: string
  asr: DesktopAsrInput
  llm: DesktopEngineInput
}

export interface DesktopBridge {
  getSetupState(): Promise<{ setupComplete: boolean; dataRoot: string | null }>
  chooseDataRoot(): Promise<string | null>
  saveSetup(input: DesktopSetupInput): Promise<void>
  getComponentState(): Promise<unknown[]>
  getDesktopConfig?(): Promise<{
    dataRoot: string | null
    asr: DesktopAsrConfig
    llm: { mode: 'local' } | { mode: 'api'; baseUrl: string; model: string; hasKey: boolean; allowUpload?: boolean }
  }>
  saveEngineSettings?(input: {
    asr: DesktopAsrInput
    llm: DesktopEngineInput
  }): Promise<void>
  testAsrConnection(input: {
    provider: 'volcengine'
    appId: string
    accessToken: string
    resourceId: 'volc.seedasr.auc'
    confirmCharge: true
  }): Promise<{ ok: true; text: string }>
  testLlmConnection(input: { baseUrl: string; model: string; apiKey: string }): Promise<{ ok: true; text: string }>
}

export function desktopBridge(): DesktopBridge | null {
  return window.desktop ?? null
}

import { contextBridge, ipcRenderer } from 'electron'

const desktopApi = Object.freeze({
  getSetupState: () => ipcRenderer.invoke('desktop:get-setup-state'),
  chooseDataRoot: () => ipcRenderer.invoke('desktop:choose-data-root'),
  saveSetup: (input: unknown) => ipcRenderer.invoke('desktop:save-setup', input),
  getComponentState: () => ipcRenderer.invoke('desktop:get-component-state'),
  getDesktopConfig: () => ipcRenderer.invoke('desktop:get-config'),
  saveEngineSettings: (input: unknown) => ipcRenderer.invoke('desktop:save-engine-settings', input),
  testAsrConnection: (input: unknown) => ipcRenderer.invoke('desktop:test-asr-connection', input),
  testLlmConnection: (input: unknown) => ipcRenderer.invoke('desktop:test-llm-connection', input),
})

contextBridge.exposeInMainWorld('desktop', desktopApi)

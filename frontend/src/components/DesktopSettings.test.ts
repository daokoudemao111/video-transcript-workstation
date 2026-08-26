import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DesktopSettings from './DesktopSettings.vue'

afterEach(() => {
  delete window.desktop
  vi.restoreAllMocks()
})

describe('DesktopSettings', () => {
  it('shows the selected data directory and saves independent engine modes', async () => {
    const saveEngineSettings = vi.fn().mockResolvedValue(undefined)
    window.desktop = {
      getSetupState: vi.fn().mockResolvedValue({ setupComplete: true, dataRoot: 'E:\\Data' }),
      chooseDataRoot: vi.fn(),
      saveSetup: vi.fn(),
      getComponentState: vi.fn().mockResolvedValue([]),
      testAsrConnection: vi.fn(),
      getDesktopConfig: vi.fn().mockResolvedValue({
        dataRoot: 'E:\\Data',
        asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', hasKey: true },
        llm: { mode: 'local' },
      }),
      saveEngineSettings,
    }
    const wrapper = mount(DesktopSettings)
    await flushPromises()

    expect(wrapper.text()).toContain('E:\\Data')
    expect(wrapper.text()).toContain('已安全保存')
    expect(wrapper.text()).not.toContain('本地模式')
    await wrapper.get('[data-testid="save-engine-settings"]').trigger('click')
    await flushPromises()
    expect(saveEngineSettings).toHaveBeenCalled()
  })
  it('shows a saved Volcengine token placeholder and tests only after confirmation', async () => {
    const testAsrConnection = vi.fn().mockResolvedValue({ ok: true, text: '连接成功' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    window.desktop = {
      getSetupState: vi.fn(), chooseDataRoot: vi.fn(), saveSetup: vi.fn(), getComponentState: vi.fn(),
      getDesktopConfig: vi.fn().mockResolvedValue({
        dataRoot: 'E:\\Data',
        asr: { mode: 'api', provider: 'volcengine', appId: 'app', resourceId: 'volc.seedasr.auc', hasKey: true, allowUpload: true },
        llm: { mode: 'local' },
      }),
      saveEngineSettings: vi.fn(),
      testAsrConnection,
    }
    const wrapper = mount(DesktopSettings)
    await flushPromises()

    expect((wrapper.get('[data-testid="asr-provider"]').element as HTMLSelectElement).value).toBe('volcengine')
    expect(wrapper.get('[data-testid="volcengine-access-token"]').attributes('placeholder')).toContain('已安全保存')
    await wrapper.get('[data-testid="volcengine-access-token"]').setValue('replacement-token')
    await wrapper.get('[data-testid="test-volcengine"]').trigger('click')
    await flushPromises()

    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('产生一次'))
    expect(testAsrConnection).toHaveBeenCalledWith(expect.objectContaining({ accessToken: 'replacement-token' }))
    expect(wrapper.text()).toContain('连接成功')
  })
})

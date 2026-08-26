import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DesktopSetupWizard from './DesktopSetupWizard.vue'

afterEach(() => {
  delete window.desktop
  vi.restoreAllMocks()
})

describe('DesktopSetupWizard', () => {
  it('chooses a data directory and saves independent local/API modes', async () => {
    const saveSetup = vi.fn().mockResolvedValue(undefined)
    window.desktop = {
      getSetupState: vi.fn().mockResolvedValue({ setupComplete: false, dataRoot: null }),
      chooseDataRoot: vi.fn().mockResolvedValue('E:\\VideoTranscriptData'),
      saveSetup,
      getComponentState: vi.fn().mockResolvedValue([]),
      testAsrConnection: vi.fn(),
    }
    const wrapper = mount(DesktopSetupWizard)
    await wrapper.get('[data-testid="choose-data-root"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="asr-provider"]').setValue('openai_compatible')
    await wrapper.get('[data-testid="asr-base-url"]').setValue('https://api.example/v1')
    await wrapper.get('[data-testid="asr-model"]').setValue('whisper-1')
    await wrapper.get('[data-testid="asr-key"]').setValue('secret')
    await wrapper.get('[data-testid="asr-upload-consent"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(saveSetup).toHaveBeenCalledWith({
      dataRoot: 'E:\\VideoTranscriptData',
      asr: { mode: 'api', baseUrl: 'https://api.example/v1', model: 'whisper-1', apiKey: 'secret', allowUpload: true },
      llm: { mode: 'api', baseUrl: '', model: '', apiKey: '' },
    })
    expect(wrapper.emitted('complete')).toHaveLength(1)
  })

  it('does not change the directory when selection is cancelled', async () => {
    window.desktop = {
      getSetupState: vi.fn().mockResolvedValue({ setupComplete: false, dataRoot: null }),
      chooseDataRoot: vi.fn().mockResolvedValue(null),
      saveSetup: vi.fn(),
      getComponentState: vi.fn().mockResolvedValue([]),
      testAsrConnection: vi.fn(),
    }
    const wrapper = mount(DesktopSetupWizard)

    await wrapper.get('[data-testid="choose-data-root"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('尚未选择')
  })
  it('tests Volcengine only after cost confirmation and shows the returned text', async () => {
    const testAsrConnection = vi.fn().mockResolvedValue({ ok: true, text: '测试连接成功' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    window.desktop = {
      getSetupState: vi.fn(), chooseDataRoot: vi.fn(), saveSetup: vi.fn(), getComponentState: vi.fn(), testAsrConnection,
    }
    const wrapper = mount(DesktopSetupWizard)
    await wrapper.get('[data-testid="asr-provider"]').setValue('volcengine')
    await wrapper.get('[data-testid="volcengine-app-id"]').setValue('app')
    await wrapper.get('[data-testid="volcengine-access-token"]').setValue('token')
    await wrapper.get('[data-testid="test-volcengine"]').trigger('click')
    await flushPromises()

    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('产生一次'))
    expect(testAsrConnection).toHaveBeenCalledWith({
      provider: 'volcengine', appId: 'app', accessToken: 'token', resourceId: 'volc.seedasr.auc', confirmCharge: true,
    })
    expect(wrapper.text()).toContain('测试连接成功')
  })

  it('does not call Volcengine when the cost confirmation is cancelled', async () => {
    const testAsrConnection = vi.fn()
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    window.desktop = {
      getSetupState: vi.fn(), chooseDataRoot: vi.fn(), saveSetup: vi.fn(), getComponentState: vi.fn(), testAsrConnection,
    }
    const wrapper = mount(DesktopSetupWizard)
    await wrapper.get('[data-testid="asr-provider"]').setValue('volcengine')
    await wrapper.get('[data-testid="test-volcengine"]').trigger('click')

    expect(testAsrConnection).not.toHaveBeenCalled()
  })

  it('disables the Volcengine test button while a request is in progress', async () => {
    let resolveTest: ((value: { ok: true; text: string }) => void) | undefined
    const testAsrConnection = vi.fn(() => new Promise<{ ok: true; text: string }>((resolve) => { resolveTest = resolve }))
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    window.desktop = {
      getSetupState: vi.fn(), chooseDataRoot: vi.fn(), saveSetup: vi.fn(), getComponentState: vi.fn(), testAsrConnection,
    }
    const wrapper = mount(DesktopSetupWizard)
    await wrapper.get('[data-testid="asr-provider"]').setValue('volcengine')
    await wrapper.get('[data-testid="test-volcengine"]').trigger('click')

    expect(wrapper.get('[data-testid="test-volcengine"]').attributes('disabled')).toBeDefined()
    resolveTest?.({ ok: true, text: '已完成' })
    await flushPromises()
  })

  it('sanitizes Volcengine connection failures before displaying them', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    window.desktop = {
      getSetupState: vi.fn(), chooseDataRoot: vi.fn(), saveSetup: vi.fn(), getComponentState: vi.fn(),
      testAsrConnection: vi.fn().mockRejectedValue(new Error('token rejected: token')),
    }
    const wrapper = mount(DesktopSetupWizard)
    await wrapper.get('[data-testid="asr-provider"]').setValue('volcengine')
    await wrapper.get('[data-testid="test-volcengine"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('<redacted>')
    expect(wrapper.text()).not.toContain('token rejected')
  })
})

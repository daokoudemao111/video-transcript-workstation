import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import type { TranscriptDetail } from '../api'
import TranscriptPanel from './TranscriptPanel.vue'

const detail: TranscriptDetail = {
  task_id: 7, video_id: 'BV-test', language: 'zh', model_info: {},
  platform: { text: null, available: false, empty_message: '', segments: [] },
  asr: { text: '语音识别', available: true, empty_message: '', segments: [{ start_ms: 0, end_ms: 1000, text: '语音识别', confidence: null, source: 'asr', has_conflict: false }] },
  fused: { text: null, available: false, empty_message: '', segments: [], conflicts: [] },
  optimized: { summary: null, chapters: [], article: null, available: false, legacy: false },
}

describe('TranscriptPanel', () => {
  it('shows only ASR and optimized tabs', () => {
    const wrapper = mount(TranscriptPanel, { props: { detail } })
    expect(wrapper.get('[data-testid="tab-asr"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="tab-optimized"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="tab-platform"]').exists()).toBe(false)
  })

  it('generates and renders summary chapters and readable article', async () => {
    const wrapper = mount(TranscriptPanel, { props: { detail, generating: false } })
    await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
    await wrapper.get('[data-testid="generate-optimized"]').trigger('click')
    expect(wrapper.emitted('generate')).toHaveLength(1)
    await wrapper.setProps({ detail: { ...detail, optimized: { summary: '总结', chapters: [{ start_ms: 0, end_ms: 1000, title: '开场', description: '说明' }], article: '正文', available: true, legacy: false } } })
    expect(wrapper.get('[data-testid="optimization-summary"]').text()).toContain('总结')
    expect(wrapper.get('[data-testid="optimization-chapters"]').text()).toContain('00:00')
    expect(wrapper.get('[data-testid="optimization-article"]').text()).toContain('正文')
  })

  it('confirms before regenerating and copies the article', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const optimized = { summary: '总结', chapters: [], article: '正文', available: true, legacy: false }
    const wrapper = mount(TranscriptPanel, { props: { detail: { ...detail, optimized } } })
    await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
    await wrapper.get('[data-testid="generate-optimized"]').trigger('click')
    await wrapper.get('[data-testid="copy-current"]').trigger('click')
    await flushPromises()
    expect(window.confirm).toHaveBeenCalledOnce()
    expect(wrapper.emitted('generate')).toHaveLength(1)
    expect(writeText).toHaveBeenCalledWith('正文')
  })

  it('shows loading and error states', async () => {
    const wrapper = mount(TranscriptPanel, { props: { detail: null, loading: true } })
    expect(wrapper.text()).toContain('正在读取文字稿')
    await wrapper.setProps({ loading: false, error: '读取失败' })
    expect(wrapper.get('[role="alert"]').text()).toContain('读取失败')
  })

  it('keeps ASR available when optimized generation fails', async () => {
    const wrapper = mount(TranscriptPanel, { props: { detail, error: '生成失败' } })
    expect(wrapper.get('[data-testid="tab-asr"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('语音识别')
    await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('生成失败')
    await wrapper.get('[data-testid="tab-asr"]').trigger('click')
    expect(wrapper.text()).toContain('语音识别')
  })
})

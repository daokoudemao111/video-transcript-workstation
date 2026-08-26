import { mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useTransientNotice } from './useTransientNotice'

afterEach(() => vi.useRealTimers())

describe('useTransientNotice', () => {
  it('clears a notice ten seconds after the latest show call', () => {
    vi.useFakeTimers()
    const wrapper = mount(defineComponent({
      setup() { return useTransientNotice() },
      template: '<div />',
    }))
    const notice = wrapper.vm as unknown as ReturnType<typeof useTransientNotice>
    notice.show('第一个错误')
    vi.advanceTimersByTime(9_000)
    notice.show('第二个错误')
    vi.advanceTimersByTime(9_999)
    expect(notice.message).toBe('第二个错误')
    vi.advanceTimersByTime(1)
    expect(notice.message).toBe('')
    wrapper.unmount()
  })

  it('cancels its timer when the owner unmounts', () => {
    vi.useFakeTimers()
    const clearSpy = vi.spyOn(globalThis, 'clearTimeout')
    const wrapper = mount(defineComponent({
      setup() { const notice = useTransientNotice(); notice.show('错误'); return notice },
      template: '<div />',
    }))
    wrapper.unmount()
    expect(clearSpy).toHaveBeenCalled()
  })
})

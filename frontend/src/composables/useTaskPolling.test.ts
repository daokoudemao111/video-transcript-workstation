import { mount } from '@vue/test-utils'
import { defineComponent, onMounted } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useTaskPolling } from './useTaskPolling'

afterEach(() => {
  vi.useRealTimers()
})

function mountPoller(refresh: () => Promise<void>, processing: () => boolean) {
  return mount(
    defineComponent({
      setup() {
        const poller = useTaskPolling(refresh, processing, 2000)
        onMounted(poller.start)
        return () => null
      },
    }),
  )
}

describe('useTaskPolling', () => {
  it('recovers after a failed refresh', async () => {
    vi.useFakeTimers()
    const refresh = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(undefined)
    const wrapper = mountPoller(refresh, () => true)
    await vi.advanceTimersByTimeAsync(2000)
    expect(refresh).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('keeps polling when restarted during an outstanding refresh', async () => {
    vi.useFakeTimers()
    let finish!: () => void
    const refresh = vi.fn().mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve }))
      .mockResolvedValue(undefined)
    let restart!: () => void
    const wrapper = mount(defineComponent({ setup() {
      const poller = useTaskPolling(refresh, () => true)
      restart = poller.start
      onMounted(poller.start)
      return () => null
    } }))
    restart()
    expect(refresh).toHaveBeenCalledTimes(1)
    finish()
    await vi.advanceTimersByTimeAsync(2000)
    expect(refresh.mock.calls.length).toBeGreaterThan(1)
    wrapper.unmount()
  })

  it('refreshes idle or filtered views at the configured idle interval', async () => {
    vi.useFakeTimers()
    const refresh = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(defineComponent({ setup() {
      const poller = useTaskPolling(refresh, () => false, 2000, 10000)
      onMounted(poller.start)
      return () => null
    } }))
    await vi.advanceTimersByTimeAsync(10000)
    expect(refresh).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it('refreshes immediately and continues every two seconds while processing', async () => {
    vi.useFakeTimers()
    const refresh = vi.fn().mockResolvedValue(undefined)
    const wrapper = mountPoller(refresh, () => true)
    await vi.runAllTicks()

    expect(refresh).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2000)
    expect(refresh).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(4000)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('stops when there are no processing tasks', async () => {
    vi.useFakeTimers()
    const refresh = vi.fn().mockResolvedValue(undefined)
    mountPoller(refresh, () => false)
    await vi.runAllTicks()
    await vi.advanceTimersByTimeAsync(6000)

    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('never overlaps refresh promises', async () => {
    vi.useFakeTimers()
    let finish!: () => void
    const refresh = vi.fn(
      () => new Promise<void>((resolve) => (finish = resolve)),
    )
    mountPoller(refresh, () => true)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(refresh).toHaveBeenCalledTimes(1)

    finish()
    await vi.runAllTicks()
    await vi.advanceTimersByTimeAsync(1999)
    expect(refresh).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(refresh).toHaveBeenCalledTimes(2)
  })
})

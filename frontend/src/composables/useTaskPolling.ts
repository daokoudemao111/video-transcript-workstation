import { onUnmounted } from 'vue'

export function useTaskPolling(
  refresh: () => Promise<void>,
  hasProcessingTasks: () => boolean,
  intervalMs = 2000,
  idleIntervalMs = 0,
): { start: (immediate?: boolean) => void; stop: () => void } {
  let timer: ReturnType<typeof setTimeout> | null = null
  let generation = 0
  let running = false
  let enabled = false

  function stop() {
    generation += 1
    enabled = false
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  async function tick(activeGeneration: number) {
    if (running || !enabled) return
    running = true
    let failed = false
    try {
      await refresh()
    } catch {
      failed = true
    } finally {
      running = false
    }
    if (!enabled) return
    const delay = activeGeneration !== generation ? 0
      : failed || hasProcessingTasks() ? intervalMs : idleIntervalMs
    if (delay === 0 && activeGeneration === generation) return
    const nextGeneration = generation
    timer = setTimeout(() => tick(nextGeneration), delay)
  }

  function start(immediate = true) {
    stop()
    enabled = true
    const activeGeneration = generation
    if (running) return
    if (immediate) void tick(activeGeneration)
    else timer = setTimeout(() => tick(activeGeneration), intervalMs)
  }

  onUnmounted(stop)
  return { start, stop }
}

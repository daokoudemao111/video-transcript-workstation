import { onUnmounted } from 'vue'

export function useTaskPolling(
  refresh: () => Promise<void>,
  hasProcessingTasks: () => boolean,
  intervalMs = 2000,
): { start: () => void; stop: () => void } {
  let timer: ReturnType<typeof setTimeout> | null = null
  let generation = 0
  let running = false

  function stop() {
    generation += 1
    running = false
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  async function tick(activeGeneration: number) {
    if (running) return
    running = true
    try {
      await refresh()
    } finally {
      running = false
    }
    if (activeGeneration !== generation || !hasProcessingTasks()) return
    timer = setTimeout(() => tick(activeGeneration), intervalMs)
  }

  function start() {
    stop()
    const activeGeneration = generation
    void tick(activeGeneration)
  }

  onUnmounted(stop)
  return { start, stop }
}

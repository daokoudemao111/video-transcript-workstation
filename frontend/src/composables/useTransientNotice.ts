import { onUnmounted, ref } from 'vue'

export function useTransientNotice(durationMs = 10_000) {
  const message = ref('')
  let timer: ReturnType<typeof setTimeout> | null = null

  const clear = () => {
    if (timer !== null) clearTimeout(timer)
    timer = null
    message.value = ''
  }
  const show = (value: string) => {
    if (timer !== null) clearTimeout(timer)
    message.value = value
    timer = value ? setTimeout(clear, durationMs) : null
  }
  onUnmounted(() => {
    if (timer !== null) clearTimeout(timer)
    timer = null
  })
  return { message, show, clear }
}

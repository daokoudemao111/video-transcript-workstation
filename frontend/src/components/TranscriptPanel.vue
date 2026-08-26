<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TimelineSegment, TranscriptDetail } from '../api'

type Tab = 'asr' | 'optimized'

const props = withDefaults(defineProps<{
  detail: TranscriptDetail | null
  loading?: boolean
  error?: string
  generating?: boolean
}>(), { loading: false, error: '', generating: false })

const emit = defineEmits<{ generate: [] }>()
const activeTab = ref<Tab>('asr')
const copyStatus = ref('')

watch(() => props.detail?.task_id, () => { activeTab.value = 'asr' }, { immediate: true })
watch(activeTab, () => { copyStatus.value = '' })

const currentCopyText = computed(() => {
  if (!props.detail) return ''
  if (activeTab.value === 'optimized') return props.detail.optimized.article ?? ''
  return props.detail.asr.text ?? props.detail.asr.segments.map((item) => item.text).join('\n')
})
const timestampsUnavailable = computed(() => {
  const parameters = props.detail?.model_info?.parameters
  return Boolean(parameters && typeof parameters === 'object' &&
    (parameters as Record<string, unknown>).timestamps_available === false)
})

function formatTime(milliseconds: number) {
  const totalSeconds = Math.max(0, Math.floor(milliseconds / 1000))
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  const base = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
  return hours ? `${String(hours).padStart(2, '0')}:${base}` : base
}

function confidenceLabel(segment: TimelineSegment) {
  return segment.confidence === null ? '' : `${Math.round(segment.confidence * 100)}%`
}

function requestGeneration() {
  if (props.detail?.optimized.available && !window.confirm('已有优化结果，确定重新生成并覆盖吗？')) return
  emit('generate')
}

async function copyCurrentText() {
  if (!currentCopyText.value) {
    copyStatus.value = '当前稿件没有可复制内容'
    return
  }
  try {
    await navigator.clipboard.writeText(currentCopyText.value)
    copyStatus.value = '已复制'
  } catch {
    copyStatus.value = '复制失败，请检查剪贴板权限'
  }
}
</script>

<template>
  <section class="transcript-panel" aria-label="文字稿">
    <p v-if="loading" class="transcript-state">正在读取文字稿</p>
    <p v-else-if="error && !detail" class="notice-error" role="alert">{{ error }}</p>
    <template v-else-if="detail">
      <div class="transcript-tabs" role="tablist" aria-label="文字内容类型">
        <button data-testid="tab-asr" type="button" :class="{ active: activeTab === 'asr' }" @click="activeTab = 'asr'">ASR 结果</button>
        <button data-testid="tab-optimized" type="button" :class="{ active: activeTab === 'optimized' }" @click="activeTab = 'optimized'">优化稿</button>
      </div>
      <div class="copy-toolbar">
        <button class="button button-compact" data-testid="copy-current" type="button" @click="copyCurrentText">复制当前稿件</button>
        <span data-testid="copy-status" aria-live="polite">{{ copyStatus }}</span>
      </div>

      <div v-if="activeTab === 'optimized'" class="optimized-workspace">
        <p v-if="error" class="notice-error" role="alert">{{ error }}</p>
        <div class="transcript-toolbar">
          <button class="button button-primary button-compact" data-testid="generate-optimized" type="button" :disabled="generating || !detail.asr.available" @click="requestGeneration">
            {{ generating ? 'AI 生成中…' : detail.optimized.available ? '重新生成' : 'AI 生成' }}
          </button>
          <span>长视频可能会调用在线 API 多次。</span>
        </div>
        <p v-if="!detail.optimized.available" class="transcript-state">尚未生成优化稿</p>
        <template v-else>
          <section data-testid="optimization-summary"><h3>内容总结</h3><p>{{ detail.optimized.summary || '暂无总结' }}</p></section>
          <section data-testid="optimization-chapters"><h3>章节</h3>
            <article v-for="chapter in detail.optimized.chapters" :key="`${chapter.start_ms}-${chapter.end_ms}`" class="timeline-row">
              <div class="timeline-time">{{ formatTime(chapter.start_ms) }}</div>
              <div><strong>{{ chapter.title }}</strong><p>{{ chapter.description }}</p></div>
            </article>
            <p v-if="detail.optimized.chapters.length === 0">暂无章节</p>
          </section>
          <section data-testid="optimization-article"><h3>整理正文</h3><p class="plain-transcript">{{ detail.optimized.article }}</p></section>
        </template>
      </div>
      <div v-else-if="!detail.asr.available" class="transcript-state">{{ detail.asr.empty_message }}</div>
      <div v-else class="timeline-list">
        <p v-if="timestampsUnavailable" class="notice-warning" data-testid="timestamps-warning">本次识别未返回时间戳，字幕类功能受限</p>
        <article v-for="(segment, index) in detail.asr.segments" :key="`${segment.start_ms}-${index}`" class="timeline-row">
          <div class="timeline-time"><span>{{ formatTime(segment.start_ms) }}</span><span v-if="confidenceLabel(segment)" class="confidence">{{ confidenceLabel(segment) }}</span></div>
          <p>{{ segment.text }}</p>
        </article>
        <p v-if="detail.asr.segments.length === 0" class="plain-transcript">{{ detail.asr.text }}</p>
      </div>
    </template>
  </section>
</template>

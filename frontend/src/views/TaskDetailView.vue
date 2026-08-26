<script setup lang="ts">
import TranscriptPanel from '../components/TranscriptPanel.vue'
import type { TaskItem, TranscriptDetail } from '../api'

defineProps<{
  task: TaskItem | null
  detail: TranscriptDetail | null
  loading: boolean
  error: string
  generating: boolean
}>()

const emit = defineEmits<{
  back: []
  generate: []
}>()

const statusLabels = {
  waiting: '等待中',
  processing: '处理中',
  paused: '已暂停',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const stageLabels: Record<string, string> = {
  download: '下载媒体',
  extract_audio: '提取音频',
  subtitles: '读取平台字幕',
  asr: '识别完整音频',
  merge: '融合字幕与识别结果',
  optimize: '整理文字稿',
  export: '生成导出文件',
}

function progressPercent(task: TaskItem) {
  return Math.max(0, Math.min(100, Math.round(task.progress * 100)))
}

function stageLabel(stage: string | null) {
  if (!stage) return '尚未开始'
  return stageLabels[stage] || stage
}
</script>

<template>
  <div class="task-detail-page" data-testid="task-detail-page">
    <header class="detail-page-header">
      <button
        class="detail-back-button"
        data-testid="detail-back"
        type="button"
        aria-label="返回任务列表"
        @click="emit('back')"
      >
        <span aria-hidden="true">←</span>
        <span>返回任务列表</span>
      </button>
      <div class="brand detail-page-brand">
        <span class="brand-mark">稿</span>
        <span>视频文字稿</span>
      </div>
    </header>

    <main class="detail-page-main">
      <section v-if="task" class="detail-page-summary">
        <div class="detail-heading">
          <div>
            <p class="detail-platform">
              {{ task.platform === 'bilibili' ? 'B站' : '抖音' }}
            </p>
            <h1>{{ task.title }}</h1>
            <p>{{ task.author || '未知作者' }}</p>
          </div>
          <span class="status-badge" :class="`status-${task.status}`">
            {{ statusLabels[task.status] }}
          </span>
        </div>

        <dl class="detail-facts detail-page-facts">
          <div>
            <dt>视频编号</dt>
            <dd>{{ task.video_id }}</dd>
          </div>
          <div>
            <dt>当前步骤</dt>
            <dd>{{ stageLabel(task.current_stage) }}</dd>
          </div>
          <div>
            <dt>处理进度</dt>
            <dd>{{ progressPercent(task) }}%</dd>
          </div>
          <div>
            <dt>重试次数</dt>
            <dd>{{ task.retry_count }}</dd>
          </div>
        </dl>
      </section>
      <section v-else-if="detail" class="detail-page-summary">
        <div class="detail-heading">
          <div>
            <p class="detail-platform">视频文字稿</p>
            <h1>{{ detail.video_id }}</h1>
          </div>
        </div>
      </section>

      <section class="detail-page-transcript">
        <TranscriptPanel
          :detail="detail"
          :loading="loading"
          :error="error"
          :generating="generating"
          @generate="emit('generate')"
        />
      </section>
    </main>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { desktopBridge, type DesktopAsrInput, type DesktopEngineInput, type DesktopSetupInput } from '../desktop'

const emit = defineEmits<{ complete: [] }>()
const dataRoot = ref('')
const saving = ref(false)
const error = ref('')
const asrProvider = ref<'openai_compatible' | 'volcengine'>('volcengine')
const api = reactive({
  asr: { baseUrl: '', model: '', apiKey: '' },
  llm: { baseUrl: '', model: '', apiKey: '' },
})
const volcengine = reactive({ appId: '', accessToken: '' })
const allowAudioUpload = ref(false)
const testingAsr = ref(false)
const testText = ref('')
const testError = ref('')
const connectionConfirmation = '测试连接会上传内置短音频，并产生一次很小的语音识别调用，是否继续？'

async function chooseRoot() {
  const selected = await desktopBridge()?.chooseDataRoot()
  if (selected) dataRoot.value = selected
}

function asrEngine(): DesktopAsrInput {
  if (asrProvider.value === 'volcengine') {
    return {
      mode: 'api',
      provider: 'volcengine',
      appId: volcengine.appId,
      accessToken: volcengine.accessToken,
      resourceId: 'volc.seedasr.auc',
      allowUpload: allowAudioUpload.value,
    }
  }
  return { mode: 'api', ...api.asr, allowUpload: allowAudioUpload.value }
}

function llmEngine(): DesktopEngineInput {
  return { mode: 'api', ...api.llm }
}

function safeMessage(caught: unknown, accessToken: string): string {
  const message = caught instanceof Error ? caught.message : '测试连接失败'
  const sanitized = accessToken ? message.split(accessToken).join('<redacted>') : message
  return sanitized.replace(/\baccess\s*token\b|\btoken\b/gi, '<redacted>')
}

async function testVolcengine() {
  if (!window.confirm(connectionConfirmation)) return
  testingAsr.value = true
  testText.value = ''
  testError.value = ''
  try {
    const bridge = desktopBridge()
    if (!bridge) throw new Error('桌面连接不可用')
    const result = await bridge.testAsrConnection({
      provider: 'volcengine',
      appId: volcengine.appId,
      accessToken: volcengine.accessToken,
      resourceId: 'volc.seedasr.auc',
      confirmCharge: true,
    })
    testText.value = result.text
  } catch (caught) {
    testError.value = safeMessage(caught, volcengine.accessToken)
  } finally {
    testingAsr.value = false
  }
}

async function submit() {
  error.value = ''
  if (!dataRoot.value) {
    error.value = '请先选择数据保存位置'
    return
  }
  const input: DesktopSetupInput = {
    dataRoot: dataRoot.value,
    asr: asrEngine(),
    llm: llmEngine(),
  }
  saving.value = true
  try {
    await desktopBridge()?.saveSetup(input)
    emit('complete')
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '保存设置失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <main class="setup-screen">
    <form class="setup-card" @submit.prevent="submit">
      <div class="brand setup-brand"><span class="brand-mark">稿</span><span>视频文字稿</span></div>
      <p class="setup-kicker">首次启动设置</p>
      <h1>选择数据位置和运行方式</h1>
      <p class="setup-copy">视频、模型、数据库和浏览器组件将保存到你选择的磁盘。</p>

      <section class="setup-section">
        <h2>1. 大文件保存位置</h2>
        <div class="setup-path-row">
          <span>{{ dataRoot || '尚未选择' }}</span>
          <button class="button" data-testid="choose-data-root" type="button" @click="chooseRoot">选择文件夹</button>
        </div>
      </section>

      <section class="setup-section">
        <h2>2. 语音识别</h2>
        <label class="field-label">服务商
          <select v-model="asrProvider" data-testid="asr-provider">
            <option value="openai_compatible">在线 API</option>
            <option value="volcengine">火山引擎语音识别</option>
          </select>
        </label>
        <div v-if="asrProvider === 'openai_compatible'" class="setup-api-fields">
          <input v-model="api.asr.baseUrl" data-testid="asr-base-url" placeholder="Base URL" />
          <input v-model="api.asr.model" data-testid="asr-model" placeholder="模型名称" />
          <input v-model="api.asr.apiKey" data-testid="asr-key" type="password" placeholder="API Key" />
          <label class="setup-consent"><input v-model="allowAudioUpload" data-testid="asr-upload-consent" type="checkbox" /> 我确认使用在线 ASR 时，完整音频会上传到上述服务器</label>
        </div>
        <div v-else-if="asrProvider === 'volcengine'" class="setup-api-fields">
          <input v-model="volcengine.appId" data-testid="volcengine-app-id" placeholder="火山引擎 APP ID" />
          <input v-model="volcengine.accessToken" data-testid="volcengine-access-token" type="password" placeholder="Access Token" />
          <p class="provider-resource">资源 ID：volc.seedasr.auc</p>
          <label class="setup-consent"><input v-model="allowAudioUpload" data-testid="asr-upload-consent" type="checkbox" /> 我确认使用火山引擎时，完整音频会上传到火山引擎</label>
          <button class="button" data-testid="test-volcengine" type="button" :disabled="testingAsr" @click="testVolcengine">{{ testingAsr ? '正在测试…' : '测试连接' }}</button>
          <p v-if="testText" class="notice-success">{{ testText }}</p>
          <p v-if="testError" class="notice-error">{{ testError }}</p>
        </div>
      </section>

      <section class="setup-section">
        <h2>3. 文稿优化</h2>
        <p>文稿优化使用在线 API，文字可能会发送到你配置的服务商。</p>
        <div class="setup-api-fields">
          <input v-model="api.llm.baseUrl" placeholder="Base URL" />
          <input v-model="api.llm.model" placeholder="模型名称" />
          <input v-model="api.llm.apiKey" type="password" placeholder="API Key" />
        </div>
      </section>

      <p v-if="error" class="notice-error">{{ error }}</p>
      <button class="button button-primary setup-submit" type="submit" :disabled="saving">
        {{ saving ? '正在保存…' : '保存并进入软件' }}
      </button>
    </form>
  </main>
</template>

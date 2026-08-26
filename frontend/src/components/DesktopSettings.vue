<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { desktopBridge, type DesktopAsrInput, type DesktopEngineInput } from '../desktop'

const dataRoot = ref('')
const loading = ref(true)
const saving = ref(false)
const saved = ref(false)
const error = ref('')
const asrProvider = ref<'openai_compatible' | 'volcengine'>('volcengine')
const api = reactive({
  asr: { baseUrl: '', model: '', apiKey: '', hasKey: false },
  llm: { baseUrl: '', model: '', apiKey: '', hasKey: false },
})
const volcengine = reactive({ appId: '', accessToken: '', hasKey: false })
const allowAudioUpload = ref(false)
const testingAsr = ref(false)
const testText = ref('')
const testError = ref('')
const testingLlm = ref(false)
const llmTestText = ref('')
const llmTestError = ref('')
const connectionConfirmation = '测试连接会上传内置短音频，并产生一次很小的语音识别调用，是否继续？'

onMounted(async () => {
  try {
    const config = await desktopBridge()?.getDesktopConfig?.()
    if (!config) return
    dataRoot.value = config.dataRoot || ''
    if (config.llm.mode === 'api') {
      api.llm.baseUrl = config.llm.baseUrl
      api.llm.model = config.llm.model
      api.llm.hasKey = config.llm.hasKey
    }
    if (config.asr.mode === 'api' && config.asr.provider === 'volcengine') {
      asrProvider.value = 'volcengine'
      volcengine.appId = config.asr.appId
      volcengine.hasKey = config.asr.hasKey
      allowAudioUpload.value = config.asr.allowUpload
    } else if (config.asr.mode === 'api') {
      asrProvider.value = 'openai_compatible'
      api.asr.baseUrl = config.asr.baseUrl
      api.asr.model = config.asr.model
      api.asr.hasKey = config.asr.hasKey
      allowAudioUpload.value = config.asr.allowUpload === true
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '读取设置失败'
  } finally {
    loading.value = false
  }
})

function asrChoice(): DesktopAsrInput {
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
  return {
    mode: 'api',
    baseUrl: api.asr.baseUrl,
    model: api.asr.model,
    apiKey: api.asr.apiKey,
    allowUpload: allowAudioUpload.value,
  }
}

function llmChoice(): DesktopEngineInput {
  return { mode: 'api', baseUrl: api.llm.baseUrl, model: api.llm.model, apiKey: api.llm.apiKey }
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

async function testLlm() {
  testingLlm.value = true
  llmTestText.value = ''
  llmTestError.value = ''
  try {
    const bridge = desktopBridge()
    if (!bridge) throw new Error('桌面连接不可用')
    const result = await bridge.testLlmConnection({
      baseUrl: api.llm.baseUrl,
      model: api.llm.model,
      apiKey: api.llm.apiKey,
    })
    llmTestText.value = result.text
  } catch (caught) {
    llmTestError.value = safeMessage(caught, api.llm.apiKey)
  } finally {
    testingLlm.value = false
  }
}

async function save() {
  saving.value = true
  saved.value = false
  error.value = ''
  try {
    await desktopBridge()?.saveEngineSettings?.({ asr: asrChoice(), llm: llmChoice() })
    saved.value = true
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '保存设置失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="desktop-settings">
    <p v-if="loading">正在读取设置…</p>
    <template v-else>
      <div class="settings-block">
        <h3>数据保存位置</h3>
        <p class="settings-path">{{ dataRoot }}</p>
      </div>
      <div class="settings-block">
        <h3>语音识别</h3>
        <label class="field-label">服务商
          <select v-model="asrProvider" data-testid="asr-provider">
            <option value="openai_compatible">在线 API</option>
            <option value="volcengine">火山引擎语音识别</option>
          </select>
        </label>
        <div v-if="asrProvider === 'openai_compatible'" class="settings-fields">
          <input v-model="api.asr.baseUrl" placeholder="Base URL" />
          <input v-model="api.asr.model" placeholder="模型名称" />
          <input v-model="api.asr.apiKey" type="password" :placeholder="api.asr.hasKey ? '已安全保存，留空则不修改' : 'API Key'" />
          <small v-if="api.asr.hasKey">API Key 已安全保存</small>
          <label><input v-model="allowAudioUpload" type="checkbox" /> 我确认完整音频会上传到该服务器</label>
        </div>
        <div v-else-if="asrProvider === 'volcengine'" class="settings-fields">
          <input v-model="volcengine.appId" data-testid="volcengine-app-id" placeholder="火山引擎 APP ID" />
          <input v-model="volcengine.accessToken" data-testid="volcengine-access-token" type="password" :placeholder="volcengine.hasKey ? '已安全保存，留空则不修改' : 'Access Token'" />
          <small v-if="volcengine.hasKey">Access Token 已安全保存</small>
          <p class="provider-resource">资源 ID：volc.seedasr.auc</p>
          <label><input v-model="allowAudioUpload" type="checkbox" /> 我确认完整音频会上传到火山引擎</label>
          <button class="button" data-testid="test-volcengine" type="button" :disabled="testingAsr" @click="testVolcengine">{{ testingAsr ? '正在测试…' : '测试连接' }}</button>
          <p v-if="testText" class="notice-success">{{ testText }}</p>
          <p v-if="testError" class="notice-error">{{ testError }}</p>
        </div>
      </div>
      <div class="settings-block">
        <h3>文稿优化</h3>
        <p>文稿优化使用在线 API，文字可能会发送到你配置的服务商。</p>
        <div class="settings-fields">
          <input v-model="api.llm.baseUrl" placeholder="Base URL" />
          <input v-model="api.llm.model" placeholder="模型名称" />
          <input v-model="api.llm.apiKey" type="password" :placeholder="api.llm.hasKey ? '已安全保存，留空则不修改' : 'API Key'" />
          <small v-if="api.llm.hasKey">API Key 已安全保存</small>
          <button class="button" data-testid="test-llm" type="button" :disabled="testingLlm" @click="testLlm">{{ testingLlm ? '正在测试…' : '测试连接' }}</button>
          <p v-if="llmTestText" class="notice-success">{{ llmTestText }}</p>
          <p v-if="llmTestError" class="notice-error">{{ llmTestError }}</p>
        </div>
      </div>
      <p v-if="error" class="notice-error">{{ error }}</p>
      <p v-if="saved" class="notice-success">设置已保存，重启软件后生效</p>
      <button class="button button-primary" data-testid="save-engine-settings" type="button" :disabled="saving" @click="save">
        {{ saving ? '保存中…' : '保存引擎设置' }}
      </button>
    </template>
  </section>
</template>

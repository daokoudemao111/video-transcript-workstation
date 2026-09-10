<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  cancelPlatformQRLogin,
  checkPlatformSession,
  listCollectionVideos,
  listCollections,
  listPlatformSessions,
  logoutPlatformSession,
  pollPlatformQRLogin,
  startPlatformQRLogin,
  type CollectionSummary,
  type CollectionVideo,
  type Platform,
  type PlatformSessionItem,
} from '../api'

const props = defineProps<{ importedVideoKeys: Set<string>; importingVideoKey: string | null }>()
const emit = defineEmits<{ 'import-video': [video: CollectionVideo] }>()
const sessions = ref<PlatformSessionItem[]>([])
const activePlatform = ref<Platform>('bilibili')
const collections = ref<CollectionSummary[]>([])
const videos = ref<CollectionVideo[]>([])
const activeCollection = ref<CollectionSummary | null>(null)
const collectionPage = ref(1)
const collectionHasNext = ref(false)
const collectionPageSize = 10
const sessionBusy = ref(false)
const sessionAction = ref<string | null>(null)
const collectionBusy = ref(false)
const error = ref('')
const qrOpen = ref(false)
const qrPlatform = ref<Platform | null>(null)
const qrImage = ref<string | null>(null)
const qrMessage = ref('')
let qrPollTimer: ReturnType<typeof setTimeout> | null = null

const platformLabels: Record<Platform, string> = { bilibili: 'B站', douyin: '抖音' }
const collectionTotalPages = computed(() => {
  const count = activeCollection.value?.count
  return count == null ? null : Math.max(1, Math.ceil(count / collectionPageSize))
})

function videoKey(video: CollectionVideo) {
  return `${video.platform}:${video.video_id}`
}


function sessionFor(platform: Platform) {
  return sessions.value.find((item) => item.platform === platform)
}

const statusLabels: Record<PlatformSessionItem['status'], string> = {
  cached: '已保存登录信息，待在线确认',
  logged_out: '未登录',
  logging_in: '等待扫码',
  logged_in: '已登录',
  expired: '登录已失效',
  verification_required: '需要验证',
}

async function loadSessions() {
  try {
    sessions.value = await listPlatformSessions()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '读取登录状态失败'
  }
}

async function login(platform: Platform) {
  sessionBusy.value = true
  sessionAction.value = `login:${platform}`
  error.value = ''
  try {
    if (qrOpen.value && qrPlatform.value) await closeQRLogin()
    const result = await startPlatformQRLogin(platform)
    sessions.value = sessions.value.map((item) => item.platform === platform ? result : item)
    qrPlatform.value = platform
    qrImage.value = result.qr_image
    qrMessage.value = result.message
    qrOpen.value = result.status !== 'logged_in'
    if (qrOpen.value) scheduleQRCheck()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法生成登录二维码'
  } finally {
    sessionBusy.value = false
    sessionAction.value = null
  }
}

function stopQRCheck() {
  if (qrPollTimer !== null) clearTimeout(qrPollTimer)
  qrPollTimer = null
}

function scheduleQRCheck() {
  stopQRCheck()
  qrPollTimer = setTimeout(checkQRLogin, 1000)
}

async function checkQRLogin() {
  const platform = qrPlatform.value
  if (!qrOpen.value || !platform) return
  try {
    const result = await pollPlatformQRLogin(platform)
    sessions.value = sessions.value.map((item) => item.platform === platform ? result : item)
    qrMessage.value = result.message
    if (result.status === 'logged_in') {
      stopQRCheck()
      qrOpen.value = false
      qrImage.value = null
      error.value = ''
      return
    }
    if (result.status === 'expired' || result.status === 'verification_required') {
      stopQRCheck()
      return
    }
    scheduleQRCheck()
  } catch (cause) {
    qrMessage.value = cause instanceof Error ? cause.message : '检查扫码状态失败，正在重试'
    scheduleQRCheck()
  }
}

async function closeQRLogin() {
  const platform = qrPlatform.value
  stopQRCheck()
  qrOpen.value = false
  qrImage.value = null
  qrPlatform.value = null
  if (!platform) return
  try {
    await cancelPlatformQRLogin(platform)
    sessions.value = sessions.value.map((item) =>
      item.platform === platform && item.status === 'logging_in'
        ? { ...item, status: 'logged_out' }
        : item,
    )
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '关闭扫码登录失败'
  }
}

async function check(platform: Platform) {
  sessionBusy.value = true
  sessionAction.value = `check:${platform}`
  error.value = ''
  try {
    const result = await checkPlatformSession(platform)
    sessions.value = sessions.value.map((item) => item.platform === platform ? result : item)
    error.value = result.status === 'logged_in'
      ? ''
      : result.message || (result.status === 'cached'
        ? '暂时无法在线确认登录，已保留登录信息；请稍后检查或在平台页面确认。'
        : '')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '检查登录状态失败'
  } finally {
    sessionBusy.value = false
    sessionAction.value = null
  }
}

async function logout(platform: Platform) {
  if (!window.confirm(`确定退出${platformLabels[platform]}登录吗？下次使用需要重新扫码。`)) {
    return
  }
  sessionBusy.value = true
  sessionAction.value = `logout:${platform}`
  error.value = ''
  try {
    await logoutPlatformSession(platform)
    sessions.value = sessions.value.map((item) =>
      item.platform === platform ? { ...item, status: 'logged_out' } : item,
    )
    if (qrPlatform.value === platform) {
      stopQRCheck()
      qrOpen.value = false
      qrImage.value = null
      qrPlatform.value = null
    }
    if (activePlatform.value === platform) {
      switchCollectionPlatform()
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '退出登录失败'
  } finally {
    sessionBusy.value = false
    sessionAction.value = null
  }
}

function resetCollectionBrowser() {
  collections.value = []
  videos.value = []
  activeCollection.value = null
  collectionPage.value = 1
  collectionHasNext.value = false
}

function switchCollectionPlatform() {
  resetCollectionBrowser()
  error.value = ''
}

async function loadCollections() {
  const requestedPlatform = activePlatform.value
  collectionBusy.value = true
  error.value = ''
  resetCollectionBrowser()
  if (!['logged_in', 'cached'].includes(sessionFor(requestedPlatform)?.status || '')) {
    error.value = `请先完成${platformLabels[requestedPlatform]}登录，再读取收藏夹`
    collectionBusy.value = false
    return
  }
  try {
    const loadedCollections = await listCollections(requestedPlatform)
    if (activePlatform.value !== requestedPlatform) return
    collections.value = loadedCollections
    if (loadedCollections.length) {
      await openCollection(loadedCollections[0], requestedPlatform)
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '读取收藏夹失败'
  } finally {
    collectionBusy.value = false
  }
}

async function openCollection(
  collection: CollectionSummary,
  platform: Platform = activePlatform.value,
) {
  activeCollection.value = collection
  await loadCollectionPage(collection, 1, platform)
}

async function loadCollectionPage(
  collection: CollectionSummary,
  page: number,
  platform: Platform = activePlatform.value,
) {
  collectionBusy.value = true
  error.value = ''
  try {
    const loaded = await listCollectionVideos(
      platform,
      collection.collection_id,
      page,
      collectionPageSize,
    )
    if (
      activePlatform.value !== platform ||
      activeCollection.value?.collection_id !== collection.collection_id
    ) {
      return
    }
    if (collection.count == null && page > 1 && loaded.items.length === 0) {
      collectionHasNext.value = false
      error.value = '没有更多收藏视频'
      return
    }
    videos.value = loaded.items
    collectionPage.value = loaded.page
    collectionHasNext.value = loaded.items.length === collectionPageSize
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '读取收藏视频失败'
  } finally {
    collectionBusy.value = false
  }
}

async function changeCollectionPage(page: number) {
  const collection = activeCollection.value
  if (
    !collection ||
    page < 1 ||
    page === collectionPage.value ||
    (collectionTotalPages.value !== null && page > collectionTotalPages.value)
  ) {
    return
  }
  await loadCollectionPage(collection, page)
}

function coverSource(url: string | null) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    if (parsed.protocol === 'http:') parsed.protocol = 'https:'
    return parsed.toString()
  } catch { return url }
}

onMounted(loadSessions)
onUnmounted(() => {
  stopQRCheck()
  if (qrOpen.value && qrPlatform.value) void cancelPlatformQRLogin(qrPlatform.value)
})
</script>

<template>
  <section class="session-section" data-testid="platform-sessions">
    <div class="section-title">平台账号</div>
    <div v-for="platform in (['bilibili', 'douyin'] as Platform[])" :key="platform" class="session-row">
      <div>
        <strong>{{ platformLabels[platform] }}</strong>
        <span class="session-status">{{ statusLabels[sessionFor(platform)?.status || 'logged_out'] }}</span>
      </div>
      <div class="session-actions">
        <button class="button button-compact" type="button" :disabled="sessionBusy" @click="login(platform)"><span v-if="sessionAction === `login:${platform}`" class="loading-spinner" aria-hidden="true"></span>{{ sessionAction === `login:${platform}` ? '正在生成二维码…' : '扫码登录' }}</button>
        <button class="button button-compact" type="button" :disabled="sessionBusy" @click="check(platform)"><span v-if="sessionAction === `check:${platform}`" class="loading-spinner" aria-hidden="true"></span>{{ sessionAction === `check:${platform}` ? '检查中…' : '检查' }}</button>
        <button class="button button-compact button-danger" type="button" :disabled="sessionBusy || !['logged_in', 'cached', 'verification_required'].includes(sessionFor(platform)?.status || '')" @click="logout(platform)"><span v-if="sessionAction === `logout:${platform}`" class="loading-spinner" aria-hidden="true"></span>{{ sessionAction === `logout:${platform}` ? '退出中…' : '退出登录' }}</button>
      </div>
    </div>
    <div class="collection-toolbar">
      <select v-model="activePlatform" aria-label="收藏夹平台" @change="switchCollectionPlatform">
        <option value="bilibili">B站收藏夹</option>
        <option value="douyin">抖音收藏夹</option>
      </select>
      <button class="button button-compact" type="button" :disabled="collectionBusy" @click="loadCollections"><span v-if="collectionBusy" class="loading-spinner" aria-hidden="true"></span>{{ collectionBusy ? '正在读取收藏夹…' : '读取收藏夹' }}</button>
    </div>
    <div v-if="collections.length" class="collection-list">
      <button
        v-for="collection in collections"
        :key="collection.collection_id"
        class="collection-button"
        :class="{ active: activeCollection?.collection_id === collection.collection_id }"
        type="button"
        @click="openCollection(collection)"
      >
        {{ collection.name }}<span>{{ collection.count ?? '' }}</span>
      </button>
    </div>
    <div v-if="activeCollection" class="collection-videos">
      <article v-for="video in videos" :key="video.video_id" class="collection-video" :data-testid="`collection-video-${video.video_id}`">
        <img v-if="coverSource(video.cover_url)" :src="coverSource(video.cover_url)!" alt="" referrerpolicy="no-referrer" />
        <div><strong>{{ video.title }}</strong><span>{{ video.author || '未知作者' }}</span></div>
        <button class="button button-compact" :data-testid="`import-collection-${video.video_id}`" type="button" :disabled="props.importedVideoKeys.has(videoKey(video)) || props.importingVideoKey === videoKey(video)" @click="emit('import-video', video)">
          {{ props.importedVideoKeys.has(videoKey(video)) ? '已导入' : props.importingVideoKey === videoKey(video) ? '导入中…' : '导入' }}
        </button>
      </article>
    </div>
    <nav v-if="activeCollection" class="collection-pagination" aria-label="收藏夹分页">
      <button
        class="button button-compact"
        data-testid="collection-page-previous"
        type="button"
        :disabled="collectionBusy || collectionPage <= 1"
        @click="changeCollectionPage(collectionPage - 1)"
      >
        上一页
      </button>
      <span>第 {{ collectionPage }}<template v-if="collectionTotalPages"> / {{ collectionTotalPages }}</template> 页</span>
      <button
        class="button button-compact"
        data-testid="collection-page-next"
        type="button"
        :disabled="collectionBusy || (collectionTotalPages !== null ? collectionPage >= collectionTotalPages : !collectionHasNext)"
        @click="changeCollectionPage(collectionPage + 1)"
      >
        下一页
      </button>
    </nav>
    <p v-if="error" class="notice-error" role="alert">{{ error }}</p>
    <div v-if="qrOpen && qrPlatform" class="qr-login-overlay" data-testid="qr-login-dialog" role="dialog" aria-modal="true" :aria-label="`${platformLabels[qrPlatform]}扫码登录`">
      <div class="qr-login-dialog">
        <button class="qr-login-close" type="button" aria-label="关闭扫码登录" @click="closeQRLogin">×</button>
        <h2>{{ platformLabels[qrPlatform] }}扫码登录</h2>
        <p>请使用手机上的{{ platformLabels[qrPlatform] }}应用扫码</p>
        <div class="qr-image-frame">
          <img v-if="qrImage" :src="qrImage" alt="登录二维码" data-testid="qr-login-image" />
          <span v-else><span class="loading-spinner" aria-hidden="true"></span>{{ sessionBusy ? '正在生成二维码…' : '正在等待平台确认…' }}</span>
        </div>
        <p class="qr-login-status">{{ qrMessage }}</p>
        <button class="button" type="button" @click="closeQRLogin">取消</button>
      </div>
    </div>
  </section>
</template>

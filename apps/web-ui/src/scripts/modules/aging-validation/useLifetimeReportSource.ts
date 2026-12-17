import { workspaceApi } from '@/scripts/api/agingWorkspace'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAppLocale } from '@/i18n'
import { lifetimeDashboardZh, lifetimeDashboardEn } from '@/i18n/locales/lifetimeDashboard'
import { loadLifetimeDashboard, type LifetimeDashboardData } from '@/scripts/api/lifetimeDashboard'
import { useAuthStore } from '@/scripts/stores/auth'
import { readSnapshot, saveSnapshot, spreadsheetId } from './dashboardSnapshot'

const defaultSource = 'https://docs.google.com/spreadsheets/d/1WML9W5WcihYv90N-KRRf9SQijPHiHSVR6vAoe2qlqLU/edit?gid=1142096683'

export function useLifetimeReportSource() {
  const { locale } = useAppLocale()
  const c = computed(() => locale.value === 'zh-CN' ? lifetimeDashboardZh : lifetimeDashboardEn)
  const route = useRoute()
  const auth = useAuthStore()
  const account = computed(() => auth.user?.id || '')
  const sourceKey = computed(() => `lifetime-dashboard-source:${account.value}`)
  const autoKey = computed(() => `lifetime-dashboard-auto-refresh:${account.value}`)
  const source = ref(defaultSource)
  const data = ref<LifetimeDashboardData | null>(null)
  const loading = ref(false)
  const error = ref('')
  const stale = ref(false)
  const browserSnapshot = ref(false)
  const autoRefresh = ref(false)
  const now = ref(Date.now())
  const cacheAge = computed(() => {
    const minutes = data.value ? Math.max(0, Math.floor((now.value - Date.parse(data.value.fetched_at)) / 60000)) : 0
    return minutes ? `${minutes} ${c.value.minutesAgo}` : c.value.justNow
  })

  let disposed = false
  let pendingTimer: ReturnType<typeof setTimeout> | undefined
  let pendingChecks = 0
  let timer: ReturnType<typeof setInterval> | undefined
  let lastSyncAttempt = Date.now()

  async function load(refresh = false, background = false) {
    if (loading.value || disposed) return
    if (pendingTimer) {
      clearTimeout(pendingTimer)
      pendingTimer = undefined
    }
    if (!background) {
      pendingChecks = 0
      lastSyncAttempt = Date.now()
    }
    const requestedSource = background && data.value ? data.value.url : source.value.trim()
    const requestedId = spreadsheetId(requestedSource)
    if (data.value && data.value.spreadsheet_id !== requestedId) data.value = null
    if (!data.value) {
      try { data.value = readSnapshot(requestedSource, account.value) } catch { /* storage may be blocked */ }
      browserSnapshot.value = !!data.value
      stale.value = !!data.value?.stale
    }
    loading.value = true
    error.value = ''
    try {
      const response = await loadLifetimeDashboard(requestedSource, refresh)
      if (disposed) return
      data.value = response.data
      browserSnapshot.value = false
      stale.value = !!response.data.stale
      error.value = response.data.cache_error ? c.value.syncFailed : ''
      now.value = Date.now()
      try {
        saveSnapshot(response.data, account.value)
        if (!background) localStorage.setItem(sourceKey.value, requestedSource)
      } catch { /* optional storage */ }
      if (response.data.cache?.refreshing && pendingChecks++ < 40) {
        pendingTimer = setTimeout(() => { void load(false, true) }, 3000)
      } else {
        pendingChecks = 0
      }
    } catch (exception: any) {
      if (disposed) return
      const detail = exception?.response?.data?.detail
      error.value = typeof detail === 'string' ? detail : c.value.error
      stale.value = !!data.value
    } finally {
      loading.value = false
    }
  }

  onMounted(async () => {
    if (typeof route.query.source === 'string') source.value = route.query.source
    try {
      if (typeof route.query.source !== 'string') {
        source.value = localStorage.getItem(sourceKey.value) || localStorage.getItem('lifetime-dashboard-source') || defaultSource
      }
      autoRefresh.value = localStorage.getItem(autoKey.value) === 'true'
    } catch { /* use defaults */ }
    let personal = false; try { personal = !!localStorage.getItem(sourceKey.value) || !!localStorage.getItem('lifetime-dashboard-source') } catch { /* Optional storage. */ }
    if (typeof route.query.source !== 'string' && !personal) {
      try { source.value = (await workspaceApi.config('gripper')).data.source } catch { /* Built-in source remains available. */ }
    }
    if (disposed) return
    document.addEventListener('visibilitychange', focusRefresh)
    void load()
    timer = setInterval(() => {
      now.value = Date.now()
      if (autoRefresh.value && !document.hidden && now.value - lastSyncAttempt >= 600000) {
        lastSyncAttempt = now.value
        void load(false, true)
      }
    }, 1000)
  })

  watch(autoRefresh, value => {
    try { localStorage.setItem(autoKey.value, String(value)) } catch { /* optional storage */ }
  })

  function focusRefresh() {
    if (!document.hidden && (!data.value || Date.now() - Date.parse(data.value.fetched_at) > 600000)) void load(false, true)
  }
  onUnmounted(() => {
    document.removeEventListener('visibilitychange', focusRefresh)
    disposed = true
    if (timer) clearInterval(timer)
    if (pendingTimer) clearTimeout(pendingTimer)
  })

  return { source, data, loading, error, stale, browserSnapshot, autoRefresh, now, cacheAge, load }
}

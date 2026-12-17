import { onMounted, onUnmounted, ref } from 'vue'
import { agingOverviewApi, type AgingOverview } from '@/scripts/api/agingOverview'
import { mergeOverview } from './overviewModel'

export function useAgingOverview() {
  const data = ref<AgingOverview | null>(null)
  const loading = ref(true)
  const failed = ref(false)
  const now = ref(Date.now() / 1000)
  const refreshedAt = ref<number | null>(null)
  let disposed = false
  let polling = false
  let serverAnchor = now.value
  let localAnchor = performance.now()
  let pollTimer: ReturnType<typeof setInterval> | undefined
  let clockTimer: ReturnType<typeof setInterval> | undefined

  function tick() {
    now.value = serverAnchor + (performance.now() - localAnchor) / 1000
  }
  async function poll() {
    if (disposed || polling || document.hidden) return
    polling = true
    try {
      const response = await agingOverviewApi.snapshot()
      if (disposed) return
      data.value = mergeOverview(data.value, response.data)
      serverAnchor = response.data.server_time
      localAnchor = performance.now()
      tick()
      refreshedAt.value = response.data.server_time
      failed.value = false
    } catch {
      if (!disposed) failed.value = true
    } finally {
      polling = false
      if (!disposed) loading.value = false
    }
  }
  function onVisibility() {
    if (!document.hidden) { tick(); void poll() }
  }
  onMounted(() => {
    void poll()
    pollTimer = setInterval(() => { void poll() }, 30000)
    clockTimer = setInterval(tick, 1000)
    document.addEventListener('visibilitychange', onVisibility)
  })
  onUnmounted(() => {
    disposed = true
    if (pollTimer) clearInterval(pollTimer)
    if (clockTimer) clearInterval(clockTimer)
    document.removeEventListener('visibilitychange', onVisibility)
  })
  return { data, now, loading, failed, refreshedAt }
}

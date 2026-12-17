import { onMounted, onUnmounted, ref, type Ref } from 'vue'
import { agingLiveApi, type AgingLiveDevice } from '@/scripts/api/agingLive'
import { LIVE_POLL_SECONDS } from './liveModel'

export function useAgingLiveSnapshot(paused?: Ref<boolean>) {
  const devices = ref<AgingLiveDevice[]>([])
  const loading = ref(true)
  const failed = ref(false)
  let disposed = false
  let polling = false
  let timer: ReturnType<typeof setInterval> | undefined
  let version = 0

  async function poll() {
    if (disposed || polling || paused?.value || document.hidden) return
    const requestedVersion = version
    polling = true
    try {
      const { data } = await agingLiveApi.snapshot()
      if (!disposed && requestedVersion === version && !paused?.value) {
        devices.value = data.devices
        failed.value = false
      }
    } catch {
      if (!disposed && requestedVersion === version) failed.value = true
    } finally {
      polling = false
      loading.value = false
    }
  }

  function replaceDevices(next: AgingLiveDevice[]) {
    if (disposed) return
    version++
    devices.value = next
    failed.value = false
  }

  onMounted(() => {
    void poll()
    timer = setInterval(() => { void poll() }, LIVE_POLL_SECONDS * 1000)
  })
  onUnmounted(() => {
    disposed = true
    if (timer) clearInterval(timer)
  })
  return { devices, loading, failed, replaceDevices }
}

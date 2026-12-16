<template>
  <GripperWorkspaceShell active="monitor" :source="data?.url || source">
    <div class="device-page">
      <LifetimeLivePanel :reports="data?.devices ?? []" @select="openReport" />
    </div>
  </GripperWorkspaceShell>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import type { LifetimeDevice } from '@/scripts/api/lifetimeDashboard'
import { useLifetimeReportSource } from '@/scripts/modules/aging-validation/useLifetimeReportSource'
import LifetimeLivePanel from '@/components/LifetimeLivePanel.vue'
import GripperWorkspaceShell from './GripperWorkspaceShell.vue'

const router = useRouter()
const { source, data } = useLifetimeReportSource()

function openReport(report: LifetimeDevice) {
  void router.push({ name: 'GripperDevices', query: { source: data.value?.url || source.value, device: String(report.sheet_id) } })
}
</script>

<style scoped>
.device-page { min-width:0; padding:22px 0; }
@media (max-width:600px) {
  .device-page { padding-top:16px; }
}
</style>

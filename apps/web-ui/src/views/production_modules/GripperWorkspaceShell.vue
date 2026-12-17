<template>
  <AgingWorkspaceShell active="gripper" :source="source">
    <template #heading-actions><slot name="heading-actions" /></template>
    <section class="gripper-workspace">
      <h2>{{ c.gripperDevices }}</h2>
      <nav class="gripper-tabs" :aria-label="c.gripperDevices">
        <RouterLink
          :to="{ name: 'GripperDevices', query: {...route.query,source:props.source || route.query.source} }"
          :class="{ active: active === 'overview' }"
          :aria-current="active === 'overview' ? 'page' : undefined"
        >
          <LayoutDashboard :size="16" />{{ c.gripperTestOverview }}
        </RouterLink>
        <RouterLink
          :to="{ name: 'GripperMachineMonitor', query: {...route.query,source:props.source || route.query.source} }"
          :class="{ active: active === 'monitor' }"
          :aria-current="active === 'monitor' ? 'page' : undefined"
        >
          <Monitor :size="16" />{{ c.testMachineMonitor }}
        </RouterLink>
      </nav>
      <slot />
      <AgingOperationsPanel kind="gripper" />
    </section>
  </AgingWorkspaceShell>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { LayoutDashboard, Monitor } from '@lucide/vue'
import { useAppLocale } from '@/i18n'
import { agingWorkspaceZh, agingWorkspaceEn } from '@/i18n/locales/agingWorkspace'
import AgingOperationsPanel from "@/components/AgingOperationsPanel.vue"
import AgingWorkspaceShell from './AgingWorkspaceShell.vue'

const props=defineProps<{ active: 'overview' | 'monitor';source?: string }>()
const route = useRoute()
const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingWorkspaceZh : agingWorkspaceEn)
</script>

<style scoped>
.gripper-workspace { min-width:0; padding-top:24px; }
.gripper-workspace > h2 { margin:0 0 16px; font-size:20px; color:#284a39; }
.gripper-tabs { display:flex; gap:8px; padding:4px; border-radius:9px; background:#eaf0ed; width:fit-content; max-width:100%; box-sizing:border-box; }
.gripper-tabs a { display:flex; align-items:center; justify-content:center; gap:7px; padding:10px 16px; border-radius:6px; color:#61786d; font-size:14px; text-decoration:none; }
.gripper-tabs a.active { background:#fff; color:#177b68; font-weight:600; box-shadow:0 1px 4px #284a3914; }
.gripper-tabs a:hover { color:#177b68; }
.gripper-tabs a:focus-visible { outline:2px solid #177b68; outline-offset:2px; }
.gripper-tabs svg { flex-shrink:0; }
@media(max-width:520px) {
  .gripper-tabs { width:100%; }
  .gripper-tabs a { flex:1; padding:10px 8px; font-size:13px; }
}
</style>

<template>
  <main class="aging-workspace">
    <header class="aging-topbar">
      <RouterLink to="/" class="aging-brand" aria-label="Opentrons Test Engine"><img src="@/assets/dashboard/opentrons-mark.svg" alt="Opentrons Test Engine" /></RouterLink>
      <span class="aging-divider"></span><span class="aging-module">{{ c.module }}</span>
      <div class="aging-account"><LocaleSwitcher variant="dark" /><AuthUserMenu variant="dark" /></div>
    </header>
    <div class="aging-content">
      <nav class="aging-breadcrumb"><RouterLink to="/">Opentrons Test Engine</RouterLink><ChevronRight :size="13" /><span>{{ c.module }}</span></nav>
      <div class="aging-heading"><div><span class="aging-eyebrow">AGING VALIDATION</span><h1>{{ c.title }}</h1><p>{{ c.intro }}</p></div><slot name="heading-actions" /></div>
      <nav class="aging-tabs" :aria-label="c.module">
        <RouterLink :to="{ name: 'LifetimeDashboard' }" :class="{ active: route.name === 'LifetimeDashboard' }" :aria-current="route.name === 'LifetimeDashboard' ? 'page' : undefined"><LayoutDashboard :size="17" />{{ progressCopy.home }}</RouterLink>
        <RouterLink :to="{ name: 'GripperDevices', query: !isPmi ? toolQuery : undefined }" :class="{ active: gripperOverview }" :aria-current="gripperOverview ? 'page' : undefined"><LayoutDashboard :size="17" />{{ progressCopy.gripperOverview }}</RouterLink>
        <RouterLink :to="{ name: 'Ot3PmiOverview', query: isPmi ? toolQuery : undefined }" :class="{ active: ot3Overview }" :aria-current="ot3Overview ? 'page' : undefined"><LayoutDashboard :size="17" />{{ progressCopy.ot3Overview }}</RouterLink>
        <RouterLink :to="{ name: 'AgingScriptRunner', query: toolQuery }" :class="{ active: active === 'scripts' }" :aria-current="active === 'scripts' ? 'page' : undefined"><Terminal :size="17" />{{ c.scripts }}</RouterLink>
        <RouterLink :to="{ name: 'OT3DataDownload', query: toolQuery }" :class="{ active: active === 'download' }" :aria-current="active === 'download' ? 'page' : undefined"><Download :size="17" />{{ c.download }}</RouterLink>
        <RouterLink :to="{ name: isPmi ? 'Ot3PmiUpload' : 'GripperPmiLifetime', query: toolQuery }" :class="{ active: active === 'upload' }" :aria-current="active === 'upload' ? 'page' : undefined"><Upload :size="17" />{{ c.upload }}</RouterLink>
      </nav>
      <p v-if="['download','upload'].includes(active)" class="tool-context">{{o.currentType}} · <RouterLink :to="{name:'GripperDevices'}">Gripper</RouterLink> / <RouterLink :to="{name:'Ot3PmiOverview'}">OT3_PMI</RouterLink> · <strong>{{isPmi ? 'OT3_PMI' : 'Gripper'}}</strong></p>
      <slot />
    </div>
  </main>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ChevronRight, Download, LayoutDashboard, Terminal, Upload } from '@lucide/vue'
import AuthUserMenu from '@/components/AuthUserMenu.vue'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'
import { useAppLocale } from '@/i18n'
import { agingOperationsZh, agingOperationsEn } from '@/i18n/locales/agingOperations'
import { agingWorkspaceZh, agingWorkspaceEn } from '@/i18n/locales/agingWorkspace'
import { agingOverviewZh, agingOverviewEn } from '@/i18n/locales/agingOverview'
const props = defineProps<{ source?: string; active: 'overview' | 'gripper' | 'devices' | 'scripts' | 'download' | 'upload' }>()
const route = useRoute()
const gripperOverview = computed(() => ['GripperDevices', 'GripperMachineMonitor'].includes(String(route.name)))
const ot3Overview = computed(() => ['Ot3PmiOverview', 'Ot3PmiMonitor'].includes(String(route.name)))
const isPmi = computed(() => String(route.name).startsWith('Ot3Pmi') || route.query.test_type === 'ot3_pmi')
const toolQuery = computed(() => ({ ...route.query, source: props.source || route.query.source, test_type: isPmi.value ? 'ot3_pmi' : 'gripper' }))
const { locale } = useAppLocale()
const o = computed(() => locale.value === 'zh-CN' ? agingOperationsZh : agingOperationsEn)
const c = computed(() => locale.value === 'zh-CN' ? agingWorkspaceZh : agingWorkspaceEn)
const progressCopy = computed(() => locale.value === 'zh-CN' ? agingOverviewZh : agingOverviewEn)
</script>
<style scoped>
.tool-context{display:flex;align-items:center;gap:8px;color:#61786d;font-size:12px}.tool-context a{color:#177b68}
.aging-tabs { overflow-x:auto; scrollbar-width:thin; }.aging-tabs a { flex-shrink:0; white-space:nowrap; }
.aging-workspace { min-height:100vh; background:#f5f7f8; color:#22343c; --el-color-primary:#177b68; --el-color-primary-light-3:#5d9f91; --el-color-primary-light-5:#8ab9af; --el-color-primary-light-7:#b9d6ce; --el-color-primary-light-9:#eef6f2; --el-color-primary-dark-2:#126353; }
.aging-topbar { display:flex; align-items:center; gap:24px; min-height:72px; padding:14px 32px; background:#18252f; color:#d3dee3; }
.aging-brand img { display:block; width:154px; filter:brightness(0) invert(1); }.aging-divider { height:20px; width:1px; background:#ffffff25; }.aging-module { font-size:13px; }.aging-account { margin-left:auto; display:flex; align-items:center; gap:18px; }
.aging-content { max-width:1380px; margin:auto; padding:24px 32px 40px; }.aging-breadcrumb { display:flex; align-items:center; gap:8px; font-size:12px; color:#7b8d93; margin-bottom:26px; }.aging-breadcrumb a { color:#617984; text-decoration:none; }.aging-heading { display:flex; justify-content:space-between; align-items:center; gap:20px; margin-bottom:24px; }.aging-eyebrow { font-size:11px; letter-spacing:1.7px; color:#177b68; }.aging-heading h1 { font-size:29px; line-height:1.4; letter-spacing:-.6px; margin:6px 0; }.aging-heading p { color:#76878c; font-size:13px; }.aging-tabs { display:flex; gap:30px; border-bottom:1px solid #dfe7e4; margin-bottom:0; }.aging-tabs a { display:flex; align-items:center; gap:8px; padding:14px 0; color:#76878c; font-size:14px; text-decoration:none; border-bottom:2px solid transparent; }.aging-tabs a.active { color:#177b68; border-color:#177b68; font-weight:600; }.aging-tabs a:hover { color:#177b68; }
@media(max-width:700px) { .aging-tabs { flex-wrap:wrap; column-gap:18px; row-gap:0; }.aging-topbar { padding:14px 16px; gap:12px; }.aging-content { padding:20px 16px 28px; }.aging-module,.aging-divider { display:none; }.aging-brand img { width:125px; }.aging-account { gap:10px; }.aging-heading { align-items:flex-start; flex-direction:column; }.aging-heading h1 { font-size:25px; } }
</style>

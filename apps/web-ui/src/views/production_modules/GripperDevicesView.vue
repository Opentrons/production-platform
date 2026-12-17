<template>
  <GripperWorkspaceShell active="overview" :source="data?.url || source">
    <template #heading-actions><button class="button" :aria-expanded="sourceOpen" @click="sourceOpen = !sourceOpen"><Settings2 :size="16" />{{ c.sourceSettings }}</button></template>
    <div class="lifetime-dashboard">
    <div class="board-content">
      <div class="overview-heading"><div><span class="overview-kicker">LIFETIME OPERATIONS</span><h2>{{ c.overviewTitle }}</h2><p>{{ c.overviewIntro }}</p></div><button class="button primary sync-button" :disabled="loading" @click="load(true)"><RefreshCw :size="16" :class="{ spinning: loading }" />{{ loading ? c.syncing : c.sync }}</button></div>

      <section class="sheet-panel" :aria-label="liveCopy.reportSource">
        <div class="sheet-summary">
          <Database :size="20" />
          <div>
            <h2>{{ liveCopy.reportSource }}</h2>
            <a v-if="data" :href="data.url" class="sheet-title" target="_blank" rel="noopener noreferrer">
              {{ data.title }} <ArrowUpRight :size="14" />
            </a>
            <p v-if="data" class="sheet-age"><Clock3 :size="14" />{{ c.fromCache }} {{ fetched }} · {{ cacheAge }}</p>
            <p v-else class="sheet-age">{{ loading ? c.loading : c.cacheHint }}</p>
          </div>
        </div>
        <div class="sheet-actions">
          <span v-if="data" class="cache-state" :class="{ warning: stale || error }">{{ cacheState }}</span>
          <el-switch v-model="autoRefresh" :disabled="!data" :active-text="c.auto" :aria-label="c.auto" />
          <el-button :loading="loading" @click="load(true)">{{ c.sync }}</el-button>
        </div>
        <p v-if="stale && !error" class="sheet-notice" role="status"><Info :size="16" />{{ c.cacheExpired }}</p>
      </section>

      <form v-if="sourceOpen || (!data && !loading)" class="source-panel" @submit.prevent="load(false)">
        <label for="sheet-source"><Database :size="16" />{{ c.source }}</label>
        <div class="source-fields"><el-input id="sheet-source" v-model="source" :disabled="loading" placeholder="https://docs.google.com/spreadsheets/d/.../edit" /><el-button type="primary" native-type="submit" :loading="loading">{{ c.generate }}</el-button></div>
        <p>{{ c.schema }}</p>
      <WorkspaceSourceDefault kind="gripper" :source="source" /></form>
      <div v-if="error" class="notice error" role="alert"><CircleAlert :size="17" /><span>{{ error }}</span><button @click="load(true)">{{ c.retry }}</button></div>
      <details v-if="data?.warnings.length" class="data-warnings"><summary><CircleAlert :size="15" />{{ data.warnings.length }} {{ c.dataWarnings }}</summary><ul><li v-for="warning in data.warnings" :key="warning">{{ warning }}</li></ul></details>
      <LifetimeAutomationPanel />
      <div v-if="loading && !data" class="loading-panel" role="status"><RefreshCw :size="26" class="spinning" /><strong>{{ c.loading }}</strong><div class="skeleton-lines"><span></span><span></span><span></span></div></div>

      <template v-if="data">
        <section class="metrics-grid" :aria-label="c.fleet">
          <article class="metric-card fleet-metric">
            <div class="metric-label"><span>{{ c.devices }}</span><Monitor :size="18" /></div>
            <div class="metric-value">{{ fmt(data.summary.devices) }}<small>{{ c.units }}</small></div>
            <div class="fleet-counts"><span><i class="dot running"></i>{{ c.running }} <b>{{ displayDevices.filter(d => d.status === 'running').length }}</b></span><span><i class="dot completed"></i>{{ c.completedState }} <b>{{ displayDevices.filter(d => d.status === 'completed').length }}</b></span></div>
          </article>
          <article class="metric-card featured">
            <div class="metric-label"><span>{{ c.cycles }}</span><RotateCw :size="18" /></div>
            <div class="metric-value">{{ fmt(data.summary.cycles) }}</div>
            <div class="metric-footer"><span class="subtle-progress"><span :style="{ width: `${Math.min(100, Math.max(0, fleetCyclePercent ?? 0))}%` }"></span></span><span>{{ c.cyclePercent }} {{ fmt(fleetCyclePercent) }}{{ fleetCyclePercent === null ? '' : '%' }}</span></div>
          </article>
          <article class="metric-card"><div class="metric-label"><span>{{ c.hours }}</span><Clock3 :size="18" /></div><div class="metric-value">{{ fmt(data.summary.hours) }}<small>h</small></div><div class="metric-footer">{{ c.recordedTime }}</div></article>
          <article class="metric-card attention-metric" :class="{ 'has-attention': attentionDevices.length }"><div class="metric-label"><span>{{ c.attention }}</span><CircleAlert :size="18" /></div><div class="metric-value" :class="{ 'value-alert': attentionDevices.length }">{{ attentionDevices.length }}<small>{{ c.units }}</small></div><div class="metric-footer"><span>Stalls {{ fmt(data.summary.stalls) }}</span><span v-if="!attentionDevices.length">{{ c.normal }}</span></div></article>
        </section>

        <LifetimeFleetCharts :devices="displayDevices" :visible-devices="filtered" :selected-id="selectedId" :filter="deviceFilter" @filter="deviceFilter = $event" @select="selectDevice" />

        <section class="panel fleet-panel">
          <div class="section-heading"><div><span class="section-kicker">01 / {{ c.overview }}</span><h2>{{ c.fleet }} <small class="shown-count">{{ filtered.length }} / {{ data.summary.devices }}</small></h2></div><div class="fleet-tools"><el-input v-model="search" clearable :prefix-icon="Search" :placeholder="c.search" class="device-search" /><el-select v-model="sortBy" class="device-sort" :aria-label="c.sortSn"><el-option value="attention" :label="c.sortAttention" /><el-option value="sn" :label="c.sortSn" /><el-option value="progress" :label="c.sortProgress" /></el-select></div></div>
          <div class="device-filters" :aria-label="c.status"><button v-for="option in filterOptions" :key="option.key" :class="{ active: deviceFilter === option.key }" :aria-pressed="deviceFilter === option.key" @click="deviceFilter = option.key">{{ option.label }}<span>{{ option.count }}</span></button></div>
          <div class="fleet-table-wrap">
            <table class="fleet-table">
              <thead><tr><th>{{ c.device }}</th><th>{{ c.stage }}</th><th>{{ c.stagePercent }}</th><th>{{ liveCopy.liveProgress }}</th><th class="number">{{ c.cycles }}</th><th class="number">{{ c.hours }}</th><th class="number">Stalls</th><th></th></tr></thead>
              <tbody>
                <tr v-for="device in filtered" :key="device.sheet_id" :class="{ selected: selectedId === device.sheet_id }">
                  <td><button class="device-name" @click="selectDevice(device)"><span class="device-avatar"><Cpu :size="19" /></span><span><strong>{{ device.sn }}</strong><small><i class="dot" :class="device.status"></i>{{ liveMatches.get(device.sheet_id) ? liveCopy.status[liveMatches.get(device.sheet_id)!.status] : state(device.status) }}<span v-if="device.mode"> · {{ device.mode }}</span><span v-if="needsAttention(device)" class="attention-flag" :title="c.attentionHint"><CircleAlert :size="11" />{{ c.attention }}</span></small></span></button></td>
                  <td><span class="stage-label">{{ device.current_stage }}</span></td>
                  <td class="progress-cell"><div class="progress-meta"><span>{{ device.completed_stages }} / {{ device.stage_count }}</span><b>{{ device.stage_percent }}%</b></div><span class="progress-track"><span :style="{ width: `${device.stage_percent}%` }"></span></span></td>
                  <td class="live-table-cell"><template v-if="liveMatches.get(device.sheet_id)"><strong>{{ liveMatches.get(device.sheet_id)!.name || liveCopy.unnamed }}</strong><span>{{ liveMatches.get(device.sheet_id)!.ip }}</span><span>{{ liveCopy.progress }} {{ fmt(liveMatches.get(device.sheet_id)!.current_cycle) }} / {{ fmt(liveMatches.get(device.sheet_id)!.target_cycles) }} · {{ fmt(liveMatches.get(device.sheet_id)!.percent) }}%</span></template><span v-else>{{ liveCopy.historical }}</span></td><td class="number tabular">{{ fmt(device.cycles) }}</td><td class="number tabular">{{ fmt(device.hours) }}</td><td class="number tabular" :class="{ 'value-alert': (device.stalls ?? 0) > 0 }">{{ fmt(device.stalls) }}</td>
                  <td><button class="row-action" :aria-label="`${c.detail} ${device.sn}`" @click="selectDevice(device)"><ArrowDownRight :size="18" /></button></td>
                </tr>
                <tr v-if="!filtered.length"><td colspan="8" class="empty-row"><Search :size="23" /><span>{{ c.noMatches }}</span><button class="clear-filters" @click="search = ''; deviceFilter = 'all'">{{ c.clearFilters }}</button></td></tr>
              </tbody>
            </table>
          </div>
          <div class="panel-footnote"><Info :size="14" /><span>{{ c.percentHint }}</span></div>
        </section>

        <section class="panel matrix-panel">
          <div class="section-heading"><div><span class="section-kicker">02 / {{ c.progressOverview }}</span><h2>{{ c.stageMatrix }}</h2></div><div class="legend"><span v-for="key in chartStates" :key="key"><i class="dot" :style="{ background: stateColors[key] }"></i>{{ state(key) }}</span></div></div>
          <div class="matrix-wrap">
            <table class="matrix-table" :style="{ minWidth: `${230 + stageNames.length * 130}px` }"><thead><tr><th>{{ c.device }}</th><th v-for="stage in stageNames" :key="stage">{{ stage }}</th></tr></thead>
              <tbody><tr v-for="device in filtered" :key="device.sheet_id" :class="{ selected: selectedId === device.sheet_id }"><th><button @click="selectDevice(device)"><strong>{{ device.sn }}</strong><small>{{ device.completed_stages }} / {{ device.stage_count }} {{ c.completedState }}</small></button></th><td v-for="stage in stageNames" :key="stage"><button class="matrix-cell" :class="normalizeState(liveStage(device, stage) ? (liveStage(device, stage)!.status === 'running' ? 'running' : liveStage(device, stage)!.status === 'error' ? 'failed' : 'unknown') : stageFor(device, stage)?.status_key || 'unknown')" :disabled="!stageFor(device, stage)" :aria-label="`${device.sn} ${stage}: ${stageFor(device, stage) ? state(stageFor(device, stage)!.status_key) : c.notConfigured}`" :title="`${device.sn} · ${stage}\n${c.stageCycles}: ${fmt(stageFor(device, stage)?.cycles)}`" @click="selectDevice(device)"><span class="matrix-status"><Check v-if="!liveStage(device, stage) && stageFor(device, stage)?.status_key === 'completed'" :size="12" /><span v-else-if="liveStage(device, stage)?.status === 'running' || (!liveStage(device, stage) && stageFor(device, stage)?.status_key === 'running')" class="running-pulse"></span>{{ liveStage(device, stage) ? liveCopy.status[liveStage(device, stage)!.status] : stageFor(device, stage) ? state(stageFor(device, stage)!.status_key) : c.notConfigured }}</span><small>{{ fmt(liveStage(device, stage)?.current_cycle ?? stageFor(device, stage)?.cycles) }} <span v-if="liveStage(device, stage)">{{ liveCopy.live }}</span><span v-else-if="stageFor(device, stage)?.cycles != null">cycles</span></small></button></td></tr><tr v-if="!filtered.length"><td :colspan="stageNames.length + 1" class="empty-row">{{ c.noMatches }}</td></tr></tbody>
            </table>
          </div>
          <div class="panel-footnote"><Info :size="14" /><span>{{ c.matrixHint }}</span></div>
        </section>

        <section v-if="selected" ref="detailElement" class="device-section">
          <div class="section-heading"><div><span class="section-kicker">03 / {{ c.deviceReport }}</span><h2>{{ c.detail }}</h2></div><el-select v-model="selectedId" class="device-selector"><el-option v-for="device in data.devices" :key="device.sheet_id" :value="device.sheet_id" :label="device.sn" /></el-select></div>
          <div class="detail-layout">
            <aside class="device-profile">
              <div class="profile-illustration"><Cpu :size="42" :stroke-width="1.2" /><span>GRIPPER</span></div>
              <div class="profile-info"><span class="profile-caption">SERIAL NUMBER</span><h3>{{ selected.sn }}</h3><span class="status-pill" :class="selected.status"><i class="dot" :class="selected.status"></i>{{ state(selected.status) }}</span></div>
              <dl class="profile-facts"><div><dt>{{ c.stage }}</dt><dd>{{ selected.current_stage }}</dd></div><div><dt>{{ c.mode }}</dt><dd>{{ selected.mode || '—' }}</dd></div><div><dt>{{ c.jaw }}</dt><dd>{{ fmt(selected.jaw_avg) }} <small>mm</small></dd></div><div><dt>{{ c.maxJaw }}</dt><dd>{{ fmt(selected.jaw_max) }} <small>mm</small></dd></div><div><dt>{{ c.cyclePercent }}</dt><dd>{{ fmt(selected.cycle_percent) }}{{ selected.cycle_percent === null ? '' : '%' }}</dd></div></dl>
              <a class="profile-link" :href="selected.url" target="_blank" rel="noopener noreferrer">{{ c.openDevice }}<ArrowUpRight :size="15" /></a>
            </aside>
            <div class="detail-main">
              <div class="panel timeline-panel"><div class="timeline-heading"><h3>{{ c.testJourney }}</h3><span>{{ selected.completed_stages }} / {{ selected.stage_count }} {{ c.completedState }}</span></div><div class="stage-timeline"><div v-for="(stage, index) in selected.stages" :key="stage.stage" class="timeline-stage" :class="stage.status_key"><div class="timeline-marker"><Check v-if="stage.status_key === 'completed'" :size="14" /><span v-else>{{ String(index + 1).padStart(2, '0') }}</span></div><strong>{{ stage.stage }}</strong><span>{{ state(stage.status_key) }}</span><small>{{ fmt(stage.cycles) }} cycles</small></div></div></div>
              <div v-if="liveMatches.get(selected.sheet_id)" class="selected-live-note"><strong>{{ liveMatches.get(selected.sheet_id)!.name || liveCopy.unnamed }} · {{ liveMatches.get(selected.sheet_id)!.ip }}</strong><span>{{ liveCopy.status[liveMatches.get(selected.sheet_id)!.status] }} · {{ liveCopy.progress }} {{ fmt(liveMatches.get(selected.sheet_id)!.current_cycle) }} / {{ fmt(liveMatches.get(selected.sheet_id)!.target_cycles) }} · {{ fmt(liveMatches.get(selected.sheet_id)!.percent) }}%</span></div>
              <div v-else-if="linkedOt3" class="selected-live-note"><strong>{{ ot3DeviceLabel(linkedOt3) }}</strong><span>{{ liveCopy.historical }}</span></div>
              <LifetimeDeviceChart :device="selected" />
              <div class="panel measurements-panel">
                <div class="detail-tabs" role="tablist"><button id="run-tab" role="tab" :aria-selected="detailTab === 'runs'" aria-controls="run-panel" :class="{ active: detailTab === 'runs' }" @click="detailTab = 'runs'">{{ c.runs }}<CalendarRange :size="15" /></button><button id="pmi-tab" role="tab" :aria-selected="detailTab === 'pmi'" aria-controls="pmi-panel" :class="{ active: detailTab === 'pmi' }" @click="detailTab = 'pmi'">{{ c.pmi }}<Gauge :size="15" /></button></div>
                <div v-if="detailTab === 'runs'" id="run-panel" role="tabpanel" aria-labelledby="run-tab" class="tab-content">
                  <el-table :data="selected.stages" row-key="stage">
                    <el-table-column label="Lifetime" prop="stage" min-width="130" fixed />
                    <el-table-column :label="c.status" min-width="100"><template #default="{ row }"><span class="table-status"><i class="dot" :class="row.status_key"></i>{{ state(row.status_key) }}</span></template></el-table-column>
                    <el-table-column label="Cycles" min-width="95" align="right"><template #default="{ row }">{{ fmt(row.cycles) }}</template></el-table-column>
                    <el-table-column :label="c.hours" min-width="100" align="right"><template #default="{ row }">{{ fmt(row.hours) }}</template></el-table-column>
                    <el-table-column label="Stalls" width="75" align="right"><template #default="{ row }">{{ fmt(row.stalls) }}</template></el-table-column>
                    <el-table-column :label="c.start" prop="start" min-width="155" />
                    <el-table-column :label="c.sheetEnd" prop="end" min-width="155" />
                    <el-table-column :label="c.planCycles" min-width="125" align="right"><template #default="{ row }">{{ fmt(row.planned_cycles) }}</template></el-table-column>
                    <el-table-column :label="c.planDays" min-width="110" align="right"><template #default="{ row }">{{ fmt(row.planned_days) }}</template></el-table-column>
                    <el-table-column :label="c.estimateEnd" min-width="175"><template #default="{ row }">{{ time(row.estimated_end) }}</template></el-table-column>
                  </el-table><div class="panel-footnote"><Info :size="14" /><span>{{ c.planHint }}</span></div>
                </div>
                <div v-else id="pmi-panel" role="tabpanel" aria-labelledby="pmi-tab" class="tab-content">
                  <el-table :data="selected.pmi" :empty-text="c.empty"><el-table-column prop="stage" label="Lifetime" min-width="130" fixed /><el-table-column v-for="metric in pmiMetrics" :key="metric.key" :label="metric.label" min-width="130" align="right"><template #default="{ row }">{{ fmt(row[metric.key]) }}</template></el-table-column></el-table>
                </div>
              </div>
            </div>
          </div>
        </section>
        <footer class="board-footer"><span>{{ c.modified }} {{ time(data.modified_at) }}<template v-if="stale"> · {{ c.cacheExpired }}</template></span><span>Google Sheets <span class="footer-dot">·</span> {{ c.readonly }}</span></footer>
      </template>
    </div>
    </div>
  </GripperWorkspaceShell>
</template>
<script setup lang="ts">
import WorkspaceSourceDefault from "@/components/WorkspaceSourceDefault.vue";
import { computed, defineAsyncComponent, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowDownRight, ArrowUpRight, CalendarRange, Check, CircleAlert, Clock3, Cpu, Database, Gauge, Info, Monitor, RefreshCw, RotateCw, Search, Settings2 } from '@lucide/vue'
import GripperWorkspaceShell from './GripperWorkspaceShell.vue'
import LifetimeFleetCharts from '@/components/LifetimeFleetCharts.vue'
import LifetimeAutomationPanel from '@/components/LifetimeAutomationPanel.vue'
import { matchedLive, ot3DeviceLabel, overlayLive } from '@/scripts/modules/aging-validation/liveModel'
import { agingLiveZh, agingLiveEn } from '@/i18n/locales/agingLive'
import { chartStates, normalizeState, orderedStages, stageIdentity, stateColors } from '@/scripts/modules/aging-validation/dashboardCharts'
import { useAppLocale } from '@/i18n'
import { useLifetimeReportSource } from '@/scripts/modules/aging-validation/useLifetimeReportSource'
import { useAgingLiveSnapshot } from '@/scripts/modules/aging-validation/useAgingLiveSnapshot'
import { filterDevices, needsAttention, type DeviceFilter, type DeviceSort } from '@/scripts/modules/aging-validation/dashboardModel'
import { lifetimeDashboardZh, lifetimeDashboardEn } from '@/i18n/locales/lifetimeDashboard'
import type { LifetimeDevice } from '@/scripts/api/lifetimeDashboard'
const LifetimeDeviceChart = defineAsyncComponent(() => import('@/components/LifetimeDeviceChart.vue'))
const { locale } = useAppLocale()
const route = useRoute()
const { source, data, loading, error, stale, browserSnapshot, autoRefresh, now, cacheAge, load } = useLifetimeReportSource()
const selectedId = ref<number | null>(null), search = ref('')
const sourceOpen = ref(false)
const deviceFilter = ref<DeviceFilter>('all'), sortBy = ref<DeviceSort>('attention')
const detailTab = ref<'runs' | 'pmi'>('runs')
const detailElement = ref<HTMLElement | null>(null)
const { devices: liveDevices } = useAgingLiveSnapshot()
const liveCopy = computed(() => locale.value === 'zh-CN' ? agingLiveZh : agingLiveEn)
const displayDevices = computed(() => overlayLive(data.value?.devices || [], liveDevices.value, now.value / 1000))
const liveMatches = computed(() => matchedLive(data.value?.devices || [], liveDevices.value, now.value / 1000))
const selected = computed(() => data.value?.devices.find(d => d.sheet_id === selectedId.value))
const linkedOt3 = computed(() => {
  const sn = selected.value?.sn
  return sn ? liveDevices.value.find(device => device.linked_gripper_sn === sn) : undefined
})
const filtered = computed(() => filterDevices(displayDevices.value, search.value, deviceFilter.value, sortBy.value))
const attentionDevices = computed(() => displayDevices.value.filter(needsAttention))
const c = computed(() => locale.value === 'zh-CN' ? lifetimeDashboardZh : lifetimeDashboardEn)
const fetched = computed(() => data.value
  ? new Date(data.value.fetched_at).toLocaleString(locale.value, { hour12: false, timeZone: 'Asia/Shanghai' }) : '—')
const cacheState = computed(() => {
  if (data.value?.cache?.refreshing) return c.value.cacheRefreshing
  if (stale.value) return c.value.cacheExpired
  if (browserSnapshot.value) return c.value.browserCache
  return data.value?.cached ? c.value.cached : c.value.live
})
const filterOptions = computed(() => ([
  { key: 'all', label: c.value.all, count: data.value?.devices.length || 0 },
  { key: 'running', label: c.value.running, count: displayDevices.value.filter(d => d.status === 'running').length || 0 },
  { key: 'completed', label: c.value.completedState, count: displayDevices.value.filter(d => d.status === 'completed').length || 0 },
  { key: 'pending', label: c.value.pending, count: displayDevices.value.filter(d => d.status === 'pending').length || 0 },
  ...(['failed', 'unknown'] as const).filter(key => deviceFilter.value === key || displayDevices.value.some(d => d.status === key)).map(key => ({ key, label: state(key), count: displayDevices.value.filter(d => d.status === key).length || 0 })),
  { key: 'attention', label: c.value.attention, count: attentionDevices.value.length },
] as Array<{ key: DeviceFilter; label: string; count: number }>))
let linkedDeviceSelected = false
watch([data, () => route.query.device], ([report, deviceId], [, previousId]) => {
  if (deviceId !== previousId) linkedDeviceSelected = false
  if (!report) {
    selectedId.value = null
    return
  }
  const direct = report.devices.find(device => String(device.sheet_id) === deviceId)
  if (direct && !linkedDeviceSelected) {
    linkedDeviceSelected = true
    selectDevice(direct)
    return
  }
  if (report.devices.some(device => device.sheet_id === selectedId.value)) return
  let gid: string | null = null
  try {
    const url = new URL(source.value.trim())
    gid = url.searchParams.get('gid') ?? new URLSearchParams(url.hash.slice(1)).get('gid')
  } catch { /* A spreadsheet ID has no linked tab. */ }
  selectedId.value = report.devices.find(device => String(device.sheet_id) === gid)?.sheet_id ?? report.devices[0]?.sheet_id ?? null
})
watch(filtered, devices => {
  if (!devices.some(device => device.sheet_id === selectedId.value)) {
    selectedId.value = devices[0]?.sheet_id ?? null
  }
})
const stageNames = computed(() => orderedStages(data.value?.devices.flatMap(d => d.stages.map(s => s.stage)) || []))
const fleetCyclePercent = computed(() => {
  const devices = data.value?.devices || []
  if (!devices.length || devices.some(d => d.cycles === null)) return null
  const target = devices.reduce((total, device) => total + device.stages.reduce((sum, s) => sum + s.planned_cycles, 0), 0)
  return target ? Math.round(devices.reduce((sum, d) => sum + (d.cycles || 0), 0) / target * 1000) / 10 : null
})
function stageFor(device: LifetimeDevice, name: string) { return device.stages.find(s => stageIdentity(s.stage) === stageIdentity(name)) }
function liveStage(device: LifetimeDevice, name: string) {
  const live = liveMatches.value.get(device.sheet_id)
  return live?.phase && stageIdentity(live.phase) === stageIdentity(name) ? live : undefined
}
const pmiMetrics = [{ key: 'input_force', label: 'Input force (N)' }, { key: 'force', label: 'Avg force (N)' }, { key: 'jaw_avg', label: 'Avg jaw (mm)' }, { key: 's0_air', label: 'S0 Air (pF)' }, { key: 's0_slot', label: 'S0 Slot (pF)' }, { key: 's1_air', label: 'S1 Air (pF)' }, { key: 's1_slot', label: 'S1 Slot (pF)' }]
function fmt(value: unknown) { return value == null || value === '' ? '—' : typeof value === 'number' ? value.toLocaleString(locale.value, { maximumFractionDigits: 3 }) : String(value) }
function time(value: string | null) { return value ? new Date(value).toLocaleString(locale.value, { hour12: false, timeZone: 'Asia/Shanghai' }) : '—' }
function state(value: string) { return ({ completed: c.value.completedState, running: c.value.running, pending: c.value.pending, failed: c.value.failed } as Record<string, string>)[value] || c.value.unknown }
function selectDevice(device: LifetimeDevice) {
  if (!filtered.value.some(d => d.sheet_id === device.sheet_id)) { search.value = ''; deviceFilter.value = 'all' }
  selectedId.value = device.sheet_id
  void nextTick(() => detailElement.value?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }))
}
</script>
<style scoped>
.overview-heading { display:flex; align-items:center; justify-content:space-between; gap:20px; padding:25px 0 22px; }.overview-kicker { font-size:10px; letter-spacing:1.8px; color:#78968a; }.overview-heading h2 { font-size:23px; color:#244336; letter-spacing:-.5px; margin:7px 0; }.overview-heading p { color:#8b9c94; margin:0; font-size:13px; line-height:1.6; }.sync-button { flex-shrink:0; }
.shown-count { font-size:12px; color:#91a598; font-weight:400; letter-spacing:0; margin-left:7px; }
.fleet-tools { display:flex; align-items:center; gap:9px; }.fleet-tools .device-search { width:220px; }.device-sort { width:160px; }.device-sort :deep(.el-select__wrapper) { box-shadow:0 0 0 1px #e0e8e2 inset; font-size:12px; background:#fafcfb; border-radius:6px; }.device-filters { display:flex; flex-wrap:wrap; gap:8px; padding:0 24px 20px; }.device-filters button { display:inline-flex; align-items:center; gap:9px; border:1px solid #e4ebe6; border-radius:6px; background:#fff; color:#7a8f81; padding:8px 11px; font-size:12px; }.device-filters button span { color:#98a89f; font-variant-numeric:tabular-nums; font-size:11px; }.device-filters button.active { color:#25674c; background:#edf6ef; border-color:#c9e0d1; font-weight:600; }.device-filters button.active span { color:#397b59; }.device-filters button:hover { border-color:#a9c6b2; }
.attention-flag { display:inline-flex; align-items:center; gap:3px; margin-left:3px; color:#ad8444; background:#fff4df; padding:2px 4px; border-radius:3px; }.has-attention { border-color:#ead9b8 !important; background:#fffdf7 !important; }.data-warnings { margin:0 0 18px; border:1px solid #eae2cc; border-radius:7px; background:#fffdf5; color:#9a8359; padding:12px 16px; font-size:12px; }.data-warnings summary { display:flex; align-items:center; gap:7px; cursor:pointer; }.data-warnings ul { margin:12px 0 0; padding-left:20px; line-height:1.9; overflow-wrap:anywhere; }.clear-filters { border:0; background:#edf5ef; color:#377553; font-size:12px; padding:7px 12px; border-radius:5px; margin:12px auto 0; display:block; }
@media(max-width:850px) { .overview-heading { align-items:flex-start; }.fleet-tools { width:100%; }.fleet-tools .device-search { flex:1; max-width:none; width:auto; }.device-filters { padding-left:20px; padding-right:20px; } }
@media(max-width:560px) { .overview-heading { flex-direction:column; gap:15px; }.overview-heading h2 { font-size:21px; }.fleet-tools { flex-wrap:wrap; }.fleet-tools .device-search { min-width:150px; }.device-sort { width:140px; }.device-filters { gap:6px; padding:0 16px 16px; }.device-filters button { font-size:11px; padding:7px 8px; gap:6px; } }
.lifetime-dashboard { --ink:#182e3b; --muted:#768590; --accent:#167b68; --line:#e3e9e8; min-height:0; color:var(--ink); background:transparent; font-size:14px; }
.topbar { height:72px; display:flex; align-items:center; gap:24px; padding:0 40px; background:white; border-bottom:1px solid var(--line); }
.brand img { display:block; width:152px; }.topbar-divider { height:22px; width:1px; background:var(--line); }.workspace-label { color:#61737d; font-size:13px; }.topbar-actions { margin-left:auto; display:flex; align-items:center; gap:20px; }
a { color:inherit; text-decoration:none; }button { font:inherit; cursor:pointer; }button:disabled { cursor:wait; opacity:.55; }button:focus-visible,a:focus-visible { outline:2px solid var(--accent); outline-offset:4px; }
.board-content { width:100%; margin:auto; padding:0; }.breadcrumb { display:flex; align-items:center; gap:10px; font-size:12px; color:#87949a; margin-bottom:28px; }.breadcrumb a { color:#4b6573; }.page-heading { display:flex; align-items:center; justify-content:space-between; gap:24px; margin-bottom:28px; }.eyebrow { display:flex; align-items:center; gap:8px; color:var(--accent); font-size:10px; font-weight:700; letter-spacing:1.7px; }.eyebrow span { width:6px; height:6px; background:var(--accent); border-radius:50%; }h1 { font-size:30px; letter-spacing:-.9px; line-height:1.35; margin:9px 0; font-weight:700; }.page-heading p { color:var(--muted); font-size:13px; line-height:1.6; }.heading-actions { display:flex; gap:10px; flex-shrink:0; }.button { display:inline-flex; align-items:center; justify-content:center; gap:9px; min-height:40px; padding:0 16px; border:1px solid #dce4e2; border-radius:7px; background:white; font-size:13px; font-weight:600; }.button:hover { background:#eff4f2; }.button.primary { background:var(--accent); color:white; border-color:var(--accent); box-shadow:0 3px 5px #167b6814; }.button.primary:hover { background:#116350; }
.source-panel { background:white; border:1px solid var(--line); border-radius:10px; padding:20px; margin-bottom:18px; }.source-panel label { display:flex; align-items:center; gap:8px; font-weight:600; font-size:13px; }.source-fields { display:flex; gap:12px; margin:12px 0; }.source-panel p { color:var(--muted); font-size:12px; }.icon-button { display:flex; align-items:center; justify-content:center; border:0; color:#627983; background:transparent; width:28px; height:28px; border-radius:5px; }.icon-button:hover { background:#e7efed; }
.sheet-panel { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px 20px; margin-bottom:18px; padding:18px 22px; background:#fff; border:1px solid #dce7e1; border-radius:10px; }.sheet-summary { display:flex; gap:10px; min-width:0; color:#51665d; }.sheet-summary > svg { margin-top:2px; flex-shrink:0; }.sheet-summary h2 { margin:0 0 4px; color:#284a39; font-size:15px; }.sheet-title { display:inline-flex; align-items:center; gap:5px; color:#177b68; text-decoration:none; overflow-wrap:anywhere; }.sheet-title svg { flex-shrink:0; }.sheet-title:hover { text-decoration:underline; }.sheet-age { display:flex; align-items:center; gap:6px; margin:5px 0 0; font-size:12px; }.sheet-age svg { flex-shrink:0; }.sheet-actions { display:flex; flex-wrap:wrap; align-items:center; gap:8px 14px; }.cache-state { display:inline-block; border-radius:5px; padding:4px 8px; background:#edf6ef; color:#315d44; font-size:12px; }.cache-state.warning, .sheet-notice { color:#805017; background:#fff4df; }.sheet-notice { display:flex; align-items:center; gap:8px; flex-basis:100%; margin:0; padding:9px 12px; border-radius:6px; font-size:13px; overflow-wrap:anywhere; }.sheet-notice svg { flex-shrink:0; }
.metrics-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:16px; margin-bottom:28px; }.metric-card { border:1px solid var(--line); border-radius:10px; background:white; padding:21px 22px; min-height:158px; }.metric-label { display:flex; align-items:center; justify-content:space-between; color:#7b8c94; font-size:13px; }.metric-label svg { color:#9aadaf; }.metric-value { font-size:32px; letter-spacing:-1px; line-height:1.25; margin:15px 0 17px; font-weight:650; font-variant-numeric:tabular-nums; }.metric-value small { font-size:12px; color:#8a9a9f; font-weight:400; margin-left:9px; letter-spacing:0; }.metric-footer { display:flex; align-items:center; gap:12px; color:#91a0a5; font-size:12px; }.featured { background:#edf6f2; border-color:#d6e9e1; }.featured .metric-value { color:#12634f; }.featured .metric-label { color:#577f70; }.subtle-progress { width:54px; height:4px; overflow:hidden; border-radius:5px; background:#cee4da; }.subtle-progress > span { display:block; background:#24876b; height:100%; }.fleet-counts { display:flex; align-items:center; gap:18px; font-size:11px; color:#7a8d95; }.fleet-counts > span { display:flex; align-items:center; gap:5px; }.fleet-counts b { color:#2e4c53; font-weight:600; }
.dot { display:inline-block; width:6px; height:6px; flex-shrink:0; background:#bac4c8; border-radius:50%; }.dot.running { background:#d9a555; }.dot.completed { background:#299d80; }.dot.failed { background:#da716a; }.value-alert { color:#bc554c; }
.panel { background:white; border:1px solid var(--line); border-radius:11px; overflow:hidden; margin-bottom:24px; }.section-heading { display:flex; align-items:center; justify-content:space-between; gap:18px; padding:23px 24px; }.section-kicker { color:#90a0a5; font-size:10px; letter-spacing:.7px; font-weight:500; }h2 { font-size:17px; margin:6px 0 0; letter-spacing:-.3px; }.device-search { max-width:245px; }.device-search :deep(.el-input__wrapper) { box-shadow:0 0 0 1px #e7eceb inset; background:#fafbfb; border-radius:6px; }.panel-footnote { display:flex; align-items:flex-start; gap:8px; padding:13px 24px; background:#fbfcfc; color:#94a0a4; font-size:11px; line-height:1.6; border-top:1px solid #edf1ef; }.panel-footnote svg { flex-shrink:0; margin-top:2px; }
.fleet-table-wrap,.matrix-wrap { overflow:auto; scrollbar-width:thin; }.fleet-table,.matrix-table { width:100%; border-collapse:collapse; text-align:left; white-space:nowrap; }.fleet-table th { font-size:12px; color:#8b999f; font-weight:500; background:#fbfcfc; padding:12px 20px; border-top:1px solid #edf1ef; border-bottom:1px solid #edf1ef; }.fleet-table td { padding:15px 20px; border-bottom:1px solid #eef2f0; color:#4f6770; font-size:13px; }.fleet-table th:first-child,.fleet-table td:first-child { padding-left:24px; }.fleet-table tbody tr:last-child td { border-bottom:0; }.fleet-table tbody tr:hover { background:#fafcfb; }.fleet-table tbody tr.selected { background:#f0f7f4; }.fleet-table tbody tr.selected td:first-child { box-shadow:inset 3px 0 var(--accent); }.number { text-align:right; }.tabular { font-variant-numeric:tabular-nums; }.device-name { display:flex; align-items:center; gap:12px; text-align:left; padding:0; border:0; background:transparent; }.device-avatar { display:flex; align-items:center; justify-content:center; width:36px; height:38px; background:#f0f4f3; color:#7f999a; border:1px solid #e4ebe8; border-radius:6px; }.selected .device-avatar { background:#e4f0ea; color:var(--accent); border-color:#d3e6dc; }.device-name strong { display:block; color:#2b444e; font-size:13px; font-weight:600; letter-spacing:.1px; }.device-name small { display:flex; align-items:center; gap:5px; color:#8b9c9f; margin-top:6px; font-size:10px; }.stage-label { font-size:12px; color:#647b81; }.progress-cell { min-width:150px; width:18%; }.progress-meta { display:flex; align-items:center; justify-content:space-between; gap:20px; font-size:10px; color:#92a29f; margin-bottom:7px; }.progress-meta b { color:#4f7565; font-weight:500; }.progress-track { display:block; height:4px; border-radius:5px; background:#e9efec; overflow:hidden; }.progress-track > span { height:100%; display:block; background:#5b9d83; border-radius:5px; transition:width .3s; }.row-action { display:flex; justify-content:center; align-items:center; border:1px solid #e4ece8; background:white; color:#6e8e83; width:29px; height:29px; border-radius:6px; }.row-action:hover { border-color:#84b49d; color:var(--accent); }.empty-row { text-align:center; height:160px; }.empty-row>svg { display:block; margin:10px auto; color:#afbeb3; }.empty-row>span { display:block; color:#8d9f93; }
.legend { display:flex; align-items:center; gap:18px; color:#87999d; font-size:11px; }.legend > span { display:flex; align-items:center; gap:6px; }.matrix-panel .section-heading { padding-bottom:16px; }.matrix-table { table-layout:fixed; min-width:750px; }.matrix-table thead th { color:#94a1a7; font-size:12px; font-weight:500; padding:10px 7px; text-align:center; }.matrix-table th:first-child { width:250px; text-align:left; padding-left:24px; }.matrix-table tbody th { font-size:11px; font-weight:500; }.matrix-table tbody th button { border:0; background:transparent; color:#5d747c; text-align:left; padding:8px 0; font-size:11px; }.matrix-table td { padding:5px 7px; }.matrix-table tbody tr:last-child td,.matrix-table tbody tr:last-child th { padding-bottom:22px; }.matrix-table tr td:last-child { padding-right:24px; }.matrix-cell { display:flex; align-items:center; justify-content:center; width:100%; height:28px; border:1px solid transparent; border-radius:4px; color:#abb7b9; background:#f3f6f5; font-size:11px; }.matrix-cell.completed { background:#d6ece2; color:#398566; }.matrix-cell.running { background:#fff4df; border-color:#ebd39e; color:#b18a3f; }.matrix-cell.failed { background:#fbe8e6; color:#d17068; }.matrix-cell.absent { background:transparent; }.running-pulse { height:6px; width:6px; border-radius:50%; background:#cc9d47; }.matrix-cell:hover { filter:brightness(.96); }
.device-section { scroll-margin-top:24px; }.device-section > .section-heading { padding:4px 0 22px; }.device-selector { width:250px; }.detail-layout { display:grid; grid-template-columns:250px minmax(0,1fr); gap:20px; }.device-profile { align-self:start; border:1px solid var(--line); border-radius:11px; overflow:hidden; background:white; }.profile-illustration { position:relative; background:radial-gradient(ellipse at 50% 100%,#dcece5,transparent),#edf3f0; min-height:140px; display:flex; flex-direction:column; justify-content:center; align-items:center; gap:14px; color:#7fa291; border-bottom:1px solid #e3ece7; }.profile-illustration span { font-size:9px; letter-spacing:2.7px; color:#88a196; }.profile-info { padding:20px 18px 8px; }.profile-caption { font-size:8px; color:#a2afb2; letter-spacing:1.3px; }.profile-info h3 { font-size:13px; margin:7px 0 12px; word-break:break-all; letter-spacing:-.2px; }.status-pill { display:inline-flex; gap:6px; align-items:center; color:#899c9e; background:#f2f5f4; border-radius:4px; font-size:10px; padding:4px 7px; }.status-pill.running { color:#b48439; background:#fff5e3; }.status-pill.completed { color:#428467; background:#edf6f0; }.profile-facts { padding:8px 18px 14px; }.profile-facts div { display:flex; align-items:center; justify-content:space-between; gap:6px; padding:11px 0; border-bottom:1px solid #f0f3f2; }.profile-facts dt { font-size:10px; color:#96a3a7; }.profile-facts dd { font-size:11px; font-weight:600; color:#506c73; text-align:right; }.profile-facts small { font-size:9px; color:#91a3a6; font-weight:400; }.profile-link { display:flex; justify-content:center; align-items:center; gap:9px; border-top:1px solid #edf1ef; padding:15px; font-size:11px; color:#4c8372; }.profile-link:hover { background:#f4f9f6; }
.detail-main { min-width:0; }.timeline-heading { display:flex; align-items:center; justify-content:space-between; padding:20px 22px; }.timeline-heading h3 { font-size:13px; font-weight:600; }.timeline-heading > span { font-size:10px; color:#90a2a4; }.stage-timeline { display:flex; overflow:auto; padding:8px 22px 25px; gap:0; }.timeline-stage { position:relative; display:flex; flex:1; min-width:105px; flex-direction:column; align-items:flex-start; gap:6px; }.timeline-stage:not(:last-child):before { content:''; position:absolute; height:1px; background:#e7eeeb; top:12px; left:28px; right:4px; }.timeline-stage.completed:not(:last-child):before { background:#a2c9b5; }.timeline-marker { display:flex; align-items:center; justify-content:center; height:25px; width:25px; color:#acb9b8; border-radius:50%; border:1px solid #e6eeea; background:#fafcfb; margin-bottom:5px; font-size:9px; }.completed .timeline-marker { background:#34886a; color:white; border-color:#34886a; }.running .timeline-marker { background:#fff4df; color:#b58c47; border-color:#e9cf9c; }.failed .timeline-marker { color:#c6665b; background:#fbeeea; }.timeline-stage strong { font-size:10px; font-weight:500; color:#627c80; }.timeline-stage > span { font-size:9px; color:#98a9aa; }.timeline-stage > small { font-size:9px; color:#a8b5b5; font-variant-numeric:tabular-nums; }.detail-tabs { display:flex; gap:26px; border-bottom:1px solid #e7edea; padding:0 22px; }.detail-tabs button { display:flex; align-items:center; gap:10px; border:0; border-bottom:2px solid transparent; background:none; padding:17px 0; color:#a0adaf; font-size:12px; }.detail-tabs button.active { color:#32775d; border-bottom-color:#32775d; }.tab-content :deep(.el-table) { font-size:12px; --el-table-border-color:#edf1ef; --el-table-header-bg-color:#fafcfb; --el-table-header-text-color:#8e9f9f; --el-table-text-color:#5b757c; --el-table-row-hover-bg-color:#f7faf8; }.tab-content :deep(.el-table th.el-table__cell) { font-weight:500; padding:11px 0; }.tab-content :deep(.el-table td.el-table__cell) { padding:13px 0; font-variant-numeric:tabular-nums; }.table-status { display:flex; gap:5px; align-items:center; }.board-footer { display:flex; justify-content:space-between; gap:18px; padding:8px 0 28px; font-size:10px; color:#a3b0b3; }.footer-dot { margin:0 8px; }
.notice { margin:12px 0; padding:13px 16px; border-radius:7px; font-size:12px; line-height:1.6; display:flex; align-items:center; gap:10px; }.notice svg { flex-shrink:0; }.notice.error { background:#fcf0ed; color:#b75d4d; }.notice.warning { background:#fff7e9; color:#a48048; }.notice button { margin-left:auto; background:white; border:1px solid #ecd8cf; border-radius:4px; padding:4px 8px; color:inherit; white-space:nowrap; }.loading-panel { padding:90px 20px; display:flex; align-items:center; flex-direction:column; gap:20px; color:#74948b; }.loading-panel strong { font-size:13px; }.skeleton-lines { width:min(600px,100%); display:flex; flex-direction:column; gap:12px; margin-top:16px; }.skeleton-lines span { height:12px; background:#e9efec; border-radius:5px; animation:pulse 2s infinite; }.skeleton-lines span:nth-child(2) { width:85%; }.skeleton-lines span:nth-child(3) { width:65%; }.spinning { animation:spin 1.3s linear infinite; }@keyframes spin { to { transform:rotate(360deg); } }@keyframes pulse { 50% { opacity:.4; } }

@media(max-width:1100px) { .detail-layout { grid-template-columns:215px minmax(0,1fr); }.metric-card { padding:18px; }.metric-value { font-size:28px; }.fleet-counts { gap:8px; } }
@media(max-width:850px) { .board-content { padding:0; }.topbar { padding:0 20px; gap:16px; }.workspace-label { display:none; }.metrics-grid { grid-template-columns:repeat(2,minmax(0,1fr)); }.detail-layout { grid-template-columns:1fr; }.device-profile { display:grid; grid-template-columns:150px minmax(0,1fr); }.profile-illustration { grid-row:1 / 3; min-height:160px; }.profile-info { padding:18px 20px 4px; }.profile-facts { padding:4px 20px 12px; display:flex; flex-wrap:wrap; column-gap:24px; }.profile-facts div { gap:10px; padding:8px 0; }.profile-link { grid-column:1 / -1; }.page-heading { align-items:flex-start; }.heading-actions { flex-direction:column; }.section-heading { padding:20px; }.legend { gap:10px; }.stage-timeline { padding-left:20px; }.timeline-stage { min-width:110px; } }
@media(max-width:560px) { .topbar { height:auto; min-height:64px; padding:14px 16px; gap:12px; flex-wrap:wrap; }.brand img { width:120px; }.topbar-divider { display:none; }.topbar-actions { gap:8px; }.board-content { padding:0; }.page-heading { flex-direction:column; gap:18px; }.heading-actions { flex-direction:row; width:100%; }.heading-actions .button { flex:1; }.breadcrumb { margin-bottom:22px; }h1 { font-size:26px; }.metric-card { padding:16px 13px; min-height:147px; }.metric-value { font-size:25px; }.metrics-grid { gap:10px; }.fleet-counts { flex-wrap:wrap; gap:5px; }.metric-footer { flex-wrap:wrap; gap:8px; font-size:10px; }.section-heading { flex-wrap:wrap; gap:14px; padding:18px; }.device-search { max-width:none; }.device-selector { width:100%; }.legend { flex-wrap:wrap; }.panel-footnote { padding:12px 16px; }.source-fields { flex-direction:column; }.sheet-panel { padding:14px; }.board-footer { flex-direction:column; font-size:9px; }.detail-tabs { gap:20px; padding:0 18px; } }
@media(max-width:560px) { .device-profile { grid-template-columns:90px minmax(0,1fr); }.profile-illustration { min-height:140px; }.profile-illustration span { font-size:8px; letter-spacing:1px; }.profile-info { padding:16px 12px 4px; }.profile-facts { padding:4px 12px 10px; column-gap:16px; }.device-profile .profile-info h3 { font-size:12px; }.fleet-table-wrap,.matrix-wrap { scrollbar-width:thin; }.timeline-stage strong,.timeline-stage > span,.timeline-stage > small { font-size:11px; } }
@media(prefers-reduced-motion:reduce) { .spinning,.skeleton-lines span { animation:none; }.progress-track > span { transition:none; } }
.dot.completed { background:#23876b; }.dot.running { background:#3789bd; }.dot.pending { background:#b9cbd4; }.dot.failed { background:#d16a59; }.dot.unknown { background:#a18abb; }
.matrix-wrap { max-height:480px; border-top:1px solid #edf1ef; }.matrix-table { table-layout:fixed; }.matrix-table th:first-child { width:230px; position:sticky; left:0; z-index:1; background:#fff; border-right:1px solid #edf1ef; }.matrix-table thead th { position:sticky; top:0; z-index:2; background:#f7faf8; padding:16px 8px; color:#60786c; border-bottom:1px solid #e7eeea; }.matrix-table thead th:first-child { z-index:3; background:#f7faf8; }.matrix-table tbody th button { display:flex; flex-direction:column; gap:7px; padding:14px 0; }.matrix-table tbody th strong { font-size:12px; font-weight:600; color:#466654; }.matrix-table tbody th small { font-size:10px; color:#738779; font-weight:400; }.matrix-table tbody tr.selected th { background:#eff6f2; box-shadow:inset 3px 0 #23876b; }.matrix-table tbody td { padding:7px; }.matrix-table tbody tr:last-child td,.matrix-table tbody tr:last-child th { padding-bottom:12px; }.matrix-table tbody tr:last-child td:last-child { padding-right:24px; }
.matrix-cell { flex-direction:column; height:58px; gap:7px; border-radius:7px; border:1px solid #e2eae5; background:#f3f6f7; font-size:11px; }.matrix-status { display:flex; align-items:center; justify-content:center; gap:5px; font-weight:500; }.matrix-cell small { font-size:11px; font-variant-numeric:tabular-nums; }.matrix-cell small>span { font-size:9px; opacity:.75; }.matrix-cell.completed { background:#e8f4ed; border-color:#d4e8db; color:#287855; }.matrix-cell.running { background:#eaf4fb; border-color:#c6dfee; color:#2e7eaf; }.matrix-cell.pending { background:#f3f6f8; color:#778b96; border-color:#e4ebef; }.matrix-cell.failed { background:#fceee9; color:#b45b49; border-color:#f0d4cc; }.matrix-cell.unknown { background:#f4eff8; color:#8e73a5; border-color:#e8ddf0; }.matrix-cell:disabled { cursor:default; opacity:.7; background:#fafbfa; border:1px dashed #e3e9e5; color:#95a29b; }.running-pulse { background:#3789bd; box-shadow:0 0 0 3px #3789bd15; }
.status-pill.running { color:#2e7eaf; background:#eaf4fb; }.status-pill.failed { color:#b45b49; background:#fceee9; }.status-pill.unknown { color:#8e73a5; background:#f4eff8; }.timeline-heading h3 { font-size:14px; }.timeline-heading>span { font-size:12px; color:#6f8879; }.timeline-marker { width:31px; height:31px; font-size:11px; }.timeline-stage:not(:last-child):before { top:15px; left:36px; right:8px; }.running .timeline-marker { color:#2e7eaf; background:#eaf4fb; border-color:#c6dfee; }.unknown .timeline-marker { background:#f4eff8; color:#8e73a5; }.timeline-stage { min-width:120px; gap:8px; }.timeline-stage strong { font-size:12px; color:#496c56; }.timeline-stage>span { font-size:11px; color:#708577; }.timeline-stage>small { font-size:11px; color:#7b8f81; }.profile-caption { font-size:10px; color:#71897d; }.profile-facts dt { font-size:12px; color:#72887c; }.profile-facts dd { font-size:12px; }.profile-info h3 { font-size:14px; }.status-pill { font-size:11px; }.panel-footnote { color:#71857b; }
@media(max-width:560px) { .matrix-table th:first-child { width:180px; padding-left:16px; }.matrix-table tbody th strong { font-size:11px; }.matrix-wrap { max-height:400px; } }
.live-table-cell { min-width:240px; }.live-table-cell strong { display:block; color:#3c7758; font-size:12px; }.live-table-cell span { display:block; font-size:10px; color:#7a9182; margin-top:4px; }
.selected-live-note { display:flex; flex-wrap:wrap; gap:8px 20px; margin:0 0 20px; padding:16px 20px; border:1px solid #cfe2d6; background:#eff8f3; border-radius:8px; color:#3f7656; font-size:12px; }
</style>

<template>
  <section class="fleet-charts" :aria-label="c.chartOverview">
    <article class="chart-card status-card">
      <header><div><span class="eyebrow">FLEET STATUS</span><h3>{{ c.statusDistribution }}</h3></div><span class="scope">{{ c.all }}</span></header>
      <div class="status-layout">
        <div class="status-ring" :style="{ background: ringGradient }" role="img" :aria-label="ringDescription">
          <div class="ring-center"><strong>{{ devices.length }}</strong><span>{{ c.devices }}</span></div>
        </div>
        <div class="status-breakdown">
          <button v-for="item in distribution" :key="item.key" :aria-pressed="filter === item.key" :class="{ active: filter === item.key }" :title="c.clickToFilter" @click="emit('filter', filter === item.key ? 'all' : item.key)">
            <span class="swatch" :style="{ background: stateColors[item.key] }"></span><span class="status-name">{{ label(item.key) }}</span><strong>{{ item.count }}</strong><span class="percentage">{{ devices.length ? Math.round(item.count / devices.length * 100) : 0 }}%</span>
          </button>
        </div>
      </div>
      <footer>{{ c.distributionHint }}</footer>
    </article>
    <article class="chart-card comparison-card">
      <header><div><span class="eyebrow">DEVICE PROGRESS</span><h3>{{ c.progressComparison }}</h3></div><span class="scope">{{ c.shown }} {{ visibleDevices.length }} / {{ devices.length }}</span></header>
      <div class="bar-legend"><span v-for="key in chartStates" :key="key"><i :style="{ background: stateColors[key] }"></i>{{ label(key) }}</span></div>
      <div v-if="visibleDevices.length" class="progress-rows" :class="{ expanded }">
        <button v-for="item in progressRows" :key="item.device.sheet_id" class="progress-row" :class="{ selected: selectedId === item.device.sheet_id }" :aria-label="`${item.device.sn}: ${item.description}`" :title="`${item.device.sn}\n${item.description}\n${c.clickToInspect}`" @click="emit('select', item.device)">
          <span class="bar-name">{{ item.device.sn }}</span>
          <span class="stacked-bar"><span v-for="key in chartStates" :key="key" :style="{ width: `${item.total ? item.counts[key] / item.total * 100 : 0}%`, background: stateColors[key] }"><span v-if="item.total && item.counts[key] / item.total >= .16">{{ item.counts[key] }}</span></span></span>
          <strong class="bar-percent">{{ item.device.stage_percent }}<small>%</small></strong>
        </button>
      </div>
      <div v-else class="chart-empty">{{ c.noMatches }}</div>
      <footer><span>{{ c.progressComparisonHint }}</span><button v-if="visibleDevices.length > 8" class="expand" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? c.collapseChart : `${c.expandChart} (${visibleDevices.length})` }}</button></footer>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAppLocale } from '@/i18n'
import type { LifetimeDevice } from '@/scripts/api/lifetimeDashboard'
import type { DeviceFilter } from '@/scripts/modules/aging-validation/dashboardModel'
import { chartStates, stageCounts, stateColors, statusCounts, type ChartState } from '@/scripts/modules/aging-validation/dashboardCharts'
import { lifetimeDashboardZh, lifetimeDashboardEn } from '@/i18n/locales/lifetimeDashboard'

const props = defineProps<{ devices: LifetimeDevice[]; visibleDevices: LifetimeDevice[]; selectedId: number | null; filter: DeviceFilter }>()
const emit = defineEmits<{ filter: [value: DeviceFilter]; select: [device: LifetimeDevice] }>()
const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? lifetimeDashboardZh : lifetimeDashboardEn)
const expanded = ref(false)
const label = (key: ChartState) => ({ completed: c.value.completedState, running: c.value.running, pending: c.value.pending, failed: c.value.failed, unknown: c.value.unknown })[key]
const distribution = computed(() => {
  const counts = statusCounts(props.devices)
  return chartStates.map(key => ({ key, count: counts[key] }))
})
const ringGradient = computed(() => {
  if (!props.devices.length) return '#edf1f3'
  let offset = 0
  return `conic-gradient(${distribution.value.filter(item => item.count).map(item => {
    const start = offset
    offset += item.count / props.devices.length * 100
    return `${stateColors[item.key]} ${start}% ${offset}%`
  }).join(',')})`
})
const ringDescription = computed(() => distribution.value.map(item => `${label(item.key)} ${item.count}`).join(', '))
const progressRows = computed(() => (expanded.value ? props.visibleDevices : props.visibleDevices.slice(0, 8)).map(device => {
  const counts = stageCounts(device)
  return { device, counts, total: device.stages.length,
    description: chartStates.map(key => `${label(key)} ${counts[key]}`).join(' · ') }
}))
</script>

<style scoped>
.fleet-charts { display:grid; grid-template-columns:minmax(330px,.85fr) minmax(0,1.45fr); gap:20px; margin:0 0 24px; }
.chart-card { display:flex; flex-direction:column; min-width:0; background:#fff; border:1px solid #e1e9e6; border-radius:12px; overflow:hidden; box-shadow:0 3px 10px #203e3004; }
header { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; padding:23px 24px 16px; }h3 { font-size:16px; font-weight:650; color:#29463f; margin:7px 0 0; }.eyebrow { color:#6e8880; font-size:10px; letter-spacing:1.5px; }.scope { margin-top:3px; color:#6c7f78; font-size:11px; white-space:nowrap; background:#f3f7f5; border-radius:5px; padding:5px 8px; }
.status-layout { display:flex; align-items:center; justify-content:center; gap:24px; min-height:257px; padding:12px 24px 24px; flex:1; }.status-ring { width:170px; height:170px; flex-shrink:0; border-radius:50%; display:flex; align-items:center; justify-content:center; }.ring-center { display:flex; flex-direction:column; align-items:center; justify-content:center; width:130px; height:130px; border-radius:50%; background:#fff; box-shadow:0 0 0 5px #ffffff90; }.ring-center strong { font-size:36px; font-weight:650; letter-spacing:-1.3px; color:#243e37; font-variant-numeric:tabular-nums; }.ring-center span { font-size:12px; color:#72857d; margin-top:4px; }
.status-breakdown { flex:1; max-width:220px; min-width:130px; }.status-breakdown button { display:flex; align-items:center; gap:8px; width:100%; padding:10px 7px; border:1px solid transparent; border-radius:6px; background:transparent; font:inherit; color:#586e64; text-align:left; cursor:pointer; }.status-breakdown button:hover,.status-breakdown button.active { background:#f0f7f3; border-color:#dce9e0; }.swatch { width:8px; height:8px; border-radius:3px; flex-shrink:0; }.status-name { font-size:12px; flex:1; }.status-breakdown strong { font-size:14px; font-weight:600; color:#2c473e; font-variant-numeric:tabular-nums; }.percentage { width:35px; text-align:right; font-size:11px; color:#6f8379; font-variant-numeric:tabular-nums; }
.bar-legend { display:flex; gap:14px; flex-wrap:wrap; padding:0 24px 14px; font-size:11px; color:#657c70; }.bar-legend span { display:flex; align-items:center; gap:5px; }.bar-legend i { width:8px; height:8px; border-radius:2px; }.progress-rows { padding:0 16px 16px; min-height:218px; }.progress-rows.expanded { max-height:380px; overflow-y:auto; scrollbar-width:thin; }.progress-row { display:grid; grid-template-columns:minmax(110px,1fr) minmax(70px,1.1fr) 51px; align-items:center; gap:14px; padding:10px 8px; width:100%; text-align:left; background:transparent; border:1px solid transparent; border-radius:6px; font:inherit; cursor:pointer; }.progress-row:hover { background:#f5f9f7; }.progress-row.selected { background:#eff6f2; border-color:#dce9e0; }.bar-name { font-size:12px; color:#405e50; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-weight:500; }.stacked-bar { display:flex; width:100%; height:21px; border-radius:4px; overflow:hidden; background:#f0f4f3; }.stacked-bar>span { display:flex; align-items:center; justify-content:center; min-width:0; color:white; font-size:10px; font-variant-numeric:tabular-nums; box-shadow:inset -1px 0 #ffffff80; }.stacked-bar>span:nth-child(3) { color:#566b75; }.bar-percent { color:#32634d; font-size:13px; font-weight:600; text-align:right; font-variant-numeric:tabular-nums; }.bar-percent small { font-size:10px; font-weight:400; margin-left:2px; }
footer { margin-top:auto; display:flex; justify-content:space-between; align-items:center; gap:12px; border-top:1px solid #edf1ee; padding:13px 24px; color:#6b8074; font-size:11px; line-height:1.6; min-height:44px; }.expand { border:0; color:#217556; background:transparent; cursor:pointer; font:inherit; white-space:nowrap; padding:0; }.chart-empty { min-height:218px; display:flex; align-items:center; justify-content:center; color:#7c8b85; font-size:13px; }button:focus-visible { outline:2px solid #167b68; outline-offset:2px; }
@media(min-width:1101px) and (max-width:1250px) { .status-layout { gap:12px; padding-left:16px; padding-right:16px; }.status-ring { width:140px; height:140px; }.ring-center { width:104px; height:104px; } }
@media(max-width:1100px) { .fleet-charts { grid-template-columns:1fr; }.status-layout { justify-content:flex-start; min-height:230px; gap:40px; }.status-breakdown { max-width:none; }.comparison-card .progress-rows { min-height:100px; } }
@media(max-width:560px) { .fleet-charts { gap:14px; }header { padding:20px 16px 14px; }.status-layout { gap:15px; padding:10px 16px 20px; }.status-ring { width:132px; height:132px; }.ring-center { width:98px; height:98px; }.ring-center strong { font-size:29px; }.status-breakdown button { padding:9px 4px; gap:6px; }.percentage { width:30px; }.scope { font-size:10px; }.progress-rows { padding:0 8px 12px; }.progress-row { grid-template-columns:minmax(100px,1fr) minmax(50px,.85fr) 44px; gap:8px; }.bar-name { font-size:11px; }.bar-legend { padding:0 16px 14px; gap:10px; }footer { padding:12px 16px; } }
@media(max-width:380px) { .status-ring { width:110px; height:110px; }.ring-center { width:80px; height:80px; }.ring-center strong { font-size:26px; }.ring-center span { font-size:11px; }.status-layout { gap:10px; }.status-breakdown { min-width:115px; }.status-name { font-size:11px; }.scope { white-space:normal; } }
</style>

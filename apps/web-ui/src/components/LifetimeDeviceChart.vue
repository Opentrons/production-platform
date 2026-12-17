<template>
  <section class="device-chart-card" :aria-label="c.measurementTrends">
    <header><div><span class="eyebrow">STAGE MEASUREMENTS</span><h3>{{ c.measurementTrends }}</h3></div><span class="sample-count">{{ trend.measuredStages }} / {{ trend.stages.length }} {{ c.measuredStages }}</span></header>
    <div class="metric-picker" role="group" :aria-label="c.chartMetric"><button v-for="item in metrics" :key="item.key" :aria-pressed="metric === item.key" :class="{ active: metric === item.key }" @click="metric = item.key">{{ item.label }}<small>{{ item.unit }}</small></button></div>
    <div v-if="!trend.hasData" class="plot-empty"><ChartNoAxesCombined :size="30" :stroke-width="1.3" /><strong>{{ c.noChartData }}</strong><span>{{ c.noChartDataHint }}</span></div>
    <div v-show="trend.hasData" ref="plot" class="trend-plot" role="img" :aria-label="`${device.sn} · ${metrics.find(item => item.key === metric)?.label}. ${c.chartTableHint}`"></div>
    <p v-if="trend.ambiguousStages" class="duplicate-notice">{{ c.duplicateMeasurements }}</p>
    <footer><Info :size="14" /><span>{{ metric === 'cycles' ? c.cyclesChartHint : c.measurementChartHint }} {{ c.chartTableHint }}</span></footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChartNoAxesCombined, Info } from '@lucide/vue'
import { init, use, type EChartsCoreOption, type EChartsType } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { useAppLocale } from '@/i18n'
import type { LifetimeDevice } from '@/scripts/api/lifetimeDashboard'
import { deviceTrend, type TrendMetric } from '@/scripts/modules/aging-validation/dashboardCharts'
import { lifetimeDashboardZh, lifetimeDashboardEn } from '@/i18n/locales/lifetimeDashboard'

use([BarChart, LineChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, SVGRenderer])
const props = defineProps<{ device: LifetimeDevice }>()
const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? lifetimeDashboardZh : lifetimeDashboardEn)
const metric = ref<TrendMetric>('cycles')
const plot = ref<HTMLElement>()
const trend = computed(() => deviceTrend(props.device, metric.value))
const metrics = computed(() => ([
  { key: 'cycles', label: c.value.stageCycles, unit: 'cycles' },
  { key: 'force', label: c.value.forceTrend, unit: 'N' },
  { key: 'jaw', label: c.value.jawTrend, unit: 'mm' },
  { key: 'cap', label: c.value.capTrend, unit: 'pF' },
] as Array<{ key: TrendMetric; label: string; unit: string }>))
const seriesNames = computed<Record<string, string>>(() => ({ cycles: c.value.actualCycles, planned_cycles: c.value.planCycles, input_force: c.value.inputForce, force: c.value.averageForce, jaw_avg: c.value.averageJaw, jaw_max: c.value.maxJaw, s0_air: 'S0 Air', s0_slot: 'S0 Slot', s1_air: 'S1 Air', s1_slot: 'S1 Slot' }))
let chart: EChartsType | undefined
let observer: ResizeObserver | undefined
let mounted = false
const shortStage = (value: string) => value.replace(/\s*(lifetime|\u5bff\u547d)\s*/ig, '').trim()
function render() {
  if (!mounted || !plot.value || !trend.value.hasData) return
  chart ||= init(plot.value, undefined, { renderer: 'svg' })
  const colors = ['#23876b', '#518cb3', '#ac864b', '#9473ac']
  const isCycles = metric.value === 'cycles'
  const unit = metrics.value.find(item => item.key === metric.value)?.unit || ''
  const option: EChartsCoreOption = {
    animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    animationDuration: 300, animationDurationUpdate: 250,
    textStyle: { fontFamily: 'inherit', color: '#526d61' },
    aria: { enabled: true },
    grid: { left: 62, right: 25, top: 64, bottom: 45, containLabel: false },
    legend: { top: 8, left: 16, right: 16, type: 'scroll', itemWidth: 14, itemHeight: 8, itemGap: 20, textStyle: { fontSize: 12, color: '#587164' } },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, backgroundColor: '#fff', borderColor: '#dce6e0', padding: 12, textStyle: { fontSize: 12, color: '#355044' }, axisPointer: { type: isCycles ? 'shadow' : 'line', lineStyle: { color: '#afc7ba', type: 'dashed' } }, valueFormatter: (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? `${value.toLocaleString(locale.value, { maximumFractionDigits: 3 })} ${unit}` : '—' },
    xAxis: { type: 'category', data: trend.value.stages, boundaryGap: isCycles, axisLine: { lineStyle: { color: '#dae5df' } }, axisTick: { show: false }, axisLabel: { color: '#668173', fontSize: 11, margin: 14, hideOverlap: true, formatter: shortStage } },
    yAxis: { type: 'value', name: unit, nameTextStyle: { color: '#728b7d', padding: [0, 0, 7, 0], align: 'right' }, scale: !isCycles, splitNumber: 4, axisLabel: { color: '#799184', fontSize: 10, formatter: (value: number) => Math.abs(value) >= 10000 ? `${value / 1000}k` : Number(value.toFixed(3)).toLocaleString(locale.value) }, splitLine: { lineStyle: { color: '#edf2ef', type: 'dashed' } }, axisLine: { show: false }, axisTick: { show: false } },
    series: trend.value.series.map((series, index) => ({
      name: seriesNames.value[series.key], type: isCycles ? 'bar' : 'line', data: series.values,
      ...(isCycles ? { barMaxWidth: 24, barGap: '25%', itemStyle: { color: index === 1 ? '#dce8e2' : colors[0], borderRadius: [4, 4, 0, 0], ...(index === 1 ? { borderColor: '#c0d5c8', borderWidth: 1, borderType: 'dashed' } : {}) } } : {
        connectNulls: false, smooth: false, symbol: 'circle', symbolSize: 7, showAllSymbol: true,
        lineStyle: { width: 2.5, color: colors[index], type: metric.value === 'force' && index === 0 ? 'dashed' : 'solid' }, itemStyle: { color: colors[index], borderColor: '#fff', borderWidth: 2 },
      }), emphasis: { focus: 'series' },
    })),
  }
  chart.setOption(option, { notMerge: true })
  chart.resize()
}
watch([trend, locale], async () => { await nextTick(); render() })
onMounted(() => {
  mounted = true
  render()
  observer = new ResizeObserver(() => { if (plot.value?.clientWidth && trend.value.hasData) chart?.resize() })
  if (plot.value) observer.observe(plot.value)
})
onBeforeUnmount(() => { mounted = false; observer?.disconnect(); chart?.dispose(); chart = undefined })
</script>

<style scoped>
.device-chart-card { background:#fff; border:1px solid #e1e9e6; border-radius:12px; margin-bottom:20px; overflow:hidden; min-width:0; }
header { display:flex; justify-content:space-between; align-items:center; gap:14px; padding:22px 24px 18px; }.eyebrow { color:#70887d; font-size:10px; letter-spacing:1.5px; }h3 { font-size:16px; color:#29483b; font-weight:650; margin:7px 0 0; }.sample-count { font-size:11px; color:#657e70; font-variant-numeric:tabular-nums; }
.metric-picker { display:flex; gap:5px; background:#f2f6f3; padding:5px; margin:0 24px 16px; border:1px solid #e5ede7; border-radius:8px; width:fit-content; max-width:calc(100% - 48px); flex-wrap:wrap; }.metric-picker button { display:flex; align-items:center; gap:6px; padding:8px 12px; border-radius:5px; border:1px solid transparent; background:transparent; color:#657e70; font:inherit; font-size:12px; cursor:pointer; }.metric-picker small { font-size:10px; color:#7a9184; }.metric-picker button.active { background:#fff; border-color:#dbe6de; box-shadow:0 1px 3px #34493b09; color:#226347; font-weight:600; }.metric-picker button:hover { color:#226347; }.metric-picker button:focus-visible { outline:2px solid #167b68; outline-offset:1px; }
.trend-plot { height:285px; width:100%; }.plot-empty { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:12px; height:285px; padding:20px; text-align:center; color:#8b9d92; box-sizing:border-box; }.plot-empty strong { font-size:14px; color:#627d6c; font-weight:500; }.plot-empty span { font-size:12px; line-height:1.7; }
.duplicate-notice { color:#936e31; background:#fff8e9; padding:10px 16px; margin:0 24px 14px; border-radius:5px; font-size:11px; line-height:1.7; }
footer { display:flex; align-items:flex-start; gap:7px; padding:14px 24px; border-top:1px solid #edf2ee; font-size:11px; color:#657e70; line-height:1.7; }footer svg { flex-shrink:0; margin-top:2px; }
@media(max-width:560px) { header { padding:20px 16px 16px; flex-wrap:wrap; }.metric-picker { margin-left:16px; margin-right:16px; max-width:calc(100% - 32px); gap:2px; }.metric-picker button { padding:8px; gap:4px; }.metric-picker small { font-size:9px; }footer { padding:12px 16px; } }
</style>

<template>
  <figure class="health-scan">
    <div ref="plot" class="health-scan-radar" role="img" :aria-label="label"></div>
    <ul class="health-scan-bars">
      <li v-for="item in items" :key="item.name">
        <span>{{ item.name }}</span>
        <i class="health-scan-track" aria-hidden="true">
          <b
            v-for="segment in 18"
            :key="segment"
            :class="{ 'is-on': segment <= filledSegments(item.value) }"
          ></b>
        </i>
        <em>{{ formatShare(item.value) }}</em>
      </li>
    </ul>
  </figure>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use, type EChartsType } from 'echarts/core'
import { RadarChart } from 'echarts/charts'
import { RadarComponent, TooltipComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'

use([RadarChart, RadarComponent, TooltipComponent, SVGRenderer])

const props = defineProps<{
  items: Array<{ name: string; axis?: string; value: number; color: string }>
  label: string
}>()

const plot = ref<HTMLElement>()
let chart: EChartsType | undefined
let observer: ResizeObserver | undefined
let mounted = false

function reduceMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function filledSegments(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 0
  return Math.max(1, Math.min(18, Math.round((value / 100) * 18)))
}

function formatShare(value: number): string {
  return `${Number.isFinite(value) ? value.toFixed(1) : '0.0'}%`
}

function render(): void {
  if (!mounted || !plot.value) return
  chart ||= init(plot.value, undefined, { renderer: 'svg' })
  const axes = props.items.length ? props.items : [{ name: props.label, value: 0, color: '#5ad0f0' }]
  const maxValue = Math.max(20, ...axes.map((item) => item.value), 0)
  chart.setOption({
    animation: !reduceMotion(),
    animationDuration: 480,
    tooltip: {
      renderMode: 'richText',
      confine: true,
      backgroundColor: 'rgba(8, 24, 38, 0.92)',
      borderColor: 'rgba(186, 236, 250, 0.28)',
      textStyle: { color: '#e7f7ff', fontSize: 12 },
    },
    radar: {
      center: ['50%', '52%'],
      radius: '62%',
      splitNumber: 4,
      axisName: { color: '#d7f4ff', fontSize: 10 },
      splitLine: { lineStyle: { color: 'rgba(90, 208, 240, 0.28)' } },
      splitArea: {
        areaStyle: {
          color: ['rgba(12, 42, 62, 0.15)', 'rgba(20, 78, 108, 0.18)'],
        },
      },
      axisLine: { lineStyle: { color: 'rgba(90, 208, 240, 0.35)' } },
      indicator: axes.map((item) => ({ name: item.axis || item.name, max: maxValue })),
    },
    series: [{
      type: 'radar',
      symbol: 'circle',
      symbolSize: 5,
      lineStyle: { color: '#5ad0f0', width: 2 },
      itemStyle: { color: '#9be7ff' },
      areaStyle: { color: 'rgba(90, 208, 240, 0.28)' },
      data: [{ value: axes.map((item) => item.value), name: props.label }],
    }],
  }, { notMerge: true })
  chart.resize()
}

watch(() => props.items, async () => {
  await nextTick()
  render()
}, { deep: true })

onMounted(() => {
  mounted = true
  render()
  observer = new ResizeObserver(() => {
    if (plot.value?.clientWidth) chart?.resize()
  })
  if (plot.value) observer.observe(plot.value)
})

onBeforeUnmount(() => {
  mounted = false
  observer?.disconnect()
  chart?.dispose()
  chart = undefined
})
</script>

<style scoped>
.health-scan {
  display: grid;
  grid-template-columns: minmax(132px, 0.9fr) minmax(0, 1.1fr);
  gap: 8px 10px;
  align-items: center;
  margin: 0;
  padding: 2px 0 0;
}

.health-scan-radar {
  width: 100%;
  height: 156px;
}

.health-scan-bars {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.health-scan-bars li {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr) 42px;
  gap: 6px;
  align-items: center;
}

.health-scan-bars span {
  color: #d7f4ff;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.health-scan-track {
  display: grid;
  grid-template-columns: repeat(18, minmax(0, 1fr));
  gap: 2px;
  height: 8px;
}

.health-scan-track b {
  border-radius: 1px;
  background: rgba(90, 208, 240, 0.12);
  box-shadow: inset 0 0 0 1px rgba(90, 208, 240, 0.16);
}

.health-scan-track b.is-on {
  background: linear-gradient(180deg, #9be7ff, #3ec4ea);
  box-shadow: 0 0 8px rgba(90, 208, 240, 0.45);
}

.health-scan-bars em {
  color: #e7f7ff;
  font-size: 11px;
  font-style: normal;
  font-variant-numeric: tabular-nums;
  text-align: right;
}

@media (max-width: 720px) {
  .health-scan {
    grid-template-columns: 1fr;
  }
}
</style>

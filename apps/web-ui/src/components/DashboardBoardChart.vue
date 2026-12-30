<template>
  <figure class="board-chart" :class="`is-${spec.kind}`">
    <div ref="plot" class="board-chart-plot" :style="plotStyle" role="img" :aria-label="label"></div>
    <figcaption v-if="legend.length" class="board-chart-legend" :class="{ 'is-side': spec.kind === 'lines' }">
      <span v-for="item in legend" :key="item.name">
        <i :style="{ background: item.color }"></i>
        <em>{{ item.name }}</em>
        <b>{{ item.value }}</b>
      </span>
    </figcaption>
  </figure>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use, type EChartsCoreOption, type EChartsType } from 'echarts/core'
import { BarChart, GaugeChart, LineChart, PieChart } from 'echarts/charts'
import { GraphicComponent, GridComponent, TooltipComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { type BoardChartSpec } from '@/scripts/dashboard/boardCharts'

use([BarChart, GaugeChart, LineChart, PieChart, GraphicComponent, GridComponent, TooltipComponent, SVGRenderer])

const props = defineProps<{
  spec: BoardChartSpec
  label: string
}>()

const plot = ref<HTMLElement>()
let chart: EChartsType | undefined
let observer: ResizeObserver | undefined
let mounted = false

const plotStyle = computed(() => {
  if (props.spec.kind === 'bars') {
    return { height: `${Math.max(96, props.spec.items.length * 20 + 12)}px` }
  }
  if (props.spec.kind === 'lines') return { height: '140px' }
  if (props.spec.kind === 'columns') return { height: '140px' }
  return undefined
})

const legend = computed(() => {
  if (props.spec.kind === 'donut') return props.spec.slices
  if (props.spec.kind === 'gauges') {
    return props.spec.items.map((item) => ({
      name: item.name,
      value: `${Math.round(item.value)}%`,
      color: item.color,
    }))
  }
  if (props.spec.kind === 'lines') {
    return props.spec.series.map((item) => ({
      name: item.name,
      value: `${item.share}%`,
      color: item.color,
    }))
  }
  return []
})

function reduceMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function tooltipStyle() {
  return {
    renderMode: 'richText' as const,
    confine: true,
    backgroundColor: 'rgba(8, 24, 38, 0.92)',
    borderColor: 'rgba(186, 236, 250, 0.28)',
    textStyle: { color: '#e7f7ff', fontSize: 12 },
  }
}

function donutOption(spec: Extract<BoardChartSpec, { kind: 'donut' }>): EChartsCoreOption {
  const total = spec.slices.reduce((sum, item) => sum + item.value, 0)
  const data = total > 0
    ? spec.slices.map((item) => ({
      name: item.name,
      value: item.value,
      itemStyle: { color: item.color },
    }))
    : [{ name: spec.center || '', value: 1, itemStyle: { color: 'rgba(111, 147, 164, 0.35)' }, tooltip: { show: false } }]

  return {
    animation: !reduceMotion(),
    animationDuration: 420,
    tooltip: { ...tooltipStyle(), trigger: 'item' },
    series: [{
      type: 'pie',
      radius: ['62%', '82%'],
      center: ['50%', '50%'],
      avoidLabelOverlap: true,
      label: { show: false },
      labelLine: { show: false },
      itemStyle: { borderColor: 'rgba(7, 19, 31, 0.55)', borderWidth: 2 },
      data,
    }],
    graphic: spec.center
      ? [{
        type: 'text',
        left: 'center',
        top: 'middle',
        style: {
          text: spec.center,
          fill: '#f3fbff',
          fontSize: 13,
          fontWeight: 700,
          fontFamily: 'inherit',
        },
      }]
      : [],
  }
}

function barsOption(spec: Extract<BoardChartSpec, { kind: 'bars' }>): EChartsCoreOption {
  return {
    animation: !reduceMotion(),
    animationDuration: 420,
    tooltip: { ...tooltipStyle(), trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 4, right: 36, top: 8, bottom: 4, containLabel: true },
    xAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: '#8fb6c7', fontSize: 10 },
      splitLine: { lineStyle: { color: 'rgba(122, 196, 220, 0.12)' } },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: spec.items.map((item) => item.name),
      axisLabel: { color: '#c7eaf6', fontSize: 11, width: 92, overflow: 'truncate' },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [{
      type: 'bar',
      barWidth: 10,
      showBackground: true,
      backgroundStyle: { color: 'rgba(111, 147, 164, 0.18)', borderRadius: [0, 6, 6, 0] },
      data: spec.items.map((item) => ({
        value: item.value,
        itemStyle: { color: item.color, borderRadius: [0, 6, 6, 0] },
      })),
      label: {
        show: true,
        position: 'right',
        color: '#e7f7ff',
        fontSize: 11,
      },
    }],
  }
}

function gaugesOption(spec: Extract<BoardChartSpec, { kind: 'gauges' }>): EChartsCoreOption {
  const count = Math.max(spec.items.length, 1)
  return {
    animation: !reduceMotion(),
    animationDuration: 420,
    series: spec.items.map((item, index) => ({
      type: 'gauge',
      center: [`${((index + 0.5) / count) * 100}%`, '58%'],
      radius: count > 1 ? '78%' : '88%',
      startAngle: 210,
      endAngle: -30,
      min: 0,
      max: 100,
      splitNumber: 4,
      axisLine: {
        lineStyle: {
          width: 8,
          color: [[1, 'rgba(111, 147, 164, 0.28)']],
        },
      },
      progress: {
        show: true,
        width: 8,
        itemStyle: { color: item.color },
      },
      pointer: { show: false },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: { show: false },
      title: {
        offsetCenter: [0, '72%'],
        color: '#8fb6c7',
        fontSize: 11,
      },
      detail: {
        valueAnimation: !reduceMotion(),
        offsetCenter: [0, '8%'],
        formatter: '{value}%',
        color: item.color,
        fontSize: 12,
        fontWeight: 700,
      },
      data: [{ value: Math.round(item.value), name: item.name }],
    })),
  }
}

function hexToRgba(hex: string, alpha: number): string {
  const raw = hex.replace('#', '')
  const value = raw.length === 3 ? raw.split('').map((part) => part + part).join('') : raw
  const red = Number.parseInt(value.slice(0, 2), 16)
  const green = Number.parseInt(value.slice(2, 4), 16)
  const blue = Number.parseInt(value.slice(4, 6), 16)
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`
}

function axisDateLabel(value: string): string {
  return value.length >= 10 ? value.slice(5) : value
}

function linesOption(spec: Extract<BoardChartSpec, { kind: 'lines' }>): EChartsCoreOption {
  return {
    animation: !reduceMotion(),
    animationDuration: 520,
    tooltip: {
      ...tooltipStyle(),
      trigger: 'axis',
      valueFormatter: (value: number) => `${value}%`,
    },
    grid: { left: 8, right: 10, top: 18, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: spec.labels,
      axisLabel: {
        color: '#8fb6c7',
        fontSize: 10,
        formatter: axisDateLabel,
        hideOverlap: true,
      },
      axisLine: { lineStyle: { color: 'rgba(122, 196, 220, 0.28)' } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { color: '#8fb6c7', fontSize: 10, formatter: '{value}' },
      splitLine: { lineStyle: { color: 'rgba(122, 196, 220, 0.14)' } },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: spec.series.map((item) => ({
      type: 'line',
      name: item.name,
      data: item.values,
      smooth: 0.28,
      symbol: 'circle',
      symbolSize: 5,
      showSymbol: false,
      lineStyle: {
        width: 2,
        color: item.color,
        shadowBlur: 8,
        shadowColor: hexToRgba(item.color, 0.45),
      },
      itemStyle: { color: item.color },
      areaStyle: {
        color: {
          type: 'linear',
          x: 0,
          y: 0,
          x2: 0,
          y2: 1,
          colorStops: [
            { offset: 0, color: hexToRgba(item.color, 0.28) },
            { offset: 1, color: hexToRgba(item.color, 0.02) },
          ],
        },
      },
    })),
  }
}

function columnsOption(spec: Extract<BoardChartSpec, { kind: 'columns' }>): EChartsCoreOption {
  return {
    animation: !reduceMotion(),
    animationDuration: 420,
    tooltip: { ...tooltipStyle(), trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 8, right: 8, top: 18, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: spec.items.map((item) => item.name),
      axisLabel: { color: '#c7eaf6', fontSize: 11, interval: 0, rotate: spec.items.length > 4 ? 18 : 0 },
      axisLine: { lineStyle: { color: 'rgba(122, 196, 220, 0.28)' } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: '#8fb6c7', fontSize: 10 },
      splitLine: { lineStyle: { color: 'rgba(122, 196, 220, 0.14)' } },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [{
      type: 'bar',
      barWidth: 18,
      data: spec.items.map((item) => ({
        value: item.value,
        itemStyle: {
          color: item.color,
          borderRadius: [6, 6, 0, 0],
        },
      })),
      label: {
        show: true,
        position: 'top',
        color: '#e7f7ff',
        fontSize: 11,
      },
    }],
  }
}

function optionFor(spec: BoardChartSpec): EChartsCoreOption {
  if (spec.kind === 'donut') return donutOption(spec)
  if (spec.kind === 'bars') return barsOption(spec)
  if (spec.kind === 'columns') return columnsOption(spec)
  if (spec.kind === 'lines') return linesOption(spec)
  return gaugesOption(spec)
}

function render(): void {
  if (!mounted || !plot.value) return
  chart ||= init(plot.value, undefined, { renderer: 'svg' })
  chart.setOption(optionFor(props.spec), { notMerge: true })
  chart.resize()
}

watch(() => props.spec, async () => {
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
.board-chart {
  margin: 0;
  min-width: 0;
}

.board-chart.is-lines {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px 12px;
  align-items: center;
}

.board-chart-plot {
  width: 100%;
  height: 112px;
}

.board-chart.is-gauges .board-chart-plot {
  height: 92px;
}

.board-chart.is-bars .board-chart-plot {
  height: 112px;
}

.board-chart.is-lines .board-chart-plot,
.board-chart.is-columns .board-chart-plot {
  height: 140px;
}

.board-chart-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-top: 4px;
}

.board-chart-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #9ec4d4;
  font-size: 11px;
}

.board-chart-legend i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  box-shadow: 0 0 8px currentColor;
}

.board-chart-legend em {
  font-style: normal;
}

.board-chart-legend b {
  color: #e7f7ff;
  font-variant-numeric: tabular-nums;
}

.board-chart-legend.is-side {
  display: grid;
  align-content: center;
  gap: 8px;
  margin-top: 0;
  min-width: 92px;
}

.board-chart-legend.is-side i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
}

@media (max-width: 720px) {
  .board-chart.is-lines {
    grid-template-columns: 1fr;
  }

  .board-chart-legend.is-side {
    grid-template-columns: repeat(auto-fit, minmax(92px, 1fr));
  }
}
</style>

<template>
  <div ref="element" class="pmi-chart" role="img" :aria-label="title" />
</template>
<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import type { ECharts } from "echarts";
import type { PmiTrend } from "@/scripts/api/ot3Pmi";
const props = defineProps<{
  data: PmiTrend;
  title: string;
  segmented?: boolean;
  lowLabel: string;
  highLabel: string;
}>();
const emit = defineEmits<{
  select: [
    mode: import("@/scripts/api/ot3Pmi").PmiMode,
    point: import("@/scripts/api/ot3Pmi").PmiTrendPoint,
  ];
}>();
const element = ref<HTMLElement>();
let chart: ECharts | undefined;
let observer: ResizeObserver | undefined;
let disposed = false;
function draw() {
  chart?.setOption(
    {
      tooltip: { trigger: "axis" },
      legend: { type: "scroll", top: 0, textStyle: { fontSize: 11 } },
      grid: { top: 65, bottom: 48, left: 64, right: 24 },
      xAxis: {
        type: "value",
        name: props.segmented ? "" : "Cycle",
        min: props.segmented ? 1 : undefined,
        max: props.segmented ? 5 : undefined,
        minInterval: 1,
      },
      yAxis: { type: "value", name: "mm", scale: true },
      dataZoom: props.segmented ? [] : [{ type: "inside" }],
      series: props.data.series.flatMap((series) =>
        ["X", "Y", "Z"].map((axis, index) => ({
          name: `${series.mode === "low_throughput" ? props.lowLabel : props.highLabel} · ${axis}`,
          type: "line",
          showSymbol: !!props.segmented,
          connectNulls: false,
          markLine:
            !props.segmented && series.thresholds?.[index] != null
              ? {
                  symbol: ["none", "none"],
                  silent: true,
                  lineStyle: { type: "dashed", opacity: 0.5 },
                  data: [
                    { yAxis: series.thresholds[index] },
                    { yAxis: -series.thresholds[index]! },
                  ],
                }
              : undefined,
          data: props.segmented
            ? series.segments.map((p) => [p.segment, p.values[index]])
            : series.points.map((p) => [p.cycle, p.values[index]]),
        })),
      ),
    },
    true,
  );
}
onMounted(async () => {
  const echarts = await import("echarts");
  if (disposed || !element.value) return;
  chart = echarts.init(element.value);
  chart.on("click", (event: any) => {
    if (props.segmented || event.componentType !== "series") return;
    const series = props.data.series[Math.floor(event.seriesIndex / 3)];
    const point = series?.points[event.dataIndex];
    if (point) emit("select", series.mode, point);
  });
  observer = new ResizeObserver(() => chart?.resize());
  observer.observe(element.value);
  draw();
});
watch(
  () => [props.data, props.segmented, props.lowLabel, props.highLabel],
  draw,
  { deep: true },
);
onUnmounted(() => {
  disposed = true;
  observer?.disconnect();
  chart?.dispose();
});
</script>
<style scoped>
.pmi-chart {
  width: 100%;
  height: 330px;
  min-width: 0;
}
</style>

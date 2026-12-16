<template>
  <section class="fleet-charts">
    <article>
      <h3>{{ c.cycleComparison }}</h3>
      <div
        ref="totalsElement"
        class="chart"
        role="img"
        :aria-label="c.cycleComparison"
      />
    </article>
    <article>
      <h3>{{ c.deviationComparison }}</h3>
      <div
        ref="deviationElement"
        class="chart"
        role="img"
        :aria-label="c.deviationComparison"
      />
    </article>
  </section>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import type { ECharts } from "echarts";
import type { PmiDevice } from "@/scripts/api/ot3Pmi";
import { useAppLocale } from "@/i18n";
import { ot3PmiEn, ot3PmiZh } from "@/i18n/locales/ot3Pmi";
const props = defineProps<{ devices: PmiDevice[] }>();
const { locale } = useAppLocale();
const c = computed(() => (locale.value === "zh-CN" ? ot3PmiZh : ot3PmiEn));
const totalsElement = ref<HTMLElement>();
const deviationElement = ref<HTMLElement>();
let totals: ECharts | undefined;
let deviation: ECharts | undefined;
let observer: ResizeObserver | undefined;
let disposed = false;
function draw() {
  const names = props.devices.map((d) => d.name);
  const common = {
    tooltip: { trigger: "axis" },
    legend: { top: 0 },
    grid: { top: 50, left: 65, right: 65, bottom: 35 },
    xAxis: { type: "category", data: names },
  };
  totals?.setOption(
    {
      ...common,
      yAxis: [
        { type: "value", name: "Cycles" },
        { type: "value", name: "h" },
      ],
      series: [
        {
          name: c.value.cycles,
          type: "bar",
          data: props.devices.map((d) => d.cycles),
          itemStyle: { color: "#3a8d70" },
        },
        {
          name: c.value.hours,
          type: "line",
          yAxisIndex: 1,
          data: props.devices.map((d) => d.hours),
          itemStyle: { color: "#4d8eb1" },
        },
      ],
    },
    true,
  );
  deviation?.setOption(
    {
      ...common,
      yAxis: { type: "value", name: "mm", scale: true },
      series: ["X", "Y", "Z"].map((axis, index) => ({
        name: axis,
        type: "bar",
        data: props.devices.map((device) => {
          const values = device.runs
            .map((r) => r.mean[index])
            .filter((n): n is number => n != null);
          return values.length
            ? values.reduce((a, b) => a + b, 0) / values.length
            : null;
        }),
      })),
    },
    true,
  );
}
onMounted(async () => {
  const echarts = await import("echarts");
  if (disposed || !totalsElement.value || !deviationElement.value) return;
  totals = echarts.init(totalsElement.value);
  deviation = echarts.init(deviationElement.value);
  observer = new ResizeObserver(() => {
    totals?.resize();
    deviation?.resize();
  });
  observer.observe(totalsElement.value);
  observer.observe(deviationElement.value);
  draw();
});
watch(() => [props.devices, locale.value], draw, { deep: true });
onUnmounted(() => {
  disposed = true;
  observer?.disconnect();
  totals?.dispose();
  deviation?.dispose();
});
</script>
<style scoped>
.fleet-charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
article {
  min-width: 0;
  padding: 18px;
  background: #fff;
  border: 1px solid #dce7e1;
  border-radius: 10px;
}
h3 {
  margin: 0 0 14px;
  font-size: 14px;
  color: #284a39;
}
.chart {
  width: 100%;
  height: 270px;
}
@media (max-width: 850px) {
  .fleet-charts {
    grid-template-columns: 1fr;
  }
}
</style>

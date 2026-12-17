<template>
  <Ot3PmiWorkspaceShell
    active="overview"
    :source="data?.spreadsheet_id || source"
  >
    <div class="pmi-overview">
      <section class="source-card">
        <div>
          <h3>{{ c.source }}</h3>
          <a
            v-if="data"
            :href="data.url"
            target="_blank"
            rel="noopener noreferrer"
            >{{ data.title }} ↗</a
          >
          <p v-if="data">{{ c.fetched }} {{ date(data.fetched_at) }}</p>
        </div>
        <div class="actions">
          <span v-if="data" class="badge" :class="{ warning: data.stale }">{{
            data.cache?.refreshing
              ? c.refreshing
              : data.stale
                ? c.stale
                : c.cached
          }}</span>
          <el-switch v-model="auto" :active-text="c.auto" />
          <el-button
            @click="sourceOpen = !sourceOpen"
            :aria-expanded="sourceOpen"
            >{{ c.configure }}</el-button
          >
          <el-button type="primary" :loading="loading" @click="load(true)">{{
            c.sync
          }}</el-button>
        </div>
        <form
          v-if="sourceOpen || (!data && !loading)"
          class="source-form"
          @submit.prevent="load()"
        >
          <el-input
            v-model="source"
            :aria-label="c.source"
            placeholder="https://docs.google.com/spreadsheets/d/.../edit"
            :disabled="loading"
          />
          <el-button native-type="submit" :loading="loading">{{
            c.load
          }}</el-button>
          <WorkspaceSourceDefault kind="ot3_pmi" :source="source" />
        </form>
      </section>
      <div v-if="error" class="notice" role="alert">
        {{ error }}
        <el-button link @click="load(true)">{{ c.retry }}</el-button>
      </div>
      <p v-if="loading && !data" role="status">{{ c.loading }}</p>
      <template v-if="data">
        <section class="metrics">
          <article>
            <span>{{ c.device }}</span><strong>{{
              data.summary.devices
            }}</strong
            ><small>{{ c.runningCount }} {{ data.summary.running }}</small>
          </article>
          <article>
            <span>{{ c.tasks }}</span><strong
              >{{ data.summary.completed_tasks }}
              <small>/ {{ data.summary.total_tasks }}</small></strong
            >
          </article>
          <article>
            <span>{{ c.cycles }}</span><strong>{{
              fmt(data.summary.cycles)
            }}</strong>
          </article>
          <article>
            <span>{{ c.hours }}</span><strong>{{
              fmt(data.summary.hours)
            }}</strong
            ><small>{{ c.stalls }} {{ fmt(data.summary.stalls) }}</small>
          </article>
        </section>
        <p class="hint">{{ c.totalHint }}</p>
        <Ot3PmiFleetCharts :devices="data.devices" />
        <section class="table-card">
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{{ c.device }}</th>
                  <th>{{ c.phase }} / {{ c.mode }}</th>
                  <th>{{ c.progress }}</th>
                  <th>{{ c.cycles }}</th>
                  <th>{{ c.hours }}</th>
                  <th>{{ c.result }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="device in data.devices"
                  :key="device.sheet_id"
                  :class="{ selected: device.sheet_id === selectedId }"
                >
                  <td>
                    <button
                      class="device-link"
                      @click="selectDevice(device.sheet_id)"
                    >
                      {{ device.name }}</button><span
                      class="status"
                      :class="device.status"
                      >{{ status(device.status) }}</span
                    >
                  </td>
                  <td>
                    {{ device.current_stage || "—"
                    }}<small>{{
                      device.current_mode ? mode(device.current_mode) : "—"
                    }}</small>
                  </td>
                  <td>
                    <strong>{{ device.percent }}%</strong
                    ><small
                      >{{ device.completed_tasks }} /
                      {{ device.total_tasks }}</small
                    ><progress
                      :value="device.completed_tasks"
                      :max="device.total_tasks"
                    />
                  </td>
                  <td>{{ fmt(device.cycles) }}</td>
                  <td>{{ fmt(device.hours) }}</td>
                  <td>
                    <span
                      class="status"
                      :class="device.precision?.toLowerCase()"
                      >{{ device.precision || c.missing }}</span><small
                      >{{ c.coverage }} {{ device.measured_tasks }}/8</small
                    >
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
        <section class="table-card">
          <h3>{{ c.stages }}</h3>
          <div class="table-scroll">
            <table class="matrix">
              <thead>
                <tr>
                  <th>{{ c.device }}</th>
                  <th v-for="stage in data.stages" :key="stage">{{ stage }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="device in data.devices" :key="device.sheet_id">
                  <th>
                    <button
                      class="device-link"
                      @click="selectDevice(device.sheet_id)"
                    >
                      {{ device.name }}
                    </button>
                  </th>
                  <td v-for="stage in data.stages" :key="stage">
                    <div
                      v-for="runMode in data.modes"
                      :key="runMode"
                      class="matrix-mode"
                    >
                      <span>{{ mode(runMode) }}</span><span
                        class="status"
                        :class="runFor(device, stage, runMode)?.status"
                        >{{
                          status(
                            runFor(device, stage, runMode)?.status || "unknown",
                          )
                        }}</span
                      >
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
        <section v-if="selected" ref="detailElement" class="table-card detail">
          <header>
            <h3>{{ selected.name }} · {{ c.detail }}</h3>
            <a :href="selected.url" target="_blank" rel="noopener noreferrer"
              >{{ c.open }} ↗</a
            >
          </header>
          <p class="hint">{{ c.precisionHint }}</p>
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{{ c.phase }}</th>
                  <th>{{ c.mode }}</th>
                  <th>{{ c.stages }}</th>
                  <th>Cycles</th>
                  <th>{{ c.hours }}</th>
                  <th>Stalls</th>
                  <th>{{ c.sourceSheet }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="run in selected.runs"
                  :key="`${run.stage}-${run.mode}`"
                >
                  <td>{{ run.stage }}</td>
                  <td>{{ mode(run.mode) }}</td>
                  <td>
                    <span class="status" :class="run.status">{{
                      status(run.status)
                    }}</span>
                  </td>
                  <td>{{ fmt(run.cycles) }}</td>
                  <td>{{ fmt(run.hours) }}</td>
                  <td>{{ fmt(run.stalls) }}</td>
                  <td>
                    <a
                      v-if="run.source_sheet_id != null"
                      :href="rawUrl(run.source_sheet_id)"
                      target="_blank"
                      rel="noopener noreferrer"
                      >{{ run.source_sheet }} ↗</a
                    ><span v-else>{{ run.source_sheet || "—" }}</span
                    ><small v-if="!run.has_data">{{ c.missing }}</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{{ c.phase }} / {{ c.mode }}</th>
                  <th>{{ c.mean }} X/Y/Z (mm)</th>
                  <th>{{ c.maxAbs }} X/Y/Z (mm)</th>
                  <th>{{ c.stddev }} X/Y/Z (mm)</th>
                  <th>{{ c.threshold }} XY/Z (mm)</th>
                  <th>{{ c.result }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="run in selected.runs"
                  :key="`${run.stage}-${run.mode}`"
                >
                  <td>
                    {{ run.stage }}<small>{{ mode(run.mode) }}</small>
                  </td>
                  <td>{{ vector(run.mean) }}</td>
                  <td>{{ vector(run.max_abs) }}</td>
                  <td>{{ vector(run.stddev) }}</td>
                  <td>
                    {{ fmt(run.xy_threshold) }} / {{ fmt(run.z_threshold) }}
                  </td>
                  <td>{{ run.precision || c.missing }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="chart-tools">
            <el-select v-model="chartStage" :aria-label="c.phase"
              ><el-option
                v-for="stage in data.stages"
                :key="stage"
                :value="stage"
                :label="stage" /></el-select
            ><el-button :loading="trendLoading" @click="loadTrend">{{
              c.loadCurves
            }}</el-button>
          </div>
          <p v-if="trendError" role="alert" class="notice">{{ trendError }}</p>
          <template v-if="trend"
            ><p class="hint">{{ c.curveHint }}</p>
            <p v-for="series in trend.series" :key="series.mode" class="hint">
              {{ mode(series.mode) }} ·
              {{ series.count ? `${fmt(series.count)} Cycles` : c.missing }}
            </p>
            <h3>{{ c.curves }}</h3>
            <Ot3PmiTrendChart
              :data="trend"
              :title="c.curves"
              @select="selectPoint"
              :low-label="c.low"
              :high-label="c.high"
            />
            <p class="hint">{{ o.samples }} · {{ o.selectPoint }}</p>
            <a
              v-if="selectedPoint"
              :href="pointUrl(selectedPoint.mode, selectedPoint.point.row)"
              target="_blank"
              rel="noopener noreferrer"
              >{{ o.rawRow }} · {{ mode(selectedPoint.mode) }} · Cycle
              {{ selectedPoint.point.cycle }} · X/Y/Z
              {{ selectedPoint.point.values.join(" / ") }}</a
            >
            <details
              v-for="series in trend.series"
              :key="`anomalies-${series.mode}`"
            >
              <summary>
                {{ mode(series.mode) }} · {{ o.anomalies }}
                {{ series.anomaly_count || 0 }}
              </summary>
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Cycle</th>
                      <th>X / Y / Z (mm)</th>
                      <th>Stalls</th>
                      <th>{{ o.rawRow }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="p in series.anomalies" :key="p.row">
                      <td>{{ p.cycle }}</td>
                      <td>{{ p.values.join(" / ") }}</td>
                      <td>{{ p.stalls ?? "—" }}</td>
                      <td>
                        <a
                          :href="pointUrl(series.mode, p.row)"
                          target="_blank"
                          rel="noopener noreferrer"
                          >{{ p.row }} ↗</a
                        >
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </details>
            <h3>{{ c.drift }}</h3>
            <Ot3PmiTrendChart
              :data="trend"
              :title="c.drift"
              segmented
              :low-label="c.low"
              :high-label="c.high"
            />
          </template>
        </section>
        <details v-if="warnings.length" class="notice">
          <summary>{{ warnings.length }} {{ c.dataWarnings }}</summary>
          <ul>
            <li v-for="warning in warnings" :key="warning">{{ warning }}</li>
          </ul>
        </details>
      </template>
    </div>
  </Ot3PmiWorkspaceShell>
</template>
<script setup lang="ts">
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
import WorkspaceSourceDefault from "@/components/WorkspaceSourceDefault.vue";
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  pmiApi,
  type PmiDevice,
  type PmiMode,
  type PmiTrend,
  type PmiTrendPoint,
} from "@/scripts/api/ot3Pmi";
import { usePmiSource } from "@/scripts/modules/ot3-pmi/usePmiSource";
import Ot3PmiWorkspaceShell from "./Ot3PmiWorkspaceShell.vue";
import Ot3PmiTrendChart from "@/components/Ot3PmiTrendChart.vue";
import Ot3PmiFleetCharts from "@/components/Ot3PmiFleetCharts.vue";
const { source, data, loading, error, auto, load, c, locale } = usePmiSource();
const route = useRoute();
const sourceOpen = ref(false);
const o = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const selectedPoint = ref<{ mode: PmiMode; point: PmiTrendPoint }>();
function pointUrl(mode: string, row: number) {
  const id = selected.value?.runs.find(
    (r) => r.mode === mode && r.stage === chartStage.value,
  )?.source_sheet_id;
  return id == null ? "" : `${rawUrl(id)}&range=A${row}:N${row}`;
}
function selectPoint(mode: PmiMode, point: PmiTrendPoint) {
  selectedPoint.value = { mode, point };
}
const selectedId = ref<number | null>(null);
const selected = computed(() =>
  data.value?.devices.find((d) => d.sheet_id === selectedId.value),
);
const detailElement = ref<HTMLElement>();
const chartStage = ref("1/4 Lifetime");
const trend = ref<PmiTrend | null>(null);
const trendLoading = ref(false);
const trendError = ref("");
let requestVersion = 0;
const warnings = computed(() => [
  ...(data.value?.warnings || []),
  ...(data.value?.devices.flatMap((d) =>
    d.warnings.map((w) => `${d.name}: ${w}`),
  ) || []),
]);
watch(
  [data, () => route.query.device],
  ([report, id]) => {
    if (!report) return;
    const direct = report.devices.find((d) => String(d.sheet_id) === id);
    selectedId.value =
      direct?.sheet_id ??
      report.devices.find((d) => d.sheet_id === selectedId.value)?.sheet_id ??
      report.devices[0]?.sheet_id ??
      null;
  },
  { immediate: true },
);
watch([selected, chartStage], () => {
  requestVersion++;
  trend.value = null;
  selectedPoint.value = undefined;
  trendError.value = "";
  trendLoading.value = false;
});
function fmt(n: number | null | undefined) {
  return n == null
    ? "—"
    : n.toLocaleString(locale.value, { maximumFractionDigits: 6 });
}
function vector(values: (number | null)[]) {
  return values.map(fmt).join(" / ");
}
function date(value: string) {
  return new Date(value).toLocaleString(locale.value, {
    timeZone: "Asia/Shanghai",
    hour12: false,
  });
}
function mode(value: PmiMode) {
  return value === "low_throughput" ? c.value.low : c.value.high;
}
function status(value: string) {
  return (
    c.value.statuses[value as keyof typeof c.value.statuses] || c.value.unknown
  );
}
function runFor(device: PmiDevice, stage: string, value: PmiMode) {
  return device.runs.find((r) => r.stage === stage && r.mode === value);
}
function rawUrl(id: number) {
  return `https://docs.google.com/spreadsheets/d/${data.value?.spreadsheet_id}/edit#gid=${id}`;
}
function selectDevice(id: number) {
  selectedId.value = id;
  void nextTick(() =>
    detailElement.value?.scrollIntoView({ behavior: "smooth", block: "start" }),
  );
}
async function loadTrend() {
  if (!selected.value || !data.value) return;
  const version = ++requestVersion;
  selectedPoint.value = undefined;
  trendLoading.value = true;
  trendError.value = "";
  try {
    const response = await pmiApi.trend(
      data.value.spreadsheet_id,
      selected.value.sheet_id,
      chartStage.value,
    );
    if (version === requestVersion) trend.value = response.data;
  } catch (exception: any) {
    if (version === requestVersion)
      trendError.value = exception?.response?.data?.detail || c.value.failed;
  } finally {
    if (version === requestVersion) trendLoading.value = false;
  }
}
onUnmounted(() => {
  requestVersion++;
});
</script>
<style scoped>
.pmi-overview {
  display: grid;
  gap: 18px;
  font-size: 13px;
  color: #365848;
}
h3 {
  margin: 0 0 10px;
  font-size: 15px;
  color: #284a39;
}
a {
  color: #177b68;
  text-decoration: none;
  overflow-wrap: anywhere;
}
a:hover {
  text-decoration: underline;
}
.source-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px;
  background: #fff;
  border: 1px solid #dce7e1;
  border-radius: 10px;
}
.source-card p {
  margin: 6px 0 0;
  font-size: 12px;
  color: #76877e;
}
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.source-form {
  display: flex;
  flex-basis: 100%;
  gap: 10px;
}
.badge,
.status {
  display: inline-block;
  padding: 4px 8px;
  border-radius: 5px;
  background: #edf2ef;
  color: #61786d;
  font-size: 12px;
}
.warning,
.notice {
  color: #805017;
  background: #fff4df;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metrics article {
  display: grid;
  gap: 8px;
  background: #fff;
  border: 1px solid #dce7e1;
  padding: 18px;
  border-radius: 10px;
}
.metrics strong {
  font-size: 28px;
  color: #284a39;
  font-variant-numeric: tabular-nums;
}
.metrics small {
  color: #708579;
  font-size: 12px;
}
.hint {
  margin: 0;
  font-size: 12px;
  color: #6a8174;
  line-height: 1.7;
}
.table-card {
  min-width: 0;
  border: 1px solid #dce7e1;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}
.table-card > h3,
.detail > header,
.detail > .hint {
  margin: 0;
  padding: 16px 20px;
}
.table-scroll {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  white-space: nowrap;
  text-align: left;
}
th,
td {
  padding: 13px 16px;
  border-bottom: 1px solid #edf2ef;
  font-variant-numeric: tabular-nums;
}
th {
  background: #f6f9f7;
  color: #6b8176;
  font-weight: 500;
  font-size: 12px;
}
td small {
  display: block;
  color: #7d9085;
  margin-top: 5px;
}
tr.selected {
  background: #f1f8f4;
}
.device-link {
  border: 0;
  background: none;
  color: #177b68;
  cursor: pointer;
  padding: 0;
  font: inherit;
  font-weight: 600;
  margin-right: 10px;
}
.running {
  background: #eaf4fb;
  color: #2e7eaf;
}
.completed,
.pass {
  background: #e6f4ec;
  color: #287855;
}
.failed,
.fail {
  background: #fcece7;
  color: #af5544;
}
progress {
  display: block;
  width: 100%;
  max-width: 120px;
  height: 5px;
  margin-top: 6px;
  accent-color: #23876b;
}
.matrix-mode {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 15px;
  margin: 5px 0;
  font-size: 12px;
}
.detail {
  scroll-margin-top: 20px;
}
.detail header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.detail header h3 {
  margin: 0;
}
.chart-tools {
  display: flex;
  gap: 12px;
  padding: 20px;
}
.chart-tools .el-select {
  width: 180px;
}
.detail > h3 {
  padding-bottom: 8px;
}
.detail > p {
  padding: 4px 20px;
}
.notice {
  padding: 12px 16px;
  border-radius: 6px;
  overflow-wrap: anywhere;
}
@media (max-width: 700px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .actions {
    gap: 8px;
  }
  .source-card {
    padding: 14px;
  }
  .source-form {
    flex-direction: column;
  }
  .detail header {
    flex-wrap: wrap;
  }
}
</style>

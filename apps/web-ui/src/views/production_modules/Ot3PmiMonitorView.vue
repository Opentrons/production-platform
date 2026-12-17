<template>
  <Ot3PmiWorkspaceShell
    active="monitor"
    :source="data?.spreadsheet_id || source"
  >
    <section class="monitor-panel">
      <header>
        <div>
          <h3>{{ c.monitor }}</h3>
          <p>{{ c.polling }}</p>
        </div>
        <el-button :aria-expanded="settings" @click="settings = !settings">{{
          c.settings
        }}</el-button>
      </header>
      <div v-if="settings" class="settings">
        <form @submit.prevent="addMachine">
          <label
            >{{ c.ip }}<el-input v-model="newIp" placeholder="192.168.6.244"
          /></label>
          <label
            >{{ c.name }}<el-input v-model="newName" placeholder="RL1"
          /></label>
          <label
            >{{ c.report
            }}<el-select v-model="newReport" clearable :aria-label="c.report"
              ><el-option
                v-for="device in data?.devices || []"
                :key="device.sheet_id"
                :value="device.name"
                :label="device.name" /></el-select
          ></label>
          <el-button native-type="submit" :loading="saving" :disabled="!data">{{
            c.save
          }}</el-button>
        </form>
        <form
          v-for="machine in shownMachines"
          :key="machine.ip"
          @submit.prevent="saveMachine(machine)"
        >
          <code>{{ machine.ip }}</code><label
            >{{ c.name
            }}<el-input v-model="names[machine.ip]" :placeholder="machine.name"
          /></label>
          <label
            >{{ c.report
            }}<el-select
              v-model="links[machine.ip]"
              clearable
              :aria-label="c.report"
              ><el-option
                v-for="device in data?.devices || []"
                :key="device.sheet_id"
                :value="device.name"
                :label="device.name" /></el-select
          ></label>
          <el-button native-type="submit" :disabled="saving || !data">{{
            c.save
          }}</el-button><el-button
            :disabled="saving"
            @click="toggle(machine)"
            >{{ machine.enabled ? c.pause : c.enable }}</el-button
          ><el-button
            link
            type="danger"
            :disabled="saving"
            @click="remove(machine)"
            >{{ c.remove }}</el-button
          >
        </form>
      </div>
      <p v-if="error || sourceError" class="notice" role="alert">
        {{ error || sourceError }}
      </p>
      <p class="hint">{{ c.completionHint }}</p>
      <p class="hint">{{ c.fixedDurationHint }}</p>
      <p v-if="!shownMachines.length">{{ loading ? c.loading : c.empty }}</p>
      <article
        v-for="machine in shownMachines"
        :key="machine.ip"
        class="machine-card"
      >
        <div class="machine-heading">
          <h3>{{ machine.name }}</h3>
          <code>{{ machine.ip }}</code><span
            >{{ c.report }} · {{ machine.report_sheet || c.unknown }}</span
          ><RouterLink
            v-if="reportDevice(machine)"
            :to="{
              name: 'Ot3PmiOverview',
              query: {
                source: machine.spreadsheet_id,
                device: String(reportDevice(machine)!.sheet_id),
              },
            }"
            >{{ c.open }} ↗</RouterLink
          >
        </div>
        <p v-if="machine.association_conflict" class="notice">
          {{ c.linkConflict }}
        </p>
        <section
          v-for="channel in machine.channels"
          :key="channel.mode"
          class="channel"
        >
          <div class="channel-heading">
            <strong>{{ mode(channel.mode) }}</strong><span>{{
              channel.phase || c.unknown
            }}</span
            ><span class="badge" :class="channelStatus(channel)">{{
              status(channelStatus(channel))
            }}</span>
          </div>
          <code class="path">{{ channel.log_path }}</code>
          <div
            v-if="!channel.phase && channel.session_id && data"
            class="bind-stage"
          >
            <el-select
              v-model="phases[`${machine.ip}:${channel.mode}`]"
              :placeholder="c.phase"
              :aria-label="c.phase"
              ><el-option
                v-for="stage in data.stages"
                :key="stage"
                :value="stage"
                :label="stage"
            /></el-select>
            <el-button
              :disabled="saving || !phases[`${machine.ip}:${channel.mode}`]"
              @click="bindStage(machine, channel)"
              >{{ c.bind }}</el-button
            >
            <small>{{ c.bindHint }}</small>
          </div>
          <div class="progress-summary">
            <div>
              <small>{{ c.current }}</small><strong>{{
                fmt(channel.current_cycle)
              }}</strong>
              / {{ fmt(channel.target_cycles) }} Cycles
            </div>
            <b>{{ channel.percent == null ? "—" : `${channel.percent}%` }}</b>
          </div>
          <progress
            v-if="channel.percent != null"
            :value="channel.percent"
            max="100"
            :aria-label="c.current"
          />
          <div class="timing">
            <span v-if="channel.started_at">{{ c.runStarted }} · {{ date(channel.started_at) }}</span>
            <span>{{ c.updated }} · {{ date(channel.updated_at) }}</span
            ><span>{{ c.sampled }} · {{ date(channel.sampled_at) }}</span
            ><span>{{ c.lastLog }} · {{ date(channel.log_modified_at) }}</span>
          </div>
          <p
            v-if="
              channel.remaining_seconds != null &&
              (channelStatus(channel) === 'running' || (channelStatus(channel) === 'offline' && ['running', 'offline'].includes(channel.status) && !channel.finished_at))
            "
            class="hint"
          >
            {{ c.remaining }}
            {{ (channel.remaining_seconds / 86400).toFixed(2) }} {{ c.days }} ·
            {{ c.estimatedEnd }} {{ date(channel.estimated_end) }}
            · {{ estimateSource(channel) }}
            <template v-if="channelStatus(channel) === 'offline'"> · {{ c.offlineEstimate }}</template>
          </p>
          <p v-else class="hint">{{ c.noTimingEstimate }}</p>
          <p v-if="channel.error" class="notice">{{ channel.error }}</p>
          <RouterLink
            :to="{
              name: 'Ot3PmiUpload',
              query: {
                source: machine.spreadsheet_id,
                device: String(
                  data?.devices.find((d) => d.name === machine.report_sheet)
                    ?.sheet_id ?? '',
                ),
                ip: machine.ip,
                mode: channel.mode,
                stage: channel.phase || undefined,
              },
            }"
            >{{ o.upload }}</RouterLink
          >
          <details>
            <summary>{{ c.history }}</summary>
            <svg
              v-if="channel.history.length > 1 && channel.target_cycles"
              viewBox="0 0 600 130"
              role="img"
              :aria-label="c.history"
            >
              <path d="M 12 10 V 112 H 588" fill="none" stroke="#ccdcd3" />
              <polyline
                :points="points(channel)"
                fill="none"
                stroke="#23876b"
                stroke-width="2"
              />
            </svg>
            <p v-else class="hint">{{ c.noEstimate }}</p>
          </details>
          <details>
            <summary>{{ c.logs }}</summary>
            <pre>{{ channel.recent_logs.join("\n") || "—" }}</pre>
          </details>
        </section>
      </article>
    </section>
  </Ot3PmiWorkspaceShell>
</template>
<script setup lang="ts">
import { LIVE_SAMPLE_TTL, LIVE_PROGRESS_TTL } from "@/scripts/modules/aging-validation/liveModel";
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
import { computed, onMounted, onUnmounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { ElMessageBox } from "element-plus";
import {
  pmiApi,
  type PmiMachine,
  type PmiChannel,
  type PmiMode,
} from "@/scripts/api/ot3Pmi";
import { usePmiSource } from "@/scripts/modules/ot3-pmi/usePmiSource";
import { spreadsheetId } from "@/scripts/modules/aging-validation/dashboardSnapshot";
import Ot3PmiWorkspaceShell from "./Ot3PmiWorkspaceShell.vue";
const o = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const { source, data, error: sourceError, c, locale } = usePmiSource();
const machines = ref<PmiMachine[]>([]);
const loading = ref(true);
const saving = ref(false);
const settings = ref(false);
const error = ref("");
const names = ref<Record<string, string>>({});
const links = ref<Record<string, string>>({});
const phases = ref<Record<string, string>>({});
const newIp = ref("");
const newName = ref("");
const newReport = ref("");
const now = ref(Date.now() / 1000);
function estimateSource(channel: PmiChannel) {
  if (channel.estimate_source === 'observed') return c.value.observedEstimate;
  return channel.estimate_source === 'fixed' || (!channel.estimate_source && channel.started_at) ? c.value.fixedEstimate : c.value.progressEstimate;
}
let polling = false;
let disposed = false;
let version = 0;
let timer: ReturnType<typeof setInterval> | undefined;
let ageTimer: ReturnType<typeof setInterval> | undefined;
const shownMachines = computed(() =>
  machines.value.filter(
    (m) =>
      m.spreadsheet_id ===
      (data.value?.spreadsheet_id || spreadsheetId(source.value)),
  ),
);
function replace(next: PmiMachine[]) {
  machines.value = next;
  for (const machine of next) {
    names.value[machine.ip] ??= machine.name;
    links.value[machine.ip] ??= machine.report_sheet;
  }
}
async function poll() {
  if (polling || saving.value || document.hidden) return;
  polling = true;
  const requestedVersion = version;
  try {
    const response = await pmiApi.snapshot();
    if (!disposed && requestedVersion === version) {
      replace(response.data.devices);
      error.value = "";
    }
  } catch {
    if (!disposed && requestedVersion === version) error.value = c.value.failed;
  } finally {
    polling = false;
    loading.value = false;
  }
}
async function mutate(action: () => ReturnType<typeof pmiApi.snapshot>) {
  if (saving.value) return false;
  saving.value = true;
  version++;
  error.value = "";
  try {
    const response = await action();
    if (!disposed) replace(response.data.devices);
    return true;
  } catch (exception: any) {
    error.value = exception?.response?.data?.detail || c.value.failed;
    return false;
  } finally {
    saving.value = false;
  }
}
async function addMachine() {
  if (!data.value) return;
  const ok = await mutate(() =>
    pmiApi.configure({
      ip: newIp.value,
      name: newName.value,
      enabled: true,
      report_sheet: newReport.value,
      spreadsheet_id: data.value!.spreadsheet_id,
    }),
  );
  if (ok) {
    newIp.value = "";
    newName.value = "";
    newReport.value = "";
  }
}
function saveMachine(machine: PmiMachine) {
  return mutate(() =>
    pmiApi.configure({
      ...machine,
      name: names.value[machine.ip] ?? machine.name,
      report_sheet: links.value[machine.ip] ?? machine.report_sheet,
    }),
  );
}
function toggle(machine: PmiMachine) {
  return mutate(() =>
    pmiApi.configure({ ...machine, enabled: !machine.enabled }),
  );
}
function bindStage(machine: PmiMachine, channel: PmiChannel) {
  return mutate(() =>
    pmiApi.bind(
      machine.ip,
      channel,
      phases.value[`${machine.ip}:${channel.mode}`],
    ),
  );
}
async function remove(machine: PmiMachine) {
  try {
    await ElMessageBox.confirm(c.value.confirmRemove);
  } catch {
    return;
  }
  const ok = await mutate(() => pmiApi.remove(machine.ip));
  if (ok) {
    delete names.value[machine.ip];
    delete links.value[machine.ip];
  }
}
function reportDevice(machine: PmiMachine) {
  return machine.association_conflict
    ? undefined
    : data.value?.devices.find((d) => d.name === machine.report_sheet);
}
function fmt(n: number | null) {
  return n == null ? "—" : n.toLocaleString(locale.value);
}
function mode(value: PmiMode) {
  return value === "low_throughput" ? c.value.low : c.value.high;
}
function status(value: string) {
  return (
    c.value.statuses[value as keyof typeof c.value.statuses] || c.value.unknown
  );
}
function date(value: number | null) {
  return value
    ? new Date(value * 1000).toLocaleString(locale.value, {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "—";
}
function channelStatus(channel: PmiChannel) {
  return channel.status !== "disabled" &&
    (!channel.sampled_at || now.value - channel.sampled_at > LIVE_SAMPLE_TTL)
    ? "offline"
    : channel.status === "running" &&
        (!channel.updated_at ||
          now.value - channel.updated_at > (channel.progress_timeout || LIVE_PROGRESS_TTL))
      ? "waiting"
      : channel.status;
}
function points(channel: PmiChannel) {
  const first = channel.history[0].at;
  const span = channel.history[channel.history.length - 1].at - first || 1;
  return channel.history
    .map(
      (p) =>
        `${12 + ((p.at - first) / span) * 576},${112 - (p.cycle / (channel.target_cycles || 1)) * 100}`,
    )
    .join(" ");
}
onMounted(() => {
  void poll();
  timer = setInterval(() => {
    void poll();
  }, 30000);
  ageTimer = setInterval(() => {
    now.value = Date.now() / 1000;
  }, 1000);
});
onUnmounted(() => {
  disposed = true;
  if (timer) clearInterval(timer);
  if (ageTimer) clearInterval(ageTimer);
});
</script>
<style scoped>
.monitor-panel {
  display: grid;
  gap: 18px;
  font-size: 13px;
  color: #365848;
}
header,
.machine-heading,
.channel-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
header {
  padding: 18px 20px;
  background: #fff;
  border: 1px solid #dce7e1;
  border-radius: 10px;
}
h3 {
  margin: 0;
  color: #284a39;
  font-size: 18px;
}
header p {
  margin: 6px 0 0;
  color: #708579;
  font-size: 12px;
}
a {
  color: #177b68;
  text-decoration: none;
}
.machine-card {
  border: 1px solid #ccddd3;
  border-radius: 12px;
  padding: 20px;
  background: #fff;
  min-width: 0;
}
.machine-card:nth-of-type(even) {
  background: #f3f8f5;
}
.machine-heading {
  justify-content: flex-start;
}
.machine-heading a {
  margin-left: auto;
}
.channel {
  padding: 18px;
  border: 1px solid #e0eae4;
  border-radius: 8px;
  margin-top: 16px;
  min-width: 0;
}
.channel:nth-of-type(even) {
  background: #f3f7fa;
}
.channel-heading strong {
  font-size: 15px;
}
.badge {
  padding: 5px 9px;
  border-radius: 16px;
  background: #eef2ef;
  color: #61786d;
}
.badge.running {
  color: #26754f;
  background: #e5f5eb;
}
.badge.error,
.badge.conflict {
  color: #a3543b;
  background: #fcece5;
}
.path {
  display: block;
  color: #789087;
  font-size: 11px;
  margin-top: 8px;
  overflow-wrap: anywhere;
}
.progress-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 16px 0 8px;
}
.progress-summary small {
  display: block;
  margin-bottom: 5px;
}
.progress-summary strong {
  font-size: 29px;
  color: #284a39;
  font-variant-numeric: tabular-nums;
}
.progress-summary b {
  font-size: 20px;
}
progress {
  width: 100%;
  height: 7px;
  accent-color: #23876b;
}
.timing {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  color: #708579;
  font-size: 12px;
  margin: 12px 0;
}
.hint {
  color: #708579;
  font-size: 12px;
  margin: 0;
  line-height: 1.7;
}
details {
  padding-top: 12px;
  margin-top: 12px;
  border-top: 1px solid #e1eae5;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
pre {
  background: #213c2f;
  color: #d1e8da;
  padding: 14px;
  border-radius: 6px;
  max-height: 280px;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 12px;
}
svg {
  max-width: 700px;
  width: 100%;
}
.settings {
  padding: 16px;
  border: 1px solid #dce7e1;
  border-radius: 8px;
  background: #f0f7f3;
}
.settings form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px;
  margin-bottom: 14px;
}
.settings label {
  flex: 1 1 150px;
  display: grid;
  gap: 6px;
  font-size: 12px;
}
.settings code {
  align-self: center;
}
.notice {
  background: #fff4df;
  color: #805017;
  border-radius: 6px;
  padding: 10px 14px;
  overflow-wrap: anywhere;
}
.bind-stage {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
}
.bind-stage .el-select {
  width: 180px;
}
.bind-stage small {
  color: #708579;
}
@media (max-width: 600px) {
  .machine-card {
    padding: 12px;
  }
  .channel {
    padding: 12px;
  }
  .machine-heading a {
    margin-left: 0;
  }
  .progress-summary strong {
    font-size: 24px;
  }
}
</style>

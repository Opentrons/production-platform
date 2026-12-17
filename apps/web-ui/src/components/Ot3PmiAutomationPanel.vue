<template>
  <section class="pmi-automation">
    <header>
      <h3>{{ c.title }}</h3>
      <el-button :loading="loading" @click="load">{{ o.refresh }}</el-button>
    </header>
    <p class="hint">{{ c.hint }}</p>
    <article v-for="machine in shownMachines" :key="machine.ip">
      <div>
        <strong>{{ machine.name }} · {{ machine.ip }}</strong
        ><span>{{ machine.report_sheet || "—" }}</span>
      </div>
      <span class="machine-status" :class="`state-${machineState(machine.ip)}`">
        {{ c.machineStatus }}：{{ state(machineState(machine.ip)) }}
      </span>
    </article>
    <p class="hint">{{ c.shared }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <details :open="pending.length > 0">
      <summary>{{ c.title }} · {{ pending.length }}</summary>
      <p v-if="!tasks.length">{{ c.empty }}</p>
      <article v-for="task in shownTasks" :key="task.id">
        <div>
          <strong
            >{{ task.payload.manifest.device }} ·
            {{ task.payload.manifest.phase }} ·
            {{ task.payload.manifest.mode }}</strong
          ><span>{{ state(task.state) }}</span>
        </div>
        <p>
          {{ task.run_id }} · {{ task.payload.manifest.completed_cycles }} /
          {{ task.payload.manifest.target_cycles }} Cycles ·
          {{ date(task.updated) }}
        </p>
        <p v-if="task.payload.run_schedule">
          {{ task.payload.run_dates_saved ? c.datesSaved : c.datesPending }} ·
          Start Date: {{ task.payload.run_schedule.start }} · End Date: {{ task.payload.run_schedule.end }}
        </p>
        <p v-if="task.payload.error" role="alert">
          {{ message(task.payload.error) }}
        </p>
        <el-button
          v-if="
            task.state === 'paused' &&
            !['failed', 'cancelled'].includes(task.payload.manifest.state)
          "
          :disabled="busy"
          @click="retry(task.id)"
          >{{ c.retry }}</el-button
        >
        <el-button
          v-if="task.state === 'paused'"
          :disabled="busy"
          @click="end(task.id)"
          >{{ c.end }}</el-button
        >
        <RouterLink
          :to="{
            name: ['success', 'finished'].includes(task.state)
              ? 'Ot3PmiOverview'
              : 'Ot3PmiUpload',
            query: {
              source: task.payload.source,
              report: task.payload.manifest.device,
              stage: task.payload.manifest.phase,
              mode: task.payload.manifest.mode,
              ip: task.ip,
            },
          }"
          >{{ ["success","finished"].includes(task.state) ? c.open : o.upload }}</RouterLink
        >
      </article>
    </details>
  </section>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { RouterLink } from "vue-router";
import {
  pmiApi,
  type PmiMachine,
  type PmiAutoSnapshot,
} from "@/scripts/api/ot3Pmi";
import { useAppLocale } from "@/i18n";
import { pmiAutomationZh, pmiAutomationEn } from "@/i18n/locales/pmiAutomation";
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
import { spreadsheetId } from "@/scripts/modules/aging-validation/dashboardSnapshot";
const props = defineProps<{ source?: string }>();
const { locale } = useAppLocale();
const c = computed(() =>
  locale.value === "zh-CN" ? pmiAutomationZh : pmiAutomationEn,
);
const o = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const machines = ref<PmiMachine[]>([]),
  data = ref<PmiAutoSnapshot>({ policies: [], tasks: [] }),
  error = ref(""),
  loading = ref(false),
  busy = ref(false);
let disposed = false,
  initialized = false,
  timer: ReturnType<typeof setInterval> | undefined;
const shownMachines = computed(() =>
  machines.value.filter(
    (m) => !props.source || m.spreadsheet_id === spreadsheetId(props.source),
  ),
);
const tasks = computed(() =>
  data.value.tasks.filter(
    (t) => !props.source || t.payload.source === spreadsheetId(props.source),
  ),
);
const pending = computed(() =>
  tasks.value.filter(
    (t) => !["success", "finished", "cancelled"].includes(t.state),
  ),
);
const shownTasks = computed(() =>
  [
    ...pending.value,
    ...tasks.value.filter((t) => ["success", "finished", "cancelled"].includes(t.state)),
  ].slice(0, 20),
);
function machineState(ip: string) {
  const current = tasks.value.find(
    (task) => task.ip === ip && !["success", "finished", "cancelled"].includes(task.state),
  );
  return current?.state || tasks.value.find((task) => task.ip === ip)?.state || "idle";
}
function message(code: string) {
  return (
    c.value.errors[code as keyof typeof pmiAutomationZh.errors] ||
    o.value.errors[code as keyof typeof agingOperationsZh.errors] ||
    code
  );
}
function state(value: string) {
  return c.value.states[value as keyof typeof pmiAutomationZh.states] || value;
}
function date(at: number) {
  return new Date(at * 1000).toLocaleString(locale.value, {
    timeZone: "Asia/Shanghai",
    hour12: false,
  });
}
async function load() {
  if (loading.value || busy.value) return;
  loading.value = true;
  try {
    const [snapshot, result] = await Promise.all([
      pmiApi.snapshot(),
      pmiApi.automatic(),
    ]);
    if (disposed) return;
    const done = result.data.tasks.filter(
      (t) =>
        t.state === "success" &&
        data.value.tasks.some(
          (old) => old.id === t.id && old.state !== "success",
        ),
    );
    machines.value = snapshot.data.devices;
    data.value = result.data;
    error.value = "";
    if (initialized)
      for (const task of done)
        window.dispatchEvent(
          new CustomEvent("ot3-pmi-uploaded", {
            detail: { source: task.payload.source },
          }),
        );
    initialized = true;
  } catch {
    if (!disposed) error.value = c.value.failed;
  } finally {
    loading.value = false;
  }
}
async function end(id: string) {
  try {
    await ElMessageBox.confirm(c.value.endHint, c.value.end);
    busy.value = true;
    data.value = (await pmiApi.endAutomatic(id)).data;
    error.value = "";
  } catch (e: any) {
    if (e !== "cancel" && e !== "close") error.value = c.value.failed;
  } finally {
    busy.value = false;
  }
}
async function retry(id: string) {
  busy.value = true;
  try {
    data.value = (await pmiApi.retryAutomatic(id)).data;
    error.value = "";
  } catch (e: any) {
    error.value = message(e.response?.data?.detail || c.value.failed);
  } finally {
    busy.value = false;
  }
}
onMounted(() => {
  void load();
  window.addEventListener("ot3-pmi-automation-created", load);
  timer = setInterval(() => {
    if (!document.hidden) void load();
  }, 10000);
});
onUnmounted(() => {
  disposed = true;
  window.removeEventListener("ot3-pmi-automation-created", load);
  if (timer) clearInterval(timer);
});
</script>
<style scoped>
.pmi-automation {
  padding: 20px;
  margin: 20px 0;
  background: white;
  border: 1px solid #cfe2d6;
  border-radius: 10px;
  color: #365848;
  font-size: 13px;
}
header,
article > div {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}
h3 {
  margin: 0;
}
article {
  border-top: 1px solid #edf2ef;
  padding: 14px 0;
}
p {
  overflow-wrap: anywhere;
  line-height: 1.6;
}
.hint {
  font-size: 12px;
  color: #71877c;
}
.machine-status {
  color: #71877c;
  font-size: 12px;
}
.state-running,
.state-starting,
.state-uploading,
.state-downloading,
.state-verifying,
.state-stabilizing {
  color: #177b68;
}
.state-success {
  color: #2f8b57;
}
.state-paused,
.state-failed {
  color: #b66b52;
}
summary {
  cursor: pointer;
  margin: 12px 0;
}
a {
  color: #177b68;
  margin-left: 14px;
}
</style>

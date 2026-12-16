<template>
  <section class="operations">
    <header>
      <h3>{{ c.title }}</h3>
      <el-button :loading="loading" @click="load">{{ c.refresh }}</el-button>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <h4>{{ c.alerts }} · {{ outstanding.length }}</h4>
    <p v-if="!outstanding.length">{{ c.empty }}</p>
    <article v-for="alert in outstanding.slice(0,6)" :key="alert.id">
      <RouterLink :to="destination(alert)"
        >{{ alert.payload.device || alert.payload.ip }} ·
        {{ reason(alert.reason) }}</RouterLink
      ><span>{{ date(alert.updated) }}</span
      ><el-button size="small" @click="acknowledge(alert.id)">{{
        c.acknowledge
      }}</el-button>
    </article>
    <details v-if="outstanding.length>6"><summary>{{c.showMore}} · {{outstanding.length-6}}</summary><article v-for="alert in outstanding.slice(6)" :key="alert.id"><RouterLink :to="destination(alert)">{{alert.payload.device || alert.payload.ip}} · {{reason(alert.reason)}}</RouterLink><el-button size="small" @click="acknowledge(alert.id)">{{c.acknowledge}}</el-button></article></details>
    <details>
      <summary>{{ c.batches }} · {{ records?.batches.length || 0 }}</summary>
      <article v-for="batch in records?.batches" :key="batch.id" class="batch">
        <header>
          <RouterLink :to="destination(batch)"
            >{{ batch.payload.device || batch.payload.ip }} ·
            {{ batch.payload.phase || "—" }} ·
            {{ batch.payload.mode || "Gripper" }}</RouterLink
          ><span
            >{{ batch.payload.current_cycle ?? "—" }} /
            {{ batch.payload.target_cycles ?? "—" }} Cycles</span
          ><span>{{ batch.payload.status }} · {{ date(batch.updated) }}</span>
        </header>
        <details>
          <summary>{{ c.snapshot }}</summary>
          <dl>
            <div>
              <dt>{{ c.parameters }}</dt>
              <dd>
                {{ batch.payload.ip }} · {{ batch.payload.phase || "—" }} ·
                {{ batch.payload.target_cycles || "—" }} Cycles
              </dd>
            </div>
            <div>
              <dt>{{ c.target }}</dt>
              <dd>
                {{ batch.payload.report || "—" }} ·
                {{ batch.payload.log_path || "—" }}
              </dd>
            </div>
          </dl>
          <svg
            v-if="batch.payload.history?.length > 1"
            viewBox="0 0 600 120"
            role="img"
            :aria-label="c.snapshot"
          >
            <polyline
              :points="progress(batch.payload)"
              fill="none"
              stroke="#177b68"
              stroke-width="2"
            />
          </svg>
          <details v-if="batch.payload.recent_logs?.length">
            <summary>{{ c.logs }}</summary>
            <pre>{{ batch.payload.recent_logs.join("\n") }}</pre>
          </details>
          <RouterLink :to="uploadDestination(batch)">{{
            c.uploadBatch
          }}</RouterLink>
          <p v-for="event in relatedUploads(batch)" :key="event.id">
            {{ action(event.action) }} · {{ event.payload.filename }} ·
            {{ event.payload.target }} ·
            {{ event.payload.error || date(event.at) }}
          </p>
        </details>
      </article>
    </details>
    <details>
      <summary>{{ c.events }}</summary>
      <article v-for="event in records?.events" :key="event.id">
        <span>{{ action(event.action) }}</span
        ><span>{{
          event.payload.device || event.payload.ip || event.payload.source
        }}</span
        ><span>{{ date(event.at) }}</span>
      </article>
      <article
        v-for="alert in records?.alerts.filter(
          (a) => !a.active || a.acknowledged,
        )"
        :key="alert.id"
      >
        {{ alert.payload.device || alert.payload.ip }} ·
        {{ reason(alert.reason) }} ·
        {{ alert.active ? c.acknowledged : c.recovered }}
      </article>
    </details>
  </section>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { useAppLocale } from "@/i18n";
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
import {
  workspaceApi,
  type TestKind,
  type Operations,
  type Operation,
} from "@/scripts/api/agingWorkspace";
const props = defineProps<{ kind?: TestKind }>();
const { locale } = useAppLocale();
const c = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const records = ref<Operations>();
const error = ref("");
const loading = ref(false);
let disposed = false;
let timer: ReturnType<typeof setInterval> | undefined;
const outstanding = computed(
  () => records.value?.alerts.filter((a) => a.active && !a.acknowledged) || [],
);
async function load() {
  if (loading.value) return;
  loading.value = true;
  try {
    const { data } = await workspaceApi.operations(props.kind);
    if (!disposed) {
      records.value = data;
      error.value = "";
    }
  } catch {
    if (!disposed) error.value = c.value.failed;
  } finally {
    loading.value = false;
  }
}
async function acknowledge(id: string) {
  try {
    await workspaceApi.acknowledge(id);
    await load();
  } catch {
    error.value = c.value.failed;
  }
}
function action(value?: string) {
  return (
    c.value.actions[value as keyof typeof agingOperationsZh.actions] || value
  );
}
function reason(value?: string) {
  return c.value.reasons[value as keyof typeof c.value.reasons] || value;
}
function date(value?: number) {
  return value
    ? new Date(value * 1000).toLocaleString(locale.value, {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "—";
}
function destination(item: Operation) {
  return {
    name:
      item.kind === "ot3_pmi"
        ? item.reason === "upload_failed"
          ? "Ot3PmiUpload"
          : item.reason === "precision_failed"
            ? "Ot3PmiOverview"
            : "Ot3PmiMonitor"
        : "GripperMachineMonitor",
    query: {
      source: item.payload.source,
      ip: item.payload.ip,
      device:
        item.payload.sheet_id == null
          ? undefined
          : String(item.payload.sheet_id),
    },
  };
}
function uploadDestination(item: Operation) {
  return {
    name: item.kind === "ot3_pmi" ? "Ot3PmiUpload" : "GripperPmiLifetime",
    query: {
      source: item.payload.source,
      ip: item.payload.ip,
      report: item.payload.report,
      mode: item.payload.mode,
      stage: item.payload.phase,
    },
  };
}
function relatedUploads(item: Operation) {
  return (
    records.value?.events.filter(
      (e) =>
        e.action?.startsWith("upload_") &&
        e.payload.device === item.payload.report &&
        e.payload.stage === item.payload.phase &&
        e.payload.mode === item.payload.mode,
    ) || []
  );
}
function progress(payload: Record<string, any>) {
  const history = payload.history;
  const first = history[0].at;
  const span = history[history.length - 1].at - first || 1;
  return history
    .map(
      (p: any) =>
        `${10 + ((p.at - first) / span) * 580},${110 - (p.cycle / (payload.target_cycles || 1)) * 100}`,
    )
    .join(" ");
}
onMounted(() => {
  void load();
  timer = setInterval(() => {
    if (!document.hidden) void load();
  }, 30000);
});
onUnmounted(() => {
  disposed = true;
  if (timer) clearInterval(timer);
});
</script>
<style scoped>
.operations {
  margin: 20px 0;
  padding: 18px;
  background: #fff;
  border: 1px solid #dce7e1;
  border-radius: 10px;
  font-size: 13px;
  color: #365848;
}
header,
article {
  display: flex;
  align-items: center;
  gap: 12px;
  justify-content: space-between;
  flex-wrap: wrap;
}
h3,
h4 {
  margin: 6px 0 12px;
}
article {
  padding: 10px 0;
  border-bottom: 1px solid #edf2ef;
}
a {
  color: #177b68;
  text-decoration: none;
}
details {
  margin-top: 12px;
}
summary {
  cursor: pointer;
}
.batch {
  display: block;
}
.batch header {
  font-size: 12px;
}
dl div {
  display: flex;
  gap: 16px;
  margin: 8px 0;
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
svg {
  width: 100%;
  max-width: 600px;
  height: 120px;
}
pre {
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
  font-size: 11px;
}
</style>

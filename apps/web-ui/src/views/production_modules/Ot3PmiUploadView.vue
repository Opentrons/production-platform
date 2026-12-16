<template>
  <Ot3PmiWorkspaceShell
    active="upload"
    :source="source"
  >
    <section class="upload-panel">
      <h3>{{ o.upload }}</h3>
      <a v-if="targets" :href="targets.url" target="_blank" rel="noopener noreferrer"
        >{{ o.source }} ↗</a
      >
      <div class="fields">
        <label
          >{{ c.device
          }}<el-select v-model="sheetId"
            ><el-option
              v-for="d in targets?.devices"
              :key="d.sheet_id"
              :value="d.sheet_id"
              :label="d.name" /></el-select
        ></label>
        <label
          >{{ c.phase
          }}<el-select v-model="phase"
            ><el-option
              v-for="s in targets?.stages"
              :key="s"
              :value="s"
              :label="s" /></el-select
        ></label>
        <label
          >{{ c.mode
          }}<el-select v-model="mode"
            ><el-option value="low_throughput" :label="c.low" /><el-option
              value="high_throughput_1000"
              :label="c.high" /></el-select
        ></label>
      </div>
      <div v-if="nextStage" class="next-stage-settings">
        <h4>{{ o.nextStageSchedule }} · {{ nextStage }}</h4>
        <div class="fields">
          <label>{{ o.stageCompletedAt }}
            <el-date-picker v-model="completedAt" type="datetime" value-format="YYYY-MM-DDTHH:mm:ss"
              format="YYYY-MM-DD HH:mm:ss" :placeholder="o.optionalTime" :disabled="busy" />
          </label>
          <label>{{ o.nextScriptType }}
            <el-select v-model="nextMode" clearable :disabled="busy" :placeholder="o.optionalNextMode">
              <el-option value="low_throughput" :label="`${c.low} · 6.9 ${o.days}`" />
              <el-option value="high_throughput_1000" :label="`${c.high} · 5.63 ${o.days}`" />
            </el-select>
          </label>
        </div>
        <p>{{ o.scheduleHint }}</p>
        <p v-if="completedAt && nextMode">Start Date · {{ completedAt.replace('T', ' ') }} · End Date · {{ nextEnd }}</p>
      </div>
      <div class="fields">
        <label
          >{{ c.ip
          }}<el-select v-model="ip"
            ><el-option
              v-for="m in machines"
              :key="m.ip"
              :value="m.ip"
              :label="`${m.name} · ${m.ip}`" /></el-select></label
        ><el-button :loading="busy" :disabled="!ip" @click="scan">{{
          o.scan
        }}</el-button
        ><el-select
          v-model="remotePath"
          @change="file = undefined"
          :aria-label="o.filename"
          filterable
          ><el-option
            v-for="f in files"
            :key="f.path"
            :value="f.path"
            :label="f.path"
        /></el-select>
      </div>
      <label
        >{{ o.local }}<input type="file" accept=".csv" @change="pick"
      /></label>
      <p>{{ file?.name || remotePath || "—" }}</p>
      <p v-if="selectedTarget">{{ o.target }} · {{ selectedTarget.title }}</p>
      <el-button
        type="primary"
        :loading="busy"
        :disabled="!selectedTarget || busy || (!file && !remotePath)"
        @click="upload"
        >{{ o.directUpload }}</el-button
      >
      <p v-if="error || sourceError" role="alert">{{ error || sourceError }}</p>
      <h4>{{ o.result }}</h4>
      <article v-for="job in jobs" :key="job.id">
        <strong>{{ job.device }} · {{ job.stage }} · {{ job.mode }}</strong>
        <p>{{ jobStatus(job.status) }} · {{ uploadError(job.error) }}</p>
        <RouterLink
          v-if="job.status === 'success'"
          :to="{
            name: 'Ot3PmiOverview',
            query: { source: job.source, device: String(job.sheet_id) },
          }"
          >{{ c.open }}</RouterLink
        ><el-button v-if="job.status === 'failed'" @click="commit(job.id)">{{
          o.retry
        }}</el-button>
      </article>
    </section>
  </Ot3PmiWorkspaceShell>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { usePmiSource } from "@/scripts/modules/ot3-pmi/usePmiSource";
import { pmiNextStage, pmiScheduleEnd } from "@/scripts/modules/ot3-pmi/scriptModel";
import { pmiApi, type PmiMode, type PmiMachine } from "@/scripts/api/ot3Pmi";
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
import Ot3PmiWorkspaceShell from "./Ot3PmiWorkspaceShell.vue";
const { source, c, locale } = usePmiSource(false);
const targets = ref<Awaited<ReturnType<typeof pmiApi.uploadTargets>>["data"]>();
const sourceError = ref("");
const selectedTarget = computed(() => targets.value?.devices.find(d => d.sheet_id === sheetId.value)?.targets.find(t => t.stage === phase.value && t.mode === mode.value));
const o = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const route = useRoute();
const sheetId = ref<number>();
const phase = ref(String(route.query.stage || "1/4 Lifetime"));
const mode = ref(String(route.query.mode || "low_throughput"));
const completedAt = ref("");
const nextMode = ref<PmiMode | "">("");
const nextStage = computed(() => pmiNextStage(phase.value));
const nextEnd = computed(() => nextMode.value ? pmiScheduleEnd(completedAt.value, nextMode.value) : "");
const ip = ref(String(route.query.ip || ""));
const machines = ref<PmiMachine[]>([]);
const files = ref<{ path: string; size: number; modified_at: number }[]>([]);
const remotePath = ref("");
const file = ref<File>();
const jobs = ref<any[]>([]);
const busy = ref(false);
const error = ref("");
let timer: ReturnType<typeof setInterval> | undefined;
let disposed = false;
watch(targets, (value) => {
  sheetId.value =
    value?.devices.find(d=>d.sheet_id===sheetId.value)?.sheet_id ?? value?.devices.find(
      (d) =>
        String(d.sheet_id) === route.query.device ||
        d.name === route.query.report,
    )?.sheet_id ?? value?.devices[0]?.sheet_id;
});
let targetVersion = 0;
watch(source, async (value) => {
  const version = ++targetVersion;
  targets.value = undefined;
  sourceError.value = "";
  try {
    const result = (await pmiApi.uploadTargets(value)).data;
    if (!disposed && version === targetVersion) targets.value = result;
  } catch (e: any) {
    if (!disposed && version === targetVersion) sourceError.value = uploadError(e.response?.data?.detail) || c.value.failed;
  }
}, {immediate: true});
watch(ip, () => {
  remotePath.value = "";
  files.value = [];
});
function pick(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0];
  remotePath.value = "";
}
async function scan() {
  busy.value = true;
  try {
    files.value = (await pmiApi.files(ip.value)).data;
    file.value = undefined;
  } catch (e: any) {
    error.value = uploadError(e.response?.data?.detail) || c.value.failed;
  } finally {
    busy.value = false;
  }
}
async function upload() {
  if (busy.value || !selectedTarget.value) return;
  busy.value = true;
  error.value = "";
  try {
    const params = {
      source: targets.value!.spreadsheet_id,
      sheet_id: sheetId.value!,
      stage: phase.value,
      mode: mode.value,
      ...(nextStage.value && completedAt.value && nextMode.value ? {
        completed_at: `${completedAt.value}+08:00`, next_mode: nextMode.value,
      } : {}),
    };
    if (file.value) {
      const form = new FormData();
      for (const [k, v] of Object.entries(params)) form.append(k, String(v));
      form.append("file", file.value);
      await pmiApi.upload(form);
    } else {
      const ref = files.value.find((f) => f.path === remotePath.value)!;
      await pmiApi.remoteUpload({ ...params, ...ref, ip: ip.value });
    }
    await refreshJobs();
  } catch (e: any) {
    error.value = uploadError(e.response?.data?.detail) || c.value.failed;
  } finally {
    busy.value = false;
  }
}
function uploadError(value:unknown):string {
  if(typeof value!=='string')return value?c.value.failed:'';
  const code=value.replace(/_row_\d+$/,'');
  const message=o.value.errors[code as keyof typeof agingOperationsZh.errors];
  const row=value.match(/_row_(\d+)$/)?.[1];
  return message ? `${message}${row ? ` · ${o.value.rawRow} ${row}` : ''}` : value;
}
function jobStatus(value: string) {
  return (
    o.value.statuses[value as keyof typeof agingOperationsZh.statuses] || value
  );
}
async function refreshJobs() {
  try {
    const result = (await pmiApi.uploads()).data;
    if (!disposed) {
      const newlyDone = result.some(
        (j) =>
          j.status === "success" &&
          jobs.value.some((old) => old.id === j.id && old.status !== "success"),
      );
      jobs.value = result;
      if (newlyDone) window.dispatchEvent(new CustomEvent("ot3-pmi-uploaded", {detail: {source: source.value}}));
    }
  } catch {
    if (!disposed) error.value = c.value.failed;
  }
}
async function commit(id: string) {
  busy.value = true;
  try {
    await pmiApi.commit(id);
    await refreshJobs();
  } catch (e: any) {
    error.value = uploadError(e.response?.data?.detail) || c.value.failed;
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  try {
    machines.value = (await pmiApi.snapshot()).data.devices;
  } catch {
    error.value = c.value.failed;
  }
  if (disposed) return;
  void refreshJobs();
  timer = setInterval(() => {
    if (!document.hidden) void refreshJobs();
  }, 3000);
});
onUnmounted(() => {
  disposed = true;
  if (timer) clearInterval(timer);
});
</script>
<style scoped>
.upload-panel {
  padding: 20px;
  background: white;
  border: 1px solid #dce7e1;
  border-radius: 10px;
  color: #365848;
  font-size: 13px;
}
.fields {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 14px;
  margin: 18px 0;
}
label {
  display: grid;
  gap: 6px;
  min-width: 160px;
}
.next-stage-settings {
  padding: 14px 16px;
  background: #f1f8f3;
  border-radius: 8px;
}
.next-stage-settings h4 { margin: 0; }
article {
  padding: 16px;
  background: #f1f8f3;
  border-radius: 8px;
  margin-top: 16px;
}
a {
  color: #177b68;
}
p {
  margin: 10px 0;
  overflow-wrap: anywhere;
}
</style>

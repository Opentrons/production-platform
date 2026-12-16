<template>
  <section class="live-panel" :aria-label="c.title">
    <header class="panel-heading">
      <div>
        <h2>{{ c.deviceList }} <span class="device-count">{{ shownDevices.length }}</span></h2>
        <p>{{ c.polling }}</p>
      </div>
      <el-button :aria-expanded="showConfig" :aria-controls="showConfig ? 'monitor-config' : undefined"
        :disabled="!devices.length && !loading" @click="configOpen = !configOpen">
        <Settings2 :size="16" />{{ c.configure }}
      </el-button>
    </header>

    <div v-if="failed || error" class="live-error" role="alert">{{ error || c.error }}</div>
    <div v-if="showConfig" id="monitor-config" class="monitor-config">
      <h3>{{ c.configTitle }}</h3>
      <form class="add-monitor" @submit.prevent="addDevice">
        <label>{{ c.machine }}<el-input v-model="newName" :placeholder="c.namePlaceholder" maxlength="120" /></label>
        <label>{{ c.ip }}<el-input v-model="newIp" placeholder="192.168.6.66" /></label>
        <label>Gripper SN<el-input v-model="newSn" :placeholder="c.snPlaceholder" maxlength="128" clearable /></label>
        <div class="config-actions">
          <el-button type="primary" native-type="submit" :loading="saving">{{ c.add }}</el-button>
          <el-button :disabled="saving" @click="importDevices">{{ c.import }}</el-button>
        </div>
      </form>
      <div v-for="device in devices" :key="device.ip" class="configured-device">
        <code>{{ device.ip }}</code>
        <label>{{ c.machine }}<el-input :model-value="names[device.ip] ?? device.name" maxlength="120" @update:model-value="names[device.ip] = $event" /></label>
        <label>Gripper SN<el-input :model-value="serials[device.ip] ?? device.configured_gripper_sn ?? ''"
          :placeholder="c.snPlaceholder" maxlength="128" clearable @update:model-value="serials[device.ip] = $event" /></label>
        <div class="config-actions">
          <el-button :disabled="saving" @click="saveConfiguredDevice(device)">{{ device.manual_sn_pending ? c.confirmSn : c.save }}</el-button>
          <el-button :disabled="saving" @click="save({ ip: device.ip, name: device.name, enabled: !device.enabled })">{{ device.enabled ? c.pause : c.enable }}</el-button>
          <el-button link type="danger" :disabled="saving" @click="remove(device.ip)">{{ c.remove }}</el-button>
        </div>
      </div>
      <p>{{ c.manualHint }}</p>
    </div>

    <p v-if="!shownDevices.length" class="live-empty" role="status">{{ loading ? c.loading : c.empty }}</p>
    <div v-else class="live-layout">
      <article v-for="device in shownDevices" :key="device.ip" class="run-card" :class="device.status">
        <header class="run-heading">
          <div class="machine-name"><Monitor :size="22" /><h3>{{ device.name || c.unnamed }}</h3></div>
          <span class="live-state"><i aria-hidden="true" />{{ c.status[device.status] }}</span>
        </header>
        <dl class="identity">
          <div><dt>{{ c.ip }}</dt><dd><code>{{ device.ip }}</code></dd></div>
          <div><dt>Gripper SN</dt><dd>{{ device.gripper_sn || c.unknown }}<small v-if="device.identity_source">{{ identitySourceFor(device) }}</small></dd></div>
          <div><dt>{{ c.phase }}</dt><dd>{{ device.phase || c.unknown }}</dd></div>
        </dl>
        <div class="phase-actions">
          <el-button v-if="linkedReportFor(device)" link type="primary" @click="openReport(device)">{{ c.inspect }} <ArrowUpRight :size="14" /></el-button>
          <p v-else>{{ duplicateReportFor(device) ? c.duplicateReport : c.noSource }}</p>
          <div v-if="canBindFor(device)" class="bind-stage">
            <el-select v-model="stages[device.ip]" :placeholder="c.selectPhase" :aria-label="c.selectPhase">
              <el-option v-for="phase in progressOptions" :key="phase" :value="phase" :label="phase" />
            </el-select>
            <el-button :disabled="!stages[device.ip] || saving" @click="bind(device)">{{ c.bind }}</el-button>
          </div>
        </div>
        <p v-if="canBindFor(device)" class="detail-note">{{ c.bindHint }}</p>
        <p v-if="device.conflict || device.manual_sn_pending || (device.enabled && !device.association_verified)" class="association-warning">
          {{ device.conflict ? conflictMessage(device.conflict) : device.manual_sn_pending ? c.reconfirmHint : c.identityHint }}
        </p>

        <section class="progress-panel" :aria-label="progressTitleFor(device)">
          <div class="progress-header"><h4>{{ progressTitleFor(device) }}</h4><b v-if="device.percent != null">{{ device.percent.toFixed(2) }}%</b></div>
          <template v-if="device.current_cycle !== null && device.target_cycles !== null">
            <div class="run-count"><strong>{{ format(device.current_cycle) }}</strong> <span>/ {{ format(device.target_cycles) }} Cycles</span></div>
            <div class="run-track" role="progressbar" :aria-label="progressTitleFor(device)" :aria-valuenow="device.percent ?? undefined" :aria-valuemin="0" :aria-valuemax="100">
              <span :style="{ width: `${Math.max(0, Math.min(100, device.percent || 0))}%` }" />
            </div>
          </template>
          <p v-else class="detail-note">{{ c.noProgress }}</p>
          <p v-if="device.previous_completed_cycles" class="detail-note">{{ c.resumedProgress(format(device.previous_completed_cycles), device.run_current_cycle == null ? '—' : format(device.run_current_cycle), device.run_target_cycles == null ? '—' : format(device.run_target_cycles)) }}</p>
          <div class="run-timing">
            <span><Clock3 :size="14" />{{ c.updated }} · {{ age(device.updated_at) }}</span>
            <div v-if="device.remaining_seconds != null" class="run-estimate">
              <span>
                {{ c.eta }} {{ (device.remaining_seconds / 86400).toFixed(2) }} {{ c.days }}
                · {{ device.estimate_source === 'observed' ? c.observed : c.baseline }}
                <template v-if="device.status === 'waiting'"> · {{ c.lastProgressEstimate }}</template>
                <template v-if="device.status === 'offline'"> · {{ c.offlineEstimate }}</template>
              </span>
              <span v-if="estimatedEndFor(device)">{{ c.estimatedEnd }} <time :datetime="estimatedEndFor(device)?.toISOString()">{{ endTimeFormat.format(estimatedEndFor(device) || undefined) }}</time></span>
            </div>
          </div>
        </section>
        <details class="run-details">
          <summary>{{ c.curve }}</summary>
          <div v-if="device.history.length >= 2 && device.target_cycles" class="live-curve">
            <svg viewBox="0 0 500 140" role="img" :aria-label="`${c.curve} · ${device.gripper_sn || device.ip}`">
              <path d="M 54 15 H 472 M 54 65 H 472 M 54 115 H 472" stroke="#e5ede8" stroke-dasharray="4 4" fill="none" />
              <text x="0" y="19">{{ format(device.target_cycles) }}</text><text x="0" y="119">0</text>
              <polyline :points="points(device)" fill="none" stroke="#23876b" stroke-width="2.5" />
              <circle v-for="(point, index) in device.history" :key="index" :cx="pointX(device, point.at)" :cy="pointY(point.cycle, device.target_cycles)" r="2" fill="#23876b">
                <title>{{ clockTime(point.at) }} · {{ point.cycle }}</title>
              </circle>
              <text x="54" y="137">{{ clockTime(device.history[0].at) }}</text>
              <text x="472" y="137" text-anchor="end">{{ clockTime(device.history[device.history.length - 1].at) }}</text>
            </svg>
          </div>
          <p v-else>{{ c.waitingCurve }}</p>
          <p>{{ c.curveHint }}</p>
        </details>
        <details class="run-details">
          <summary>{{ c.logs }}</summary>
          <p>{{ c.sampled }} · {{ age(device.sampled_at, c.noConnectionSample) }}<span v-if="device.error"> · {{ device.error }}</span></p>
          <pre>{{ device.recent_logs.join('\n') || '—' }}</pre>
        </details>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ArrowUpRight, Clock3, Monitor, Settings2 } from '@lucide/vue'
import { useAppLocale } from '@/i18n'
import { agingLiveApi, type AgingLiveDevice } from '@/scripts/api/agingLive'
import type { LifetimeDevice } from '@/scripts/api/lifetimeDashboard'
import { ageSeconds, matchedLive, freshLive, LIVE_SAMPLE_TTL, LIVE_IDENTITY_TTL, LIVE_PROGRESS_TTL } from '@/scripts/modules/aging-validation/liveModel'
import { useAgingLiveSnapshot } from '@/scripts/modules/aging-validation/useAgingLiveSnapshot'
import { progressOptions } from '@/scripts/modules/aging-validation/uploadPlan'
import { agingLiveZh, agingLiveEn } from '@/i18n/locales/agingLive'

const props = defineProps<{ reports: LifetimeDevice[] }>()
const emit = defineEmits<{ select: [device: LifetimeDevice] }>()
const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingLiveZh : agingLiveEn)
const saving = ref(false)
const { devices, loading, failed, replaceDevices } = useAgingLiveSnapshot(saving)
const now = ref(Date.now() / 1000)
const configOpen = ref(false)
const error = ref('')
const newIp = ref(''), newName = ref(''), newSn = ref('')
const names = ref<Record<string, string>>({}), serials = ref<Record<string, string>>({}), stages = ref<Record<string, string>>({})
const showConfig = computed(() => configOpen.value || (!loading.value && !devices.value.length))
const shownDevices = computed(() => devices.value.map(device => {
  let status = device.status
  if (device.enabled && status !== 'conflict' && status !== 'offline') {
    if (!device.sampled_at || now.value - device.sampled_at > LIVE_SAMPLE_TTL) status = 'offline'
    else if (!device.identity_at || now.value - device.identity_at > LIVE_IDENTITY_TTL) status = 'identity_unknown'
    else if (status === 'running' && (!device.updated_at || now.value - device.updated_at > (device.progress_timeout || LIVE_PROGRESS_TTL))) status = 'waiting'
  }
  const offlineEstimate = status === 'offline' && ['running', 'waiting', 'offline'].includes(device.status) && !device.finished_at
  return { ...device, status, remaining_seconds: status === 'running' || status === 'waiting' || offlineEstimate ? device.remaining_seconds : null,
    association_verified: status !== 'offline' && freshLive(device, now.value) }
}))
function estimatedEndFor(device: AgingLiveDevice) {
  const progressAt = device.estimate_at ?? device.updated_at
  const remaining = device.remaining_seconds
  if (progressAt == null || remaining == null) return null
  // The remaining estimate is measured from the last observed cycle.
  return new Date((progressAt + remaining) * 1000)
}
const endTimeFormat = computed(() => new Intl.DateTimeFormat(locale.value, {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
}))
const reportMatches = computed(() => matchedLive(props.reports, shownDevices.value, now.value))
function linkedReportFor(device: AgingLiveDevice) {
  return props.reports.find(report => reportMatches.value.get(report.sheet_id)?.ip === device.ip)
}
function duplicateReportFor(device: AgingLiveDevice) {
  return !!device.gripper_sn && props.reports.filter(report => report.sn === device.gripper_sn).length > 1
}
function canBindFor(device: AgingLiveDevice) {
  return !!device.session_id && !device.phase && device.identity_confirmed && device.association_verified
}
function identitySourceFor(device: AgingLiveDevice) {
  return device.identity_source === 'manual' ? c.value.manualIdentity
    : device.identity_source === 'log' ? c.value.logIdentity : c.value.instrumentIdentity
}
function progressTitleFor(device: AgingLiveDevice) {
  return device.status === 'running' ? c.value.cycles : c.value.recordedProgress
}
const relativeTime = computed(() => new Intl.RelativeTimeFormat(locale.value, { numeric: 'auto' }))
let ageTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => { ageTimer = setInterval(() => { now.value = Date.now() / 1000 }, 1000) })
onUnmounted(() => { if (ageTimer) clearInterval(ageTimer) })

type MonitorSettings = Parameters<typeof agingLiveApi.configure>[0]

async function save(device: MonitorSettings, clear = false) {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const { data } = await agingLiveApi.configure(device)
    replaceDevices(data.devices)
    delete names.value[device.ip]
    delete serials.value[device.ip]
    if (clear) {
      newIp.value = ''
      newName.value = ''
      newSn.value = ''
    }
  } catch (exception: any) {
    error.value = exception?.response?.data?.detail?.code === 'session_changed' ? c.value.reconfirmHint : c.value.saveError
  } finally { saving.value = false }
}

function addDevice() { void save({ ip: newIp.value, name: newName.value, enabled: true, gripper_sn: newSn.value, session_id: null }, true) }

function saveConfiguredDevice(device: AgingLiveDevice) {
  void save({
    ip: device.ip, enabled: device.enabled, name: names.value[device.ip] ?? device.name,
    gripper_sn: serials.value[device.ip] ?? device.configured_gripper_sn ?? '', session_id: device.session_id,
  })
}

async function remove(ip: string) {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await agingLiveApi.remove(ip)
    replaceDevices(devices.value.filter(device => device.ip !== ip))
    delete names.value[ip]
    delete serials.value[ip]
    delete stages.value[ip]
  } catch { error.value = c.value.saveError } finally { saving.value = false }
}

async function bind(device: AgingLiveDevice) {
  if (saving.value || !stages.value[device.ip]) return
  saving.value = true
  error.value = ''
  try {
    const { data } = await agingLiveApi.bind(device, stages.value[device.ip])
    replaceDevices(data.devices)
  } catch { error.value = c.value.bindError } finally { saving.value = false }
}

async function importDevices() {
  if (saving.value) return
  let saved: Array<{ ip: string; name: string }> = []
  try {
    const raw = JSON.parse(localStorage.getItem('production-scripts:ot3-download-devices') || '[]')
    if (Array.isArray(raw)) saved = raw.filter(d => typeof d?.ip === 'string' && d.ip.trim()).map(d => ({ ip: d.ip.trim(), name: typeof d.name === 'string' ? d.name : '' }))
  } catch { /* optional migration */ }
  const registered = new Set(devices.value.map(device => device.ip))
  saved = saved.filter(device => !registered.has(device.ip))
  if (!saved.length) { error.value = c.value.importEmpty; return }
  saving.value = true
  error.value = ''
  let failures = 0
  try {
    for (const device of saved) {
      try {
        const { data } = await agingLiveApi.configure({ ...device, enabled: true })
        replaceDevices(data.devices)
      } catch { failures++ }
    }
  } finally {
    saving.value = false
    if (failures) error.value = c.value.partialImport
  }
}

function openReport(device: AgingLiveDevice) {
  const report = linkedReportFor(device)
  if (report) emit('select', report)
}
function format(value: number) { return value.toLocaleString(locale.value) }
function age(timestamp: number | null, missing = c.value.never) {
  const seconds = ageSeconds(timestamp, now.value)
  if (seconds === null) return missing
  if (seconds >= 86400) return relativeTime.value.format(-Math.floor(seconds / 86400), 'day')
  if (seconds >= 3600) return relativeTime.value.format(-Math.floor(seconds / 3600), 'hour')
  if (seconds >= 60) return relativeTime.value.format(-Math.floor(seconds / 60), 'minute')
  return relativeTime.value.format(-seconds, 'second')
}
function clockTime(timestamp: number) { return new Date(timestamp * 1000).toLocaleTimeString(locale.value, { timeZone: 'Asia/Shanghai', hour12: false }) }
function conflictMessage(code: string) { return c.value.conflicts[code as keyof typeof agingLiveZh.conflicts] || c.value.status.conflict }
function pointX(device: AgingLiveDevice, at: number) {
  const first = device.history[0].at, last = device.history[device.history.length - 1].at
  return 54 + (last === first ? 0 : (at - first) / (last - first) * 418)
}
function pointY(cycle: number, target: number) { return 115 - cycle / target * 100 }
function points(device: AgingLiveDevice) {
  return device.history.map(point => `${pointX(device, point.at)},${pointY(point.cycle, device.target_cycles || 1)}`).join(' ')
}
</script>

<style scoped>
.live-panel { min-width:0; border:1px solid #dce7e1; border-radius:12px; background:#fff; overflow:hidden; }
.panel-heading, .run-heading { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.panel-heading { padding:20px 24px; border-bottom:1px solid #e5ede8; }
.panel-heading h2 { margin:0; color:#284a39; font-size:20px; }
.device-count { margin-left:5px; color:#51665d; font-size:14px; font-weight:500; vertical-align:middle; }
.panel-heading p { margin:5px 0 0; font-size:13px; color:#51665d; }
.panel-heading :deep(.el-button > span), .phase-actions :deep(.el-button > span) { gap:6px; }
.live-layout { display:grid; grid-template-columns:minmax(0, 1fr); gap:14px; padding:20px 24px; min-width:0; align-items:start; }
.monitor-config h3 { margin:0 0 10px; color:#315d44; font-size:14px; }
.run-card { padding:16px; min-width:0; border:1px solid #dce7e1; border-radius:9px; box-shadow:0 2px 8px rgba(35, 69, 54, .035); }
.run-card:nth-child(even) { background:#f7fbf9; border-color:#cfe1d7; }
.run-card:nth-child(even) .progress-panel { background:#eef7f2; }
.machine-name { display:flex; gap:8px; align-items:center; color:#284a39; }
.machine-name svg { flex-shrink:0; }
.machine-name h3 { margin:0; font-size:16px; overflow-wrap:anywhere; }
.live-state { display:inline-flex; align-items:center; gap:6px; padding:5px 9px; border-radius:20px; background:#f3f6f5; color:#51665d; font-size:12px; font-weight:600; }
.live-state i { width:6px; height:6px; border-radius:50%; background:currentColor; }
.running .live-state, .finished .live-state { background:#edf6ef; color:#126353; }
.conflict .live-state, .error .live-state { background:#fff0e9; color:#af6951; }
.identity { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin:14px 0 8px; }
.identity dt { margin-bottom:4px; color:#51665d; font-size:12px; }
.identity dd { margin:0; color:#315d44; font-weight:600; overflow-wrap:anywhere; }
.identity small { display:block; margin-top:4px; color:#51665d; font-size:11px; font-weight:400; }
.phase-actions { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px 16px; }
.phase-actions p, .detail-note, .run-details p { margin:5px 0; color:#51665d; font-size:12px; line-height:1.6; }
.bind-stage { display:flex; align-items:center; gap:8px; min-width:0; }
.bind-stage .el-select { width:190px; min-width:0; }
.association-warning, .live-error { margin:10px 0 0; padding:9px 12px; border-radius:6px; background:#fff4df; color:#805017; font-size:12px; overflow-wrap:anywhere; }
.live-error { margin:12px 24px 0; }
.progress-panel { margin-top:12px; padding:13px 14px; border-radius:8px; background:#f5faf7; }
.progress-header, .run-timing { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; color:#51665d; font-size:12px; }
.progress-header h4 { margin:0; font-size:13px; }
.progress-header b { color:#315d44; font-size:18px; font-variant-numeric:tabular-nums; }
.run-count { margin:4px 0 8px; color:#51665d; font-variant-numeric:tabular-nums; }
.run-count strong { color:#284a39; font-size:clamp(23px, 4vw, 34px); }
.run-track { overflow:hidden; height:7px; border-radius:8px; background:#e5ede8; }
.run-track span { display:block; height:100%; border-radius:inherit; background:#9daea5; }
.running .run-track span { background:#23876b; }
.run-timing { margin-top:9px; }
.run-timing span { display:inline-flex; align-items:center; gap:5px; }
.run-estimate { display:flex; flex-wrap:wrap; column-gap:14px; row-gap:5px; }
.run-estimate time { color:#315d44; font-weight:600; font-variant-numeric:tabular-nums; }
.run-details { margin-top:12px; padding-top:10px; border-top:1px solid #e5ede8; color:#315d44; font-size:13px; }
.run-details summary { cursor:pointer; font-weight:600; }
.run-details pre { max-height:240px; overflow:auto; padding:12px; border-radius:6px; background:#213c2f; color:#c9dfd1; white-space:pre-wrap; overflow-wrap:anywhere; font-size:12px; }
.live-curve { max-width:700px; margin-top:10px; }
.live-curve svg { width:100%; height:auto; }
.live-curve text { fill:#51665d; font-size:10px; }
.monitor-config { margin:14px 24px 0; padding:16px; background:#f5faf7; border:1px solid #dce7e1; border-radius:8px; }
.monitor-config p { margin:10px 0 0; color:#51665d; font-size:12px; }
.add-monitor, .configured-device { display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; }
.configured-device { margin-top:12px; padding-top:12px; border-top:1px solid #dce7e1; }
.configured-device code { align-self:center; }
.monitor-config label { display:grid; flex:1 1 145px; min-width:0; gap:4px; color:#51665d; font-size:12px; }
.config-actions { display:flex; flex-wrap:wrap; gap:6px; }
.config-actions .el-button + .el-button { margin-left:0; }
.live-empty { margin:0; padding:28px 24px; color:#51665d; font-size:13px; }
@media (max-width:520px) {
  .panel-heading, .live-layout { padding:14px; }
  .run-card { padding:12px; }
  .monitor-config, .live-error { margin-inline:14px; }
  .identity { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
</style>

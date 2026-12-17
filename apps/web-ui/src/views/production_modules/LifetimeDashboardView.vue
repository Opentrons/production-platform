<template>
  <AgingWorkspaceShell active="overview">
    <section class="progress-home" :aria-label="c.title" :aria-busy="loading">
      <header class="progress-heading">
        <div><h2>{{ c.title }}</h2><p>{{ c.count(gripperCount, ot3Count, pipetteCount) }}</p></div>
        <div class="progress-updated">
          <span v-if="refreshedAt">{{ c.updated }} <time :datetime="iso(refreshedAt)">{{ date(refreshedAt) }}</time></span>
          <span>{{ c.refresh }}</span>
        </div>
      </header>
      <p v-if="failed" class="progress-notice" role="status">{{ c.failed }}</p>
      <p v-for="kind in unavailable" :key="kind" class="progress-notice" role="status">{{ c.sourceFailed(typeName(kind)) }}</p>
      <p v-if="loading" class="progress-empty" role="status">{{ c.loading }}</p>
      <div v-else-if="!devices.length" class="progress-empty">
        <p>{{ failed || unavailable.length ? c.pending : c.empty }}</p><p>{{ c.emptyHint }}</p>
        <RouterLink :to="{ name: 'GripperMachineMonitor' }">{{ c.gripperMonitor }}</RouterLink>
        <RouterLink :to="{ name: 'Ot3PmiMonitor' }">{{ c.ot3Monitor }}</RouterLink>
      </div>
      <template v-else>
        <div class="progress-columns" aria-hidden="true"><span>{{ c.device }}</span><span>{{ c.progress }}</span><span>{{ c.completion }}</span></div>
        <article v-for="device in devices" :key="device.device_key" class="progress-device">
          <header class="device-heading">
            <RouterLink v-if="device.detail_route" :to="{ name: device.detail_route }" class="device-name">
              <Cpu v-if="device.device_type === 'gripper'" :size="18" /><Monitor v-else :size="18" />
              {{ typeName(device.device_type) }} · {{ device.name }}<ArrowUpRight :size="13" />
            </RouterLink>
            <strong v-else class="device-name"><Cpu :size="18" />{{ typeName(device.device_type) }} · {{ device.name }}</strong>
            <span v-if="device.device_type !== 'ot3'" class="device-sn">{{ device.sn ? `SN · ${device.sn}` : c.unknownSn }}</span>
            <span class="device-ip">{{ device.ip }}</span>
          </header>
          <div v-for="test in device.tests" :key="test.test_key" class="progress-test">
            <div class="test-description">
              <strong>{{ test.phase || (test.status === 'idle' ? c.statuses.idle : c.unknownStage) }}</strong>
              <div class="test-mode"><span>{{ modeName(test.mode) }}</span><span class="test-status" :class="`status-${test.status}`">{{ statusName(test.status) }}</span></div>
              <span v-if="test.mode === 'peek_burn_in' && test.progress_detail" class="monitor-log">{{ peekStep(test.progress_detail) }}</span>
              <span v-if="device.device_type === 'pipette' && test.error" class="monitor-error">{{ test.error }}</span>
              <span v-if="device.device_type === 'pipette' && test.log_path" class="monitor-log">{{ c.log }} · {{ test.log_path }}</span>
            </div>
            <div class="test-progress" :class="{ 'last-progress': historical(test) }">
              <template v-if="test.percent != null">
                <div class="progress-values"><span><span v-if="historical(test)">{{ c.lastRecord }} · </span>{{ number(test.current_cycle) }} / {{ number(test.target_cycles) }} {{ c.cycles }}</span><strong>{{ test.percent.toFixed(1) }}%</strong></div>
                <span v-if="test.previous_completed_cycles" class="time-note">{{ c.resumedProgress(number(test.previous_completed_cycles), number(test.run_current_cycle ?? null), number(test.run_target_cycles ?? null)) }}</span>
                <div class="progress-track" role="progressbar" :aria-label="`${device.name} · ${modeName(test.mode)} · ${c.progress}`" :aria-valuenow="test.percent" aria-valuemin="0" aria-valuemax="100"><span :style="{ width: `${test.percent}%` }"></span></div>
              </template>
              <span v-else class="muted">{{ c.noProgress }}</span>
            </div>
            <div class="test-time">
              <template v-if="test.status === 'finished' || test.finished_at != null">
                <span class="time-label">{{ test.finished_at && test.completion_time_source === 'result' ? c.actual : c.completion }}</span>
                <time v-if="test.finished_at" class="time-value" :class="{ 'weekend-completion': weekendDay(test.finished_at) }" :datetime="iso(test.finished_at)">{{ date(test.finished_at) }}</time>
                <strong v-else class="time-value">{{ c.statuses.finished }}</strong>
                <span v-if="weekendDay(test.finished_at)" class="time-note weekend-reminder">{{ weekendLabel(test.finished_at) }}</span>
                <span v-if="test.finished_at && test.completion_time_source" class="time-note">{{ c.completionSources[test.completion_time_source] }}</span>
                <span v-if="!test.finished_at" class="time-note">{{ c.noFinishTime }}</span>
              </template>
              <template v-else-if="test.estimated_end != null">
                <span class="time-label">{{ c.estimated }}</span>
                <time class="time-value" :class="{ 'weekend-completion': weekendDay(test.estimated_end), 'urgent-completion': endsWithin24Hours(test.estimated_end, now) || test.estimated_end <= now }" :datetime="iso(test.estimated_end)">{{ date(test.estimated_end) }}</time>
                <span v-if="weekendDay(test.estimated_end)" class="time-note weekend-reminder">{{ weekendLabel(test.estimated_end) }}</span>
                <span v-if="endsWithin24Hours(test.estimated_end, now)" class="time-note ending-soon-reminder">{{ c.endingSoon }}</span>
                <span class="time-note" :class="{ 'time-overdue': test.estimated_end <= now }">{{ remaining(test.estimated_end) }}</span>
                <span class="time-note">{{ estimateName(test.estimate_source) }}</span>
                <span v-if="test.status === 'offline'" class="time-note">{{ c.offlineEstimate }}</span>
                <span v-if="test.status === 'offline' && test.sampled_at" class="time-note">{{ c.lastReceived }} {{ date(test.sampled_at) }}</span>
              </template>
              <template v-else>
                <span class="time-label">{{ c.estimated }}</span>
                <strong class="time-value muted">{{ test.status === 'offline' ? c.restore : test.status === 'idle' || test.status === 'disabled' || test.status === 'stopped' ? '—' : c.pending }}</strong>
                <span v-if="test.sampled_at" class="time-note">{{ c.lastReceived }} {{ date(test.sampled_at) }}</span>
              </template>
            </div>
          </div>
        </article>
      </template>
    </section>
  </AgingWorkspaceShell>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { ArrowUpRight, Cpu, Monitor } from '@lucide/vue'
import { useAppLocale } from '@/i18n'
import { agingOverviewEn, agingOverviewZh } from '@/i18n/locales/agingOverview'
import type { OverviewKind, OverviewTest } from '@/scripts/api/agingOverview'
import { currentTest, endsWithin24Hours, remainingParts, weekendDay } from '@/scripts/modules/aging-validation/overviewModel'
import { useAgingOverview } from '@/scripts/modules/aging-validation/useAgingOverview'
import AgingWorkspaceShell from './AgingWorkspaceShell.vue'

const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingOverviewZh : agingOverviewEn)
const { data, now, loading, failed, refreshedAt } = useAgingOverview()
const collator = new Intl.Collator(undefined, { numeric: true })
const devices = computed(() => (data.value?.devices ?? []).map(device => ({
  ...device, tests: device.tests.map(test => currentTest(test, now.value, data.value?.sample_ttl)),
})).sort((a, b) => a.device_type.localeCompare(b.device_type) || collator.compare(a.name, b.name) || a.ip.localeCompare(b.ip)))
const gripperCount = computed(() => devices.value.filter(d => d.device_type === 'gripper').length)
const ot3Count = computed(() => devices.value.filter(d => d.device_type === 'ot3').length)
const pipetteCount = computed(() => devices.value.filter(d => d.device_type === 'pipette').length)
const unavailable = computed(() => (['gripper', 'ot3', 'pipette'] as OverviewKind[]).filter(kind => data.value?.sources[kind]?.available === false))
const dateFormat = computed(() => new Intl.DateTimeFormat(locale.value, { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }))
const numberFormat = computed(() => new Intl.NumberFormat(locale.value))
function typeName(kind: OverviewKind) { return kind === 'pipette' ? c.value.pipette : kind === 'gripper' ? 'Gripper' : 'OT3' }
function date(at: number) { return dateFormat.value.format(new Date(at * 1000)) }
function iso(at: number) { return new Date(at * 1000).toISOString() }
function weekendLabel(at: number | null) { const day = weekendDay(at); return day ? c.value.weekend[day] : '' }
function number(value: number | null) { return value == null ? '—' : numberFormat.value.format(value) }
function modeName(mode: string | null) { return mode && mode in c.value.modes ? c.value.modes[mode as keyof typeof c.value.modes] : mode || c.value.life }
function peekStep(detail: string) { return detail.startsWith('post-') ? c.value.peekSteps.post : detail.startsWith('final-') ? c.value.peekSteps.final : detail.startsWith('current-check') ? c.value.peekSteps.check : detail.startsWith('cycling') ? c.value.peekSteps.cycling : detail === 'finished' ? c.value.statuses.finished : c.value.peekSteps.initializing }
function statusName(status: string) { return c.value.statuses[status as keyof typeof c.value.statuses] || c.value.statuses.waiting }
function estimateName(source: OverviewTest['estimate_source']) { return source ? c.value.estimates[source] : '' }
function historical(test: OverviewTest) { return !['running', 'waiting', 'finished', 'idle'].includes(test.status) }
function remaining(end: number) {
  if (end <= now.value) return c.value.overdue
  const p = remainingParts(end, now.value)
  return `${c.value.remaining} ${p.days ? `${p.days} ${c.value.days} ` : ''}${p.hours ? `${p.hours} ${c.value.hours} ` : ''}${p.minutes} ${c.value.minutes}`
}
</script>

<style scoped>
.progress-home { min-width:0; padding-top:26px; color:#29453d; }
.progress-heading { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:14px; margin-bottom:22px; }
.progress-heading h2 { margin:0 0 5px; font-size:23px; font-weight:600; }.progress-heading p { margin:0; color:#667d75; font-size:13px; }
.progress-updated { display:flex; flex-direction:column; gap:4px; text-align:right; color:#667d75; font-size:12px; }
.progress-columns,.progress-test { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.1fr) minmax(0,1fr); gap:28px; align-items:center; }
.progress-columns { padding:0 20px 12px; color:#667d75; font-size:12px; }
.progress-device { min-width:0; background:#fff; border:1px solid #dce5df; border-radius:12px; padding:18px 20px; margin-bottom:14px; }
.device-heading { display:flex; align-items:center; flex-wrap:wrap; gap:8px 16px; }.device-name { display:inline-flex; align-items:center; flex-wrap:wrap; gap:7px; color:#29453d; text-decoration:none; font-size:16px; font-weight:600; overflow-wrap:anywhere; }.device-name svg { flex-shrink:0; }.device-sn,.device-ip { font-size:12px; color:#667d75; overflow-wrap:anywhere; }.device-ip { margin-left:auto; }
a:hover { text-decoration:underline; }a:focus-visible { outline:2px solid #177b68; outline-offset:4px; border-radius:2px; }
.progress-test { margin-top:16px; }.progress-test+.progress-test { padding-top:16px; border-top:1px solid #e8eeeb; }
.test-description { min-width:0; display:flex; flex-direction:column; gap:7px; font-size:14px; }.test-description strong { font-weight:600; }.test-mode { display:flex; flex-wrap:wrap; gap:6px; align-items:center; font-size:12px; color:#667d75; }.test-status { padding:2px 7px; border-radius:5px; background:#eef2f0; color:#61786d; }.status-running,.status-finished { background:#eaf4ee; color:#177b68; }.status-offline,.status-waiting,.status-identity_unknown { background:#fbf4e7; color:#94651c; }.status-error,.status-conflict { background:#fff0ec; color:#ab4930; }
.monitor-error { color:#ab4930; overflow-wrap:anywhere; font-size:12px; }.monitor-log { color:#667d75; overflow-wrap:anywhere; font-size:11px; }
.test-progress { min-width:0; }.progress-values { display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:6px; margin-bottom:8px; font-size:12px; font-variant-numeric:tabular-nums; }.progress-values strong { font-weight:600; }.progress-track { height:7px; background:#e5ece8; border-radius:5px; overflow:hidden; }.progress-track>span { display:block; height:100%; background:#177e6b; border-radius:5px; }.last-progress { color:#667d75; }.last-progress .progress-track>span { background:#9aaea4; }
.test-time { display:flex; min-width:0; flex-direction:column; gap:2px; font-variant-numeric:tabular-nums; }.time-label,.time-note { color:#667d75; font-size:12px; overflow-wrap:anywhere; }.time-value { font-size:18px; font-weight:600; overflow-wrap:anywhere; }.time-overdue { color:#ab4930; }.muted { color:#667d75; }.progress-notice { padding:12px 16px; border-radius:8px; color:#94651c; background:#fbf4e7; font-size:13px; }.progress-empty { padding:48px 12px; text-align:center; color:#667d75; font-size:14px; }.progress-empty p { margin:0 0 12px; }.progress-empty a { display:inline-block; margin:8px 12px; color:#177b68; }
.time-value.weekend-completion,.time-value.urgent-completion,.weekend-reminder,.ending-soon-reminder { color:#b54132; }.weekend-reminder,.ending-soon-reminder { font-weight:600; }
@media(max-width:850px) { .progress-columns,.progress-test { gap:16px; grid-template-columns:minmax(0,.9fr) minmax(0,1fr) minmax(0,1fr); }.time-value { font-size:16px; } }
@media(max-width:650px) { .progress-heading { align-items:flex-start; }.progress-updated { text-align:left; }.progress-columns { display:none; }.progress-test { grid-template-columns:1fr; gap:14px; }.progress-device { padding:16px; }.device-ip { margin-left:0; }.test-description { flex-direction:row; flex-wrap:wrap; justify-content:space-between; align-items:baseline; }.test-time { display:grid; grid-template-columns:auto minmax(0,1fr); gap:4px 12px; align-items:baseline; }.time-note { grid-column:1 / -1; }.progress-heading h2 { font-size:21px; } }
</style>

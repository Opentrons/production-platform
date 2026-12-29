<template>
  <section class="parallelism">
    <header>
      <h1>{{ t('layout.nav.parallelism') }}</h1>
      <el-tag round type="info">{{ tr('online', { count: devices.length }) }}</el-tag>
      <el-button class="push" :icon="Edit" :disabled="discovering || !devices.length" @click="openAliasEditor">
        {{ tr('rename') }}
      </el-button>
      <el-button :icon="Refresh" :loading="discovering" :disabled="busy || running" @click="discover">
        {{ tr('discover') }}
      </el-button>
      <el-tooltip :content="tr('history')" placement="bottom">
        <el-button circle :icon="Clock" :aria-label="tr('history')" @click="historyOpen = true" />
      </el-tooltip>
    </header>
    <ParallelismHistory v-model="historyOpen" />
    <el-dialog v-model="editingAlias" :title="tr('rename')" width="min(440px, 94vw)" append-to-body
      :close-on-click-modal="false" :show-close="!savingAlias" :close-on-press-escape="!savingAlias">
      <el-form label-position="top" :disabled="savingAlias" @submit.prevent="saveAlias">
        <el-form-item :label="tr('controller')">
          <el-select v-model="aliasDeviceId" filterable @change="resetAlias">
            <el-option v-for="item in devices" :key="item.device_id" :value="item.device_id" :label="controllerLabel(item)" />
          </el-select>
          <small v-if="aliasDevice">ID: {{ aliasDevice.device_id }} · {{ aliasDevice.ip }}</small>
        </el-form-item>
        <el-form-item :label="tr('alias')" :error="aliasError">
          <el-input v-model="aliasDraft" :placeholder="tr('aliasExample')" :maxlength="40" show-word-limit clearable
            @input="aliasError = ''" />
        </el-form-item>
        <small>{{ tr('aliasHint') }}</small>
      </el-form>
      <template #footer>
        <el-button :disabled="savingAlias" @click="editingAlias = false">{{ tr('cancelAlias') }}</el-button>
        <el-button type="primary" :loading="savingAlias" :disabled="!aliasDevice" @click="saveAlias">{{ tr('saveAlias') }}</el-button>
      </template>
    </el-dialog>
    <el-alert v-if="problem" type="error" :title="problem" show-icon @close="problem = ''" />
    <div class="workspace">
      <aside class="panel">
        <h2>{{ tr('settings') }}</h2>
        <el-form label-position="top" :disabled="locked" @submit.prevent>
          <el-form-item :label="tr('controller')">
            <el-select v-model="address" filterable :placeholder="tr('select')" :loading="discovering" @change="selectDevice">
              <el-option v-for="item in devices" :key="item.device_id" :value="item.ip" :label="controllerLabel(item)" />
            </el-select>
            <div v-if="device" class="identity">
              <el-tag size="small" :type="device.simulated ? 'warning' : 'success'">{{ tr(device.simulated ? 'sim' : 'live') }}</el-tag>
              {{ device.device_id }}
            </div>
            <small v-if="device && device.config_code">{{ device.config_code }} · v{{ device.firmware }}</small>
            <small v-if="!discovering && !devices.length">{{ tr('none') }}</small>
            <small v-else-if="device && !device.configured">{{ tr('config') }}</small>
            <small v-else-if="device && active(device.job_status) && !running">{{ tr('busy') }}</small>
          </el-form-item>
          <el-form-item :label="tr('robot')">
            <div class="row">
              <el-select v-model="form.robot_ip" filterable allow-create default-first-option clearable
                :placeholder="tr('ip')" @change="selectRobot">
                <el-option v-for="robot in robots" :key="robot.ip" :value="robot.ip"
                  :label="[robot.name, robot.ip].filter(Boolean).join(' · ')" />
              </el-select>
              <el-button :icon="Refresh" :loading="scan.scanning" :aria-label="tr('refresh')" :title="tr('refresh')" @click="refreshRobots" />
            </div>
          </el-form-item>
          <el-form-item :label="tr('sn')">
            <el-input v-model.trim="form.robot_sn" maxlength="64" clearable />
          </el-form-item>
          <el-form-item :label="tr('operator')">
            <el-input v-model.trim="form.operator_name" maxlength="80" />
          </el-form-item>
          <el-form-item :label="tr('test')">
            <el-select v-model="form.test">
              <el-option v-for="(name, key) in profiles" :key="key" :value="key" :label="name"
                :disabled="!!device && !device.capabilities.includes(key)" />
            </el-select>
            <small>{{ fixture }}</small>
          </el-form-item>
          <div class="row">
            <span>{{ tr('tries') }}</span>
            <el-radio-group class="push" v-model="form.max_attempts" size="small">
              <el-radio-button v-for="number in [1, 2, 3]" :key="number" :value="number">{{ number }}</el-radio-button>
            </el-radio-group>
          </div>
          <el-button class="launch" type="primary" :icon="VideoPlay" :disabled="!canStart" @click="start">
            {{ tr('start') }}
          </el-button>
        </el-form>
      </aside>

      <main>
        <section class="panel summary">
          <div>
            <span>{{ job?.result?.test ? profiles[job.result.test] : tr('verdict') }}</span>
            <strong :class="verdict">{{ verdict || tr(job?.status ?? 'idle') }}</strong>
          </div>
          <div><span>{{ tr('points') }}</span><strong>{{ rows.length }} / {{ job?.total_points ?? '—' }}</strong></div>
          <div><span>{{ tr('passed') }}</span><strong class="PASS">{{ passed }}</strong></div>
          <div><span>{{ tr('failedCount') }}</span><strong :class="{ FAIL: rows.length > passed }">{{ rows.length - passed }}</strong></div>
        </section>
        <section class="terminal">
          <header>
            <el-icon><Monitor /></el-icon>
            <h2>{{ tr('terminal') }}</h2>
            <span class="status" :class="{ live: running && !disconnected }">{{ tr(job?.status ?? 'idle') }}</span>
            <label class="push"><input type="checkbox" v-model="follow" /> {{ tr('follow') }}</label>
          </header>
          <div class="console" role="log" ref="terminal" @scroll="handleTerminalScroll">
            <div v-if="!lines.length && !job" class="muted">{{ tr('empty') }}</div>
            <div v-if="job" class="meta">{{ device?.alias ? device.alias + ' · ' : '' }}{{ address }} · {{ job.job_id }}</div>
            <div v-if="job?.result" class="meta">{{ job.result.robot_ip }} · {{ job.result.robot_sn }} · {{ job.result.operator_name }}</div>
            <div v-for="(line, index) in lines" :key="index">{{ line }}</div>
            <div v-for="(line, index) in job?.result?.logs" :key="'log' + index">{{ line }}</div>
            <div v-if="job?.error" class="alert">{{ job.error }}</div>
            <div v-if="verdict" :class="verdict">{{ verdict }}</div>
          </div>
          <footer v-if="running">
            <span v-if="disconnected" class="alert">{{ tr('lost') }}</span>
            <el-button v-if="disconnected" size="small" @click="poll()" :disabled="busy">{{ tr('refreshState') }}</el-button>
            <el-button v-if="job?.status === 'paused'" size="small" type="primary" plain :disabled="busy" @click="control('resume')">{{ tr('continue') }}</el-button>
            <el-button v-else-if="job?.status === 'running'" size="small" type="warning" plain :disabled="busy" @click="control('pause')">{{ tr('pause') }}</el-button>
            <el-button class="push" size="small" type="danger" plain :disabled="busy || job?.status === 'cancelling'" @click="control('cancel')">{{ tr('stop') }}</el-button>
          </footer>
        </section>
        <section class="adjust" v-if="job?.status === 'waiting_adjustment'">
          <span>{{ tr('adjust', { diff: adjustment?.toFixed(3) ?? '—' }) }}</span>
          <el-button type="warning" :disabled="busy || disconnected || adjustment == null || adjustment > 0.03" @click="control('confirm')">{{ tr('resume') }}</el-button>
        </section>
        <section class="panel measurements">
          <h2>{{ tr('measurement') }}</h2>
          <el-table :data="rows" size="small" :empty-text="tr('empty')" max-height="365">
            <el-table-column :label="tr('position')" min-width="122">
              <template #default="{ row }">{{ row.mount }} · {{ row.point }} · {{ row.direction.toUpperCase() }}</template>
            </el-table-column>
            <el-table-column :label="tr('values')" min-width="165">
              <template #default="{ row }">{{ row.adjusted_values?.map(format).join(' / ') }}</template>
            </el-table-column>
            <el-table-column :label="tr('diff')" min-width="110" align="right">
              <template #default="{ row }">{{ format(row.difference) }}</template>
            </el-table-column>
            <el-table-column :label="tr('limit')" min-width="110" align="right">
              <template #default="{ row }">{{ format(row.tolerance) }}</template>
            </el-table-column>
            <el-table-column :label="tr('attempts')" prop="attempts" width="84" align="center" />
            <el-table-column :label="tr('verdict')" width="72" align="center">
              <template #default="{ row }"><b :class="row.pass ? 'PASS' : 'FAIL'">{{ row.pass ? 'PASS' : 'FAIL' }}</b></template>
            </el-table-column>
          </el-table>
        </section>
      </main>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Clock, Edit, Monitor, Refresh, VideoPlay } from '@element-plus/icons-vue'
import ParallelismHistory from './ParallelismHistory.vue'
import { isAxiosError } from 'axios'
import { useAppLocale } from '@/i18n'
import { useRobotScanStore } from '@/scripts/stores/robotScan'
import { useAuthStore } from '@/scripts/stores/auth'
import { active, parallelism, profiles, type Controller, type Job, type Parameters } from '@/scripts/modules/test_modules/parallelism'

const { t } = useAppLocale()
const tr = (key: string, params: Record<string, string | number> = {}) => t('parallelism.' + key, params)
const scan = useRobotScanStore()
const auth = useAuthStore()
const robots = computed(() => scan.scanResult?.online_robots ?? [])
const address = ref('')
const historyOpen = ref(false)
const devices = ref<Controller[]>([])
const device = computed(() => devices.value.find(item => item.ip === address.value))
const editingAlias = ref(false)
const savingAlias = ref(false)
const aliasDeviceId = ref('')
const aliasDevice = computed(() => devices.value.find(item => item.device_id === aliasDeviceId.value))
const aliasDraft = ref('')
const aliasError = ref('')
const job = ref<Job>()
const lines = ref<string[]>([])
const problem = ref('')
const busy = ref(false)
const discovering = ref(false)
const disconnected = ref(false)
const follow = ref(true)
const terminal = ref<HTMLElement>()
const form = reactive<Parameters>({
  test: 'z_leveling_test', robot_ip: '', robot_sn: '',
  operator_name: auth.user?.display_name || auth.user?.username || '', max_attempts: 3,
})
const fixture = computed(() => tr(['z_leveling_test', 'ch8_leveling_test'].includes(form.test) ? 'dual' : 'single'))
const rows = computed(() => job.value?.result?.measurements ?? [])
const passed = computed(() => rows.value.filter(row => row.pass).length)
const adjustment = computed(() => job.value?.result?.adjustment_diff_mm)
const verdict = computed(() => {
  const current = job.value
  return current && current.status !== 'cancelled' && ['succeeded', 'failed'].includes(current.status)
    && typeof current.result?.passed === 'boolean'
    ? (current.result.passed ? 'PASS' : 'FAIL') : ''
})
const running = computed(() => active(job.value?.status))
const locked = computed(() => busy.value || discovering.value || running.value)
const validIp = computed(() => /^([0-9]{1,3}\.){3}[0-9]{1,3}$/.test(form.robot_ip)
  && form.robot_ip.split('.').every(part => String(Number(part)) === part && Number(part) <= 255))
const canStart = computed(() => !locked.value && device.value?.configured && !active(device.value.job_status)
  && device.value.capabilities.includes(form.test) && validIp.value && form.robot_ip !== address.value
  && form.robot_sn && form.operator_name)
const format = (value: number) => value.toFixed(3)
const storageKey = 'parallelism:job:' + auth.user?.id
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0
let disposed = false

function log(text: string) {
  lines.value = [...lines.value.slice(-149), new Date().toLocaleTimeString() + '  ' + text]
}

function errorText(error: unknown) {
  const detail = isAxiosError(error) && error.response?.data?.detail
  return typeof detail === 'string' ? detail : tr('problem')
}

function selectRobot(ip: string) {
  form.robot_sn = robots.value.find(robot => robot.ip === ip)?.serial_number ?? ''
}

async function refreshRobots() {
  try { await scan.refreshScan() } catch (error) { problem.value = errorText(error) }
}

function controllerLabel(item: Controller) {
  return [item.alias || item.config_code || item.model, item.ip, item.simulated && tr('sim')].filter(Boolean).join(' · ')
}

function resetAlias() {
  aliasDraft.value = aliasDevice.value?.alias || ''
  aliasError.value = ''
}

function openAliasEditor() {
  aliasDeviceId.value = device.value?.device_id || devices.value[0]?.device_id || ''
  resetAlias()
  editingAlias.value = true
}

async function saveAlias() {
  const current = aliasDevice.value
  if (savingAlias.value || !current) return
  savingAlias.value = true
  try {
    const result = await parallelism.rename(current.device_id, aliasDraft.value.trim())
    current.alias = result.alias
    editingAlias.value = false
    ElMessage.success(tr('aliasSaved'))
  } catch (error) {
    const status = isAxiosError(error) && error.response?.status
    aliasError.value = status === 409 ? tr('aliasTaken') : status === 404 ? tr('aliasOffline') : errorText(error)
  } finally {
    savingAlias.value = false
  }
}

function identity(item: Controller) {
  return item.device_id.toLowerCase()
}

function selectDevice() {
  generation++
  clearTimeout(timer)
  lines.value = []
  problem.value = ''
  disconnected.value = false
  job.value = undefined
  const current = device.value
  if (current?.configured && current.job_id && active(current.job_status)) {
    job.value = { job_id: current.job_id, status: current.job_status as Job['status'] }
    void poll()
  }
}

async function discover() {
  discovering.value = true
  problem.value = ''
  try {
    const selected = device.value && identity(device.value)
    devices.value = await parallelism.devices()
    const match = devices.value.find(item => identity(item) === selected)
    address.value = match?.ip ?? ''
    const saved = sessionStorage.getItem(storageKey)?.split('|')
    const previous = devices.value.find(item => item.configured && identity(item) === saved?.[0])
    if (previous && saved?.[1] && !job.value) {
      address.value = previous.ip
      if (!previous.job_id) previous.job_id = saved[1]
      job.value = { job_id: previous.job_id, status: 'queued' }
      void poll()
    } else if (!device.value) {
      address.value = !selected && devices.value.length === 1 ? devices.value[0].ip : ''
      selectDevice()
    } else if (active(device.value.job_status)) {
      selectDevice()
    }
  } catch (error) {
    problem.value = errorText(error)
  } finally {
    discovering.value = false
  }
}

function update(next: Job) {
  const previous = job.value
  if (!previous || next.status !== previous.status) log(tr(next.status))
  if (next.attempt && (next.point_index !== previous?.point_index || next.attempt !== previous?.attempt)) {
    log(tr('progress', { point: (next.point_index ?? 0) + 1, attempt: next.attempt }))
  }
  for (const point of next.result?.measurements?.slice(previous?.result?.measurements?.length ?? 0) ?? []) {
    log(`${point.mount} ${point.point} ${point.direction} · Δ ${format(point.difference)} mm · ${point.pass ? 'PASS' : 'FAIL'}`)
  }
  job.value = next
  if (device.value) device.value.job_status = next.status
  if (active(next.status)) {
    if (device.value) sessionStorage.setItem(storageKey, identity(device.value) + '|' + next.job_id)
  } else {
    sessionStorage.removeItem(storageKey)
  }
}

async function poll() {
  clearTimeout(timer)
  if (!job.value || disposed || busy.value) return
  const token = ++generation
  try {
    const next = await parallelism.job(address.value, job.value.job_id)
    if (token !== generation) return
    disconnected.value = false
    update(next)
  } catch (error) {
    if (token !== generation) return
    if (isAxiosError(error) && error.response?.status === 404) {
      sessionStorage.removeItem(storageKey)
      job.value = undefined
      problem.value = errorText(error)
      return
    }
    disconnected.value = true
  }
  if (running.value && !disposed) timer = setTimeout(poll, disconnected.value ? 3500 : 1000)
}

async function start() {
  if (!canStart.value || !device.value) return
  const current = device.value
  const params = { ...form }
  busy.value = true
  try {
    await ElMessageBox.confirm(tr(current.simulated ? 'simPrompt' : 'prompt', {
      controller: controllerLabel(current), robot: params.robot_ip, sn: params.robot_sn, test: profiles[params.test], fixture: fixture.value,
    }), tr('start'), { type: 'warning', confirmButtonText: tr('start') })
    if (disposed) return
    const initial = await parallelism.start(current, params)
    job.value = undefined
    lines.value = []
    problem.value = ''
    update(initial)
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      problem.value = isAxiosError(error) && (!error.response || error.response.status >= 500) ? tr('uncertain') : errorText(error)
      devices.value = []
    }
  } finally {
    busy.value = false
    if (running.value) void poll()
  }
}

async function control(action: 'confirm' | 'cancel' | 'pause' | 'resume') {
  if (!job.value || busy.value) return
  busy.value = true
  generation++
  clearTimeout(timer)
  try {
    if (action === 'cancel') await ElMessageBox.confirm(tr('cancelPrompt'), tr('stop'), { type: 'warning' })
    if (disposed) return
    const next = await parallelism.job(address.value, job.value.job_id, action)
    log(tr(action === 'cancel' ? 'cancelSent' : action === 'pause' ? 'pauseSent' : action === 'resume' ? 'continueSent' : 'confirmSent'))
    update(next)
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') problem.value = errorText(error)
  } finally {
    busy.value = false
    if (running.value) void poll()
  }
}

watch([job, follow], async () => {
  await nextTick()
  if (terminal.value && follow.value) terminal.value.scrollTop = terminal.value.scrollHeight
})

function handleTerminalScroll() {
  if (!terminal.value) return
  const distanceFromBottom = terminal.value.scrollHeight - terminal.value.scrollTop - terminal.value.clientHeight
  if (distanceFromBottom > 24) follow.value = false
}
onMounted(() => {
  void discover()
  void scan.loadCachedScan().catch(() => scan.loadFromCache())
})
onUnmounted(() => {
  disposed = true
  generation++
  clearTimeout(timer)
})
</script>

<style scoped>
.parallelism { padding: 22px; color: #243649; max-width: 1560px; margin: auto; }
header, footer, .row, .adjust, .identity { display: flex; gap: 10px; align-items: center; }
header { flex-wrap: wrap; }
.push { margin-left: auto; }
h1, h2 { margin: 0; font-weight: 700; }
h1 { font-size: 21px; }
h2 { font-size: 15px; }
.workspace { display: grid; grid-template-columns: 330px minmax(0,1fr); gap: 18px; margin-top: 18px; align-items: start; }
.panel { background: white; border: 1px solid #dde5ef; border-radius: 10px; padding: 18px; }
aside h2, .measurements h2 { margin-bottom: 16px; }
.row { width: 100%; font-size: 13px; }
.identity, small { color: #68798c; line-height: 1.5; margin-top: 6px; font-size: 12px; }
.identity { width: 100%; flex-wrap: wrap; }
.launch { width: 100%; margin-top: 20px; }
main { display: grid; min-width: 0; gap: 14px; }
.summary { display: grid; grid-template-columns: 1.4fr repeat(3,1fr); font-size: 13px; color: #65798c; gap: 12px; }
.summary strong { display: block; font-size: 19px; color: #243649; margin-top: 6px; }
.terminal { background: #122030; color: #dbebfc; border-radius: 10px; overflow: hidden; font-size: 13px; }
.terminal header, footer { background: #1c3045; padding: 12px 16px; }
.terminal label { display: flex; gap: 6px; align-items: center; }
.console { height: clamp(190px, 32vh, 440px); overflow: auto; padding: 14px 16px; font: 13px/1.8 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
.meta { color: #7dc7ff; }
.muted, .status { color: #aec1d6; }
.status.live, .terminal .PASS { color: #63dfbc; }
.alert, .terminal .FAIL { color: #ff968b; }
.adjust { padding: 14px; background: #fff6e3; color: #925200; font-size: 13px; border-radius: 8px; }
.PASS, .summary .PASS { color: #098367; }
.FAIL, .summary .FAIL { color: #ce403b; }
.measurements { min-width: 0; }
@media (max-width: 1050px) {
  .workspace { grid-template-columns: minmax(0,1fr); }
  .parallelism { padding: 12px; }
  .summary { grid-template-columns: repeat(2,1fr); }
}
</style>

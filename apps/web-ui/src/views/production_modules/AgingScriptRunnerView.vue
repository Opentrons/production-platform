<template>
  <AgingWorkspaceShell active="scripts">
    <div class="scripts-page">
      <header class="page-intro">
        <h2>{{ c.title }}</h2>
        <RouterLink :to="{ name: 'LifetimeDashboard' }" class="overview-link">{{ c.overview }} <ArrowUpRight :size="15" /></RouterLink>
      </header>
      <nav class="script-type-switch" :aria-label="c.testType">
        <button type="button" :class="{ active: !isPmi }" :aria-pressed="!isPmi" :disabled="running || navigating" @click="selectType('gripper')">{{ c.gripperType }}</button>
        <button type="button" :class="{ active: isPmi }" :aria-pressed="isPmi" :disabled="running || navigating" @click="selectType('ot3_pmi')">{{ c.pmiType }}</button>
      </nav>
      <section v-if="isPmi" class="pmi-script-picker" :aria-label="pmiCopy.scriptSelection">
        <div><h3>{{ pmiCopy.scriptSelection }}</h3><p class="hint">{{ pmiCopy.chooseHint }}</p></div>
        <div class="pmi-script-options">
          <button type="button" :class="{ active: presetId === 'pmi-low' }" :aria-pressed="presetId === 'pmi-low'" :disabled="running || navigating" @click="choosePmiPreset('pmi-low')"><strong>{{ pmiCopy.chooseLow }}</strong><code>gantry_z_low_throughput.py</code></button>
          <button type="button" :class="{ active: presetId === 'pmi-high' }" :aria-pressed="presetId === 'pmi-high'" :disabled="running || navigating" @click="choosePmiPreset('pmi-high')"><strong>{{ pmiCopy.chooseHigh }}</strong><code>gantry_z_high_throughput.py</code></button>
        </div>
      </section>
      <div v-if="error" role="alert" class="error-message">{{ error }}</div>
      <section class="script-card editor-card">
        <div class="editor-settings">
          <div class="target-settings">
            <div class="target-heading">
              <h3><Monitor :size="17" />{{ c.targets }}</h3>
              <el-button text :loading="loading" :disabled="running" @click="loadDevices">{{ c.refresh }}</el-button>
            </div>
            <el-select v-model="selectedIps" multiple filterable :placeholder="c.selectDevices" :disabled="running" :aria-label="c.targets">
              <el-option v-for="device in devices" :key="device.ip" :value="device.ip" :label="ot3DeviceLabel(device)" />
            </el-select>
            <p v-if="isLifetime" class="hint">{{ c.devicesHint }}
              <RouterLink :to="{ name: 'GripperMachineMonitor' }" class="monitor-link">{{ c.monitorSettings }}</RouterLink>
            </p>
            <details class="manual-settings">
              <summary>{{ c.customIp }}</summary>
              <div class="manual-ip">
                <el-input v-model="manualIp" placeholder="192.168.6.66" :aria-label="c.customIp" :disabled="running" @keyup.enter="addIp" />
                <el-button :disabled="running" @click="addIp">{{ c.addIp }}</el-button>
              </div>
            </details>
          </div>
          <div class="preset-settings">
            <label>{{ c.preset }}
              <el-select v-model="presetId" :disabled="running" @change="applyPreset">
                <el-option value="lifetime" :label="c.lifetime" />
                <el-option value="pmi-low" :label="pmiCopy.low" /><el-option value="pmi-high" :label="pmiCopy.high" />
                <el-option v-for="item in builtins" :key="item.id" :value="item.id" :label="builtinName(item.id)" />
                <el-option-group v-if="custom.length" :label="c.library">
                  <el-option v-for="item in custom" :key="item.id" :value="item.id" :label="item.name" />
                </el-option-group>
                <el-option value="" :label="c.freeEdit" />
              </el-select>
            </label>
            <label>{{ c.timeout }}
              <el-input-number v-model="timeout" :min="1" :max="300" :disabled="running" controls-position="right" />
            </label>
          </div>
        </div>
        <div v-if="isPmiTest" class="lifetime-parameters">
          <div class="parameter-grid"><label>{{pmiCopy.phase}}<el-select v-model="pmiPhase" :disabled="running"><el-option v-for="stage in pmiStages" :key="stage" :value="stage" :label="stage"/></el-select></label><label>{{pmiCopy.cycles}}<el-input-number v-model="pmiCycles" :min="1" :max="1000000" :disabled="running"/></label></div>
          <p class="hint">{{pmiCopy.defaultCycles}}</p>
          <p class="hint">{{ pmiCopy.startDatesHint }} · {{ presetId === 'pmi-low' ? pmiCopy.lowDuration : pmiCopy.highDuration }}</p>
          <div class="automatic-settings">
            <el-checkbox v-model="pmiAutomatic" :disabled="running">{{ pmiCopy.enable }}</el-checkbox>
            <p class="hint">{{ pmiCopy.hint }}</p>
          </div>
        </div>
        <div v-if="isLifetime" class="lifetime-parameters">
          <h3>{{ c.params }}</h3>
          <div class="parameter-grid">
            <label>{{ c.completedStage }}
              <el-select v-model="completedStage" :disabled="running">
                <el-option value="" :label="c.fromZero" />
                <el-option v-for="stage in completedStageOptions" :key="stage" :value="stage" :label="stage" />
              </el-select>
            </label>
            <label>{{ c.stage }}
              <el-select v-model="phase" :disabled="running">
                <el-option v-for="(stage, index) in progressOptions" :key="stage" :value="stage" :label="stage" :disabled="index <= completedStageIndex" />
              </el-select>
            </label>
            <label>{{ c.cycles }}
              <el-input :model-value="parameters.cycles.toLocaleString(locale)" readonly />
            </label>
            <label>{{ c.runMode }}
              <el-select v-model="runOptions.mode" :disabled="running">
                <el-option value="robot" :label="c.robotMode" />
                <el-option value="rig" :label="c.rigMode" />
              </el-select>
            </label>
            <label>{{ c.force }} (N)<el-input-number v-model="runOptions.force" :min="1" :max="100" :step-strictly="true" :disabled="running" controls-position="right" /></label>
            <label>{{ c.slot }}<el-input-number v-model="runOptions.slot" :min="1" :max="12" :disabled="running" controls-position="right" /></label>
            <label>{{ c.height }} (mm)<el-input-number v-model="runOptions.height" :min="1" :max="500" :step-strictly="true" :disabled="running" controls-position="right" /></label>
            <label>{{ c.batchId }}<el-input v-model="batchId" maxlength="32" :placeholder="c.batchPlaceholder" :disabled="running" /></label>
            <el-checkbox v-model="runOptions.fast" :disabled="running">{{ c.fast }}</el-checkbox>
          </div>
          <p class="hint">{{ c.cyclesBasis }}</p>
          <div class="automatic-settings">
            <el-checkbox v-model="automatic" :disabled="running">{{ autoCopy.enable }}</el-checkbox>
            <template v-if="automatic">
              <p class="hint">{{ autoCopy.hint }}</p>
              <el-input v-model="autoFolder" :placeholder="autoCopy.folder" :aria-label="autoCopy.folder" :disabled="running" />
            </template>
          </div>
        </div>
        <div id="aging-command-editor" class="command-section">
          <label for="aging-command-input" class="editor-label">{{ isLifetime || isPmiTest ? c.testCommand : c.command }}</label>
          <p class="hint variable-hint">{{ c.variables }}</p>
          <el-input id="aging-command-input" v-model="command" type="textarea" :rows="isLifetime || isPmiTest ? 3 : 8" maxlength="20000" show-word-limit :disabled="running" :readonly="isLifetime || isPmiTest" class="command-editor" @keydown.ctrl.enter.prevent="execute" @keydown.meta.enter.prevent="execute" />
        </div>
        <p v-if="isLifetime && templateDirty" role="status" class="parameters-changed">{{ c.parametersChanged }}</p>
        <div class="execute-row">
          <el-button type="primary" size="large" :loading="running" :disabled="!selectedIps.length || !command.trim() || running || navigating || (isLifetime && templateDirty)" @click="execute"><Terminal :size="16" />{{ running ? c.executing : c.execute }}</el-button>
          <span v-if="!isLifetime && !isPmiTest" class="shortcut">{{ c.shortcut }}</span>
        </div>
        <p v-if="isLifetime" class="hint">{{ c.managedHint }}</p>
      </section>
      <section v-if="results.length" class="script-card"><h3>{{ c.result }} <small>{{ results.filter(r => r.success).length }} / {{ results.length }}</small></h3><article v-for="(result, index) in results" :key="index" class="result-block" :class="{ failed: !result.success }"><div class="result-heading"><strong>{{ result.name || result.ip }} <code>{{ result.ip }}</code></strong><el-tag :type="result.success ? 'success' : 'danger'">{{ result.success ? c.success : c.failed }}</el-tag></div><div class="result-meta"><span>{{ c.exit }}: {{ result.exit_code ?? '—' }}</span><span>{{ c.duration }}: {{ result.duration_ms ?? '—' }} ms</span><span v-if="result.output_truncated">{{ c.truncated }}</span></div><p v-if="result.timed_out" class="error-message">{{ c.timedOut }}</p><p v-if="result.error" class="error-message">{{ resultError(result.error) }}</p><details><summary>{{ c.command }}</summary><pre>{{ result.command }}</pre></details><h4>{{ c.stdout }}</h4><pre>{{ result.stdout || c.noOutput }}</pre><template v-if="result.stderr"><h4>{{ c.stderr }}</h4><pre class="stderr">{{ result.stderr }}</pre></template></article></section>
      <Ot3PmiAutomationPanel v-if="isPmi" :source="typeof route.query.source==='string' ? route.query.source : undefined" />
      <LifetimeAutomationPanel v-else />
      <section class="script-card"><div class="target-heading library-heading"><div><h3>{{ c.library }}</h3><p class="hint">{{ c.libraryHint }}</p></div><el-button :disabled="running" @click="editTemplate()">{{ c.addScript }}</el-button></div><el-table :data="custom"><el-table-column :label="c.name" prop="name" min-width="150" /><el-table-column :label="c.tag" width="110"><template #default="{ row }">{{ row.tag === 'risk' ? c.risk : c.general }}</template></el-table-column><el-table-column :label="c.command" min-width="250"><template #default="{ row }"><code class="command-preview">{{ row.command }}</code></template></el-table-column><el-table-column :label="c.description" prop="description" min-width="170" /><el-table-column width="185"><template #default="{ row }"><el-button link type="primary" :disabled="running" @click="presetId = row.id; applyPreset()">{{ c.use }}</el-button><el-button link type="primary" :disabled="running" @click="editTemplate(row)">{{ c.edit }}</el-button><el-button link type="danger" :disabled="running" @click="deleteTemplate(row)">{{ c.remove }}</el-button></template></el-table-column></el-table></section>
      <section v-if="history.length" class="script-card"><h3>{{ c.history }}</h3><el-table :data="history"><el-table-column prop="ip" label="OT3 IP" min-width="140" /><el-table-column :label="c.command" min-width="250"><template #default="{ row }"><code class="command-preview">{{ row.command }}</code></template></el-table-column><el-table-column :label="c.result" width="100"><template #default="{ row }">{{ row.success ? c.success : c.failed }}</template></el-table-column><el-table-column :label="c.exit" prop="exit_code" width="90" /></el-table></section>
    </div>
    <el-dialog v-model="dialogOpen" :title="c.editTitle" width="min(650px, 94vw)"><div class="template-form"><label>{{ c.name }}<el-input v-model="form.name" maxlength="80" /></label><label>{{ c.tag }}<el-select v-model="form.tag"><el-option value="general" :label="c.general" /><el-option value="risk" :label="c.risk" /></el-select></label><label>{{ c.command }}<el-input v-model="form.command" type="textarea" :rows="10" maxlength="20000" /></label><label>{{ c.description }}<el-input v-model="form.description" type="textarea" :rows="2" maxlength="500" /></label></div><template #footer><el-button @click="dialogOpen = false">{{ c.cancel }}</el-button><el-button type="primary" :loading="saving" @click="saveTemplate">{{ c.save }}</el-button></template></el-dialog>
    <el-dialog v-model="confirmOpen" :title="c.confirmTitle" width="min(760px, 94vw)"><p>{{ c.confirm }}</p><p v-if="pending?.automaticRun">{{ pending.automaticRun.automatic ? autoCopy.hint : c.managedHint }}</p><el-checkbox v-if="pending?.pmiRun" v-model="pmiAutomatic">{{ pmiCopy.enable }}</el-checkbox><p v-if="pending?.pmiRun" class="hint">{{ pmiCopy.hint }}</p><ul><li v-for="ip in pending?.ips || []" :key="ip">{{ ot3DeviceLabel(devices.find(d => d.ip === ip) ?? { name: '', ip }) }}</li></ul><pre class="confirmation-command">{{ pending?.command }}</pre><template #footer><el-button @click="confirmOpen = false; pending = null">{{ c.cancel }}</el-button><el-button type="primary" @click="submit">{{ c.confirmRun }}</el-button></template></el-dialog>
  </AgingWorkspaceShell>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { pmiApi } from '@/scripts/api/ot3Pmi'
import Ot3PmiAutomationPanel from '@/components/Ot3PmiAutomationPanel.vue'
import {pmiScript,pmiStages} from '@/scripts/modules/ot3-pmi/scriptModel'
import {pmiAutomationZh,pmiAutomationEn} from '@/i18n/locales/pmiAutomation'
import { ElMessageBox } from 'element-plus'
import { ArrowUpRight, Monitor, Terminal } from '@lucide/vue'
import LifetimeAutomationPanel from '@/components/LifetimeAutomationPanel.vue'
import { createApiClient } from '@/scripts/api/http'
import { automationZh,automationEn } from '@/i18n/locales/automation'
import AgingWorkspaceShell from './AgingWorkspaceShell.vue'
import { useAppLocale } from '@/i18n'
import { agingScriptsZh, agingScriptsEn } from '@/i18n/locales/agingScripts'
import { agingLiveApi, type AgingLiveDevice, type AgingOt3Device } from '@/scripts/api/agingLive'
import { ot3DeviceLabel } from '@/scripts/modules/aging-validation/liveModel'
import { agingScriptsApi, type AgingScript, type AgingScriptResult } from '@/scripts/api/agingScripts'
import { planFor, progressOptions } from '@/scripts/modules/aging-validation/uploadPlan'
import { lifetimeScript, scriptRequestKey, type LifetimeMode } from '@/scripts/modules/aging-validation/scriptModel'
const route = useRoute()
const router = useRouter()
const isPmi = route.query.test_type === 'ot3_pmi'
const initialPreset = isPmi ? (route.query.preset === 'pmi-high' ? 'pmi-high' : 'pmi-low') : 'lifetime'
const navigating = ref(false)
const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingScriptsZh : agingScriptsEn)
const automatic=ref(false),autoFolder=ref('')
const autoCopy=computed(()=>locale.value==='zh-CN'?automationZh:automationEn)
const autoApi=createApiClient(15000)
const registeredDevices = ref<AgingOt3Device[]>([]), manualDevices = ref<AgingOt3Device[]>([])
const devices = computed(() => [...registeredDevices.value, ...manualDevices.value])
const selectedIps = ref<string[]>([]), manualIp = ref(''), loading = ref(false), running = ref(false), saving = ref(false), error = ref('')
const builtins = ref<AgingScript[]>([]), custom = ref<AgingScript[]>([]), history = ref<AgingScriptResult[]>([]), results = ref<AgingScriptResult[]>([])
const presetId = ref(initialPreset)
let lastAppliedPreset: string = initialPreset
const pmiCopy=computed(()=>locale.value==='zh-CN'?pmiAutomationZh:pmiAutomationEn)
const isPmiTest=computed(()=>isPmi && ['pmi-low','pmi-high'].includes(presetId.value))
const pmiPhase=ref('1/4 Lifetime'),pmiCycles=ref(12500),pmiAutomatic=ref(true)
const isLifetime = computed(() => presetId.value === 'lifetime')
const timeout = ref(30)
const phase = ref(progressOptions[0])
const completedStage = ref('')
const batchId = ref('')
const completedStageIndex = computed(() => progressOptions.indexOf(completedStage.value))
const completedStageOptions = computed(() => progressOptions.slice(0, progressOptions.indexOf(phase.value)))
const runOptions = ref({ mode: 'robot' as LifetimeMode, force: 20, slot: 5, height: 145, fast: true })
const parameters = computed(() => ({
  ...runOptions.value,
  cycles: planFor(phase.value, completedStage.value).currentCycles,
}))
const command = ref(isPmi ? pmiScript(initialPreset === 'pmi-high' ? 'high_throughput_1000' : 'low_throughput', pmiCycles.value, pmiPhase.value, pmiAutomatic.value) : lifetimeScript(parameters.value, phase.value, completedStage.value, batchId.value.trim()))
const templateDirty = ref(false)
watch([parameters, phase, completedStage, batchId], () => {
  if (presetId.value === 'lifetime') { templateDirty.value = true; generate() }
}, { flush: 'sync' })
const dialogOpen = ref(false), confirmOpen = ref(false), form = ref({ id: '', name: '', command: '', description: '', tag: 'general' as 'general'|'risk' })
type Execution = {
  test_type: 'gripper' | 'ot3_pmi'
  request_key: string
  ips: string[]
  command: string
  timeout: number
  progress: string
  pmiRun?: {mode:'low_throughput'|'high_throughput_1000';phase:string;cycles:number;automatic:boolean}
  automaticRun?: typeof parameters.value & { completed_stage: string; subfolder: string; batch_id: string; automatic: boolean }
}
const pending = ref<Execution|null>(null)
let disposed = false
function builtinName(id: string) { return ({ date: c.value.date, identity: c.value.identity, log: c.value.log, process: c.value.process })[id] || id }
function resultError(code: string) { return c.value.errors[code as keyof typeof agingScriptsZh.errors] || code }
async function loadDevices() {
  loading.value = true
  try {
    const { data } = await (isPmi ? pmiApi.snapshot() : agingLiveApi.snapshot())
    if (disposed) return
    const registered = new Set(data.devices.map(device => device.ip))
    manualDevices.value = manualDevices.value.filter(device => !registered.has(device.ip))
    registeredDevices.value = data.devices
    if (!selectedIps.value.length && typeof route.query.ip === 'string') selectedIps.value = [route.query.ip]
    selectedIps.value = selectedIps.value.filter(ip => devices.value.some(device => device.ip === ip))
  } catch { error.value = c.value.error } finally { loading.value = false }
}
async function loadLibrary() { const response = await agingScriptsApi.list(); if (disposed) return; builtins.value = response.data.builtin_commands; custom.value = response.data.custom_commands }
async function loadHistory() { const response = await agingScriptsApi.history(); if (!disposed) history.value = response.data }
function addIp() {
  const ip = manualIp.value.trim(), parts = ip.split('.')
  if (parts.length !== 4 || parts.some(s => !/^\d{1,3}$/.test(s) || Number(s) > 255 || String(Number(s)) !== s)) { error.value = c.value.invalidIp; return }
  if (!devices.value.some(d => d.ip === ip)) manualDevices.value.push({ ip, name: ip })
  if (!selectedIps.value.includes(ip)) selectedIps.value.push(ip)
  manualIp.value = ''; error.value = ''
}
async function selectType(type: 'gripper'|'ot3_pmi', preset?: string) {
  if (running.value || navigating.value) return
  if (type === (isPmi ? 'ot3_pmi' : 'gripper')) return
  navigating.value = true
  try {
    // Changing type remounts this page; use the target type's devices and source.
    const failure = await router.push({ name: 'AgingScriptRunner', query: { test_type: type, preset: preset || (type === 'ot3_pmi' ? 'pmi-low' : 'lifetime') } })
    if (failure) { presetId.value = lastAppliedPreset; error.value = c.value.error }
  } catch { presetId.value = lastAppliedPreset; error.value = c.value.error }
  finally { navigating.value = false }
}
function choosePmiPreset(id: 'pmi-low'|'pmi-high') {
  if (running.value || navigating.value) return
  presetId.value = id
  applyPreset()
}
function applyPreset() {
  if (['pmi-low','pmi-high'].includes(presetId.value) && !isPmi) { void selectType('ot3_pmi', presetId.value); return }
  if (presetId.value === 'lifetime' && isPmi) { void selectType('gripper', 'lifetime'); return }
  lastAppliedPreset = presetId.value
  if (isLifetime.value) {
    generate()
    return
  }
  if(isPmiTest.value){command.value=pmiScript(presetId.value==='pmi-low'?'low_throughput':'high_throughput_1000',pmiCycles.value,pmiPhase.value,pmiAutomatic.value);return}
  const preset = [...builtins.value, ...custom.value].find(item => item.id === presetId.value)
  if (preset) command.value = isPmi && preset.id === 'log' ? 'tail -n 80 /data/logs/gantry_z_low_throughput.log; tail -n 80 /data/logs/gantry_z_high_throughput.log' : isPmi && preset.id === 'process' ? 'ps -eo pid,etime,args | grep \'[g]antry_z_\'' : preset.command
}
watch([pmiPhase,pmiCycles,pmiAutomatic],()=>{if(isPmiTest.value)applyPreset()})
function generate() {
  try {
    command.value = lifetimeScript(parameters.value, phase.value, completedStage.value, batchId.value.trim())
    templateDirty.value = false
    error.value = ''
  } catch {
    error.value = c.value.errors.invalid_parameters
  }
}
function execute() {
  if (running.value || navigating.value || confirmOpen.value) return
  if (!selectedIps.value.length || !command.value.trim()) { error.value = c.value.emptyDevices; return }
  if (presetId.value === 'lifetime' && templateDirty.value) { error.value = c.value.parametersChanged; return }
  const automaticRun = presetId.value === 'lifetime'
    ? { ...parameters.value, completed_stage: completedStage.value, subfolder: automatic.value ? autoFolder.value : '', batch_id: batchId.value.trim(), automatic: automatic.value }
    : undefined
  pending.value = {
    test_type: isPmi ? 'ot3_pmi' : 'gripper',
    request_key: scriptRequestKey(),
    ips: [...selectedIps.value],
    command: automaticRun ? lifetimeScript(automaticRun, phase.value, automaticRun.completed_stage, automaticRun.batch_id) : command.value.trim(),
    timeout: timeout.value,
    progress: isPmi ? '' : phase.value,
    automaticRun,
    pmiRun:isPmiTest.value ? {mode:presetId.value==='pmi-low'?'low_throughput':'high_throughput_1000',phase:pmiPhase.value,cycles:pmiCycles.value,automatic:pmiAutomatic.value}:undefined,
  }
  const preset = custom.value.find(item => item.id === presetId.value)
  if (isPmiTest.value || command.value.includes('hardware_testing.scripts.gantry_z_') || presetId.value === 'lifetime' || preset?.tag === 'risk' || command.value.includes('hardware_testing.scripts.gripper_lifetime_test')) confirmOpen.value = true
  else void submit()
}
async function submit() {
  if (!pending.value || running.value) return
  const { automaticRun, pmiRun, ...request } = pending.value
  if (pmiRun) pmiRun.automatic = pmiAutomatic.value
  confirmOpen.value = false
  running.value = true
  error.value = ''
  results.value = []
  try {
    if (automaticRun) {
      await autoApi.post('/production/aging-validation/ot3/automation', {
        ...automaticRun,
        request_key: request.request_key,
        ips: request.ips,
        phase: request.progress,
      })
      window.dispatchEvent(new Event('aging-automation-created'))
      return
    }
    if(pmiRun){
      await pmiApi.launch({request_key:request.request_key,ips:request.ips,...pmiRun})
      window.dispatchEvent(new Event('ot3-pmi-automation-created'))
      return
    }
    const response = await agingScriptsApi.execute(request)
    if (!disposed) {
      results.value = response.data.results
      await loadHistory()
    }
  } catch {
    if (!disposed) error.value = c.value.error
  } finally {
    running.value = false
    pending.value = null
  }
}
function editTemplate(item?: AgingScript) { form.value = item ? { id: item.id, name: item.name, command: item.command, description: item.description, tag: item.tag } : { id: '', name: '', command: command.value, description: '', tag: presetId.value === 'lifetime' ? 'risk' : 'general' }; dialogOpen.value = true }
async function saveTemplate() { saving.value = true; try { await agingScriptsApi.save({ ...form.value, id: form.value.id || undefined }); await loadLibrary(); dialogOpen.value = false } catch { error.value = c.value.error } finally { saving.value = false } }
async function deleteTemplate(item: AgingScript) { try { await ElMessageBox.confirm(c.value.removeConfirm, item.name, { confirmButtonText: c.value.remove, cancelButtonText: c.value.cancel }); await agingScriptsApi.remove(item.id); await loadLibrary() } catch (exception) { if (exception !== 'cancel' && exception !== 'close') error.value = c.value.error } }
onMounted(async () => { const outcomes = await Promise.allSettled([loadDevices(), loadLibrary(), loadHistory()]); if (!disposed && outcomes.some(result => result.status === 'rejected')) error.value = c.value.error })
onUnmounted(() => { disposed = true })
</script>

<style scoped>
.scripts-page { padding:24px 0; }
.script-type-switch { display:flex; gap:8px; padding:5px; margin-bottom:18px; width:fit-content; max-width:100%; background:#e7eeea; border-radius:10px; }
.script-type-switch button { border:0; padding:11px 20px; border-radius:7px; background:transparent; color:#61786d; font:inherit; font-size:14px; cursor:pointer; }
.script-type-switch button.active { background:#fff; color:#177b68; font-weight:600; box-shadow:0 1px 4px #29483b14; }
.pmi-script-picker { padding:20px 24px; margin-bottom:20px; border:1px solid #d6e5dc; border-radius:12px; background:#fff; }
.pmi-script-picker h3 { margin-bottom:4px; }.pmi-script-picker .hint { margin-top:4px; }
.pmi-script-options { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr)); gap:12px; margin-top:16px; }
.pmi-script-options button { display:grid; gap:8px; text-align:left; padding:16px; border:1px solid #dce7e0; border-radius:9px; background:#f8faf9; color:#365848; cursor:pointer; }
.pmi-script-options button.active { border-color:#177b68; background:#edf7f1; box-shadow:inset 0 0 0 1px #177b68; }
.pmi-script-options code { font-size:12px; overflow-wrap:anywhere; color:#61786d; }
.script-type-switch button:disabled,.pmi-script-options button:disabled { cursor:wait; opacity:.65; }
.script-type-switch button:focus-visible,.pmi-script-options button:focus-visible { outline:2px solid #177b68; outline-offset:2px; }
.page-intro, .target-heading { display:flex; align-items:center; justify-content:space-between; gap:12px; }
.page-intro { margin-bottom:16px; }
.page-intro h2 { margin:0; color:#22343c; font-size:24px; }
.overview-link { display:inline-flex; align-items:center; gap:6px; color:#177b68; text-decoration:none; font-size:13px; }
.overview-link:hover { text-decoration:underline; }
.monitor-link { color:#177b68; }
.script-card { min-width:0; margin-bottom:20px; padding:22px 24px; border:1px solid #dfe7e4; border-radius:12px; background:#fff; }
h3 { display:flex; align-items:center; gap:8px; margin:0 0 14px; color:#263e35; font-size:15px; font-weight:600; }
h3 small { color:#62786e; font-size:12px; font-weight:400; }
.target-heading h3 { margin:0; }
.target-heading .el-button { padding-inline:6px; }
.library-heading { margin-bottom:14px; }
.editor-settings { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; gap:24px; margin-bottom:20px; }
.target-settings { min-width:0; }
.target-settings .el-select { width:100%; }
.preset-settings { display:grid; grid-template-columns:minmax(0,1fr) minmax(108px,auto); align-items:end; gap:12px; padding-top:6px; }
.preset-settings .el-input-number { width:100%; }
.manual-settings { margin-top:8px; }
.manual-settings summary { width:fit-content; color:#177b68; font-size:13px; }
.manual-ip { display:flex; gap:8px; margin-top:9px; max-width:320px; }
.hint { margin:8px 0 0; color:#51665d; font-size:12px; line-height:1.6; }
label { display:flex; flex-direction:column; gap:8px; min-width:0; color:#314941; font-size:13px; font-weight:500; }
.lifetime-parameters { padding:16px 18px 12px; border:1px solid #dce9e1; border-radius:9px; background:#f5faf7; }
.parameter-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); align-items:end; gap:14px; }
.parameter-grid .el-input-number { width:100%; }
.automatic-settings { margin-top:12px; padding-top:7px; border-top:1px solid #dce9e1; }
.automatic-settings .hint { margin:0; }
.automatic-settings .el-input { max-width:360px; margin-top:8px; }
.command-section { margin-top:16px; }
.editor-label { font-weight:600; }
.variable-hint { margin:6px 0 10px; }
.command-editor :deep(textarea) { padding:12px; background:#f8fbf9; color:#2c4b37; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; line-height:1.6; }
.parameters-changed { margin:12px 0 0; color:#805017; font-size:13px; line-height:1.5; }
.execute-row { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-top:16px; }
.execute-row .el-button + .el-button { margin-left:0; }
.execute-row :deep(.el-button > span) { display:flex; align-items:center; gap:8px; }
.shortcut { color:#51665d; font-size:12px; }
.result-block { border:1px solid #d8e8de; border-radius:8px; margin-top:15px; padding:18px; background:#fcfefd; }.result-block.failed { border-color:#ebd4cc; }.result-heading { display:flex; align-items:center; justify-content:space-between; gap:15px; }.result-heading strong { color:#42674e; font-size:13px; }.result-heading code { color:#81968a; margin-left:8px; font-size:11px; font-weight:400; }.result-meta { display:flex; flex-wrap:wrap; gap:20px; margin:13px 0; font-size:11px; color:#83978a; }pre { white-space:pre-wrap; word-break:break-word; max-height:340px; overflow:auto; padding:15px; border-radius:6px; background:#203b2d; color:#cee3d5; font-size:11px; line-height:1.8; }.stderr { background:#fff1ea; color:#ab6350; }h4 { color:#6d8775; font-size:11px; font-weight:500; margin:15px 0 8px; }details { color:#83988b; font-size:11px; }summary { cursor:pointer; }.command-preview { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:11px; color:#587460; }.error-message { background:#fff0e9; color:#af6951; border-radius:6px; padding:12px 16px; font-size:12px; margin-bottom:18px; }.template-form { display:flex; flex-direction:column; gap:17px; }.confirmation-command { max-height:360px; }
@media (max-width: 860px) {
  .editor-settings { grid-template-columns:minmax(0,1fr); gap:16px; }
  .preset-settings { padding-top:0; }
  .parameter-grid { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
@media (max-width: 520px) {
  .script-card { padding:16px; }
  .lifetime-parameters { padding-inline:12px; }
  .preset-settings { grid-template-columns:minmax(0,1fr); }
  .preset-settings .el-input-number { max-width:150px; }
}
</style>

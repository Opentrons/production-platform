<template>
  <AgingWorkspaceShell active="upload">
    <div class="upload-workspace">
      <div class="source-row"><div><Table2 :size="17" /><strong>Gripper PMI Lifetime</strong><a v-if="targetUrl" :href="targetUrl" target="_blank" rel="noopener noreferrer">{{ c.openSheet }}<ArrowUpRight :size="14" /></a></div><button type="button" class="text-button" :aria-expanded="sourceOpen" @click="sourceOpen = !sourceOpen">{{ c.sourceSettings }}<Settings2 :size="14" /></button></div>
      <section v-if="sourceOpen" class="source-config"><label>{{ c.source }}<input :value="targetUrl" readonly :aria-label="c.source" /></label><p>{{ c.fixedSource }}</p></section>
      <div v-if="configError" role="alert" class="configuration-error">{{ c.sourceFailed }}<button type="button" class="text-button" @click="loadConfig">{{ c.retry }}</button></div>
      <section class="folder-panel">
        <div class="folder-heading">
          <div><h2>{{ c.folderTitle }}</h2><p>{{ c.folderIntro }}</p></div>
          <div class="folder-actions">
            <label class="secondary-button local-picker" :class="{ disabled: submitting }"><FolderPlus :size="16" />{{ c.localFolder }}<input type="file" multiple webkitdirectory :disabled="submitting" @change="chooseFolder" /></label>
            <button type="button" class="secondary-button" :aria-expanded="serverOpen" :disabled="submitting || scanning || ot3Loading" @click="toggleServerBrowser">
              <FolderOpen :size="16" />{{ c.serverFolder }}
            </button>
            <button type="button" class="secondary-button" :aria-expanded="ot3Open" :disabled="submitting || scanning || ot3Loading" @click="toggleOt3Browser">
              <Monitor :size="16" />{{ c.ot3Folder }}
            </button>
          </div>
        </div>
        <div v-if="serverOpen" class="server-browser"><strong>{{ c.serverRoot }} / {{ serverPath === '.' ? '' : serverPath }}</strong><div class="server-actions"><button class="text-button" :disabled="!serverPath || serverPath === '.' || scanning || submitting" @click="browseServer(serverPath.split('/').slice(0, -1).join('/'))">{{ c.parent }}</button><button class="secondary-button" :disabled="scanning || submitting" @click="scanServer(serverPath)">{{ scanning ? c.scanning : c.scan }}</button></div><div class="server-folders"><button v-for="folder in serverFolders" :key="folder.path" class="text-button" :disabled="scanning || submitting" @click="browseServer(folder.path)"><FolderOpen :size="14" />{{ folder.name }}<ChevronRight :size="13" /></button><p v-if="!serverFolders.length">{{ c.noFolders }}</p></div></div>
        <div v-if="ot3Open" class="server-browser ot3-browser">
          <div class="ot3-browser-header">
            <label class="ot3-device">{{ c.ot3Device }}<el-select v-model="ot3Ip" filterable :disabled="submitting || scanning || ot3Loading" :aria-label="c.ot3Device" @change="selectOt3Device">
              <el-option v-for="device in ot3Devices" :key="device.ip" :value="device.ip" :label="ot3DeviceLabel(device)" />
            </el-select></label>
            <el-button :loading="ot3Loading" :disabled="submitting || scanning" @click="loadOt3Devices()">{{ c.ot3Refresh }}</el-button>
          </div>
          <p v-if="ot3Ip" class="folder-empty">{{ selectedOt3Sn ? c.ot3SnMatched(selectedOt3Sn) : c.ot3SnUnknown }}</p>
          <p v-if="ot3Error" class="ot3-error" role="alert">{{ ot3Error }}</p>
          <p v-else-if="!ot3Devices.length && !ot3Loading" class="folder-empty">
            {{ c.ot3Empty }} <RouterLink :to="{ name: 'GripperMachineMonitor' }">{{ c.deviceDetails }}</RouterLink>
          </p>
          <template v-if="ot3Ip">
            <div class="ot3-directory">
              <code>{{ ot3DisplayPath(ot3Path) }}</code>
              <div class="server-actions">
                <button type="button" class="text-button" :disabled="ot3Path === '.' || scanning || submitting || ot3Loading || !ot3DirectoryReady" @click="browseOt3(ot3Path.split('/').slice(0, -1).join('/'))">{{ c.parent }}</button>
                <button type="button" class="secondary-button" :disabled="scanning || submitting || ot3Loading || !ot3DirectoryReady" @click="scanOt3(ot3Ip, ot3Path)">{{ scanning ? c.scanning : c.scan }}</button>
              </div>
            </div>
            <div v-if="ot3DirectoryReady" class="server-folders">
              <button v-for="folder in ot3Folders" :key="folder.path" type="button" class="text-button" :disabled="scanning || submitting || ot3Loading" @click="browseOt3(folder.path)">
                <FolderOpen :size="14" />{{ folder.name }}<ChevronRight :size="13" />
              </button>
              <p v-if="!ot3Folders.length">{{ c.noFolders }}</p>
            </div>
          </template>
        </div>
        <p v-if="!folders.length" class="folder-empty">{{ c.folderOptionalHint }}</p>
        <div v-for="folder in folders" :key="folder.id" class="folder-entry">
          <FolderOpen :size="17" />
          <div><strong>{{ folder.label }}</strong><small>{{ c.scanned }} {{ folder.files.length }}<template v-if="folder.kind !== 'ot3' && groups.some(group => group.uploadMode === 'matched')"> · {{ c.unrecognized }} {{ folder.files.filter(file => !file.identity).length }}</template><template v-else-if="!folder.files.length"> · {{ c.ot3NoCsv }}</template></small></div>
          <button v-if="folder.kind === 'server'" type="button" class="text-button" :disabled="submitting || scanning || ot3Loading" @click="scanServer(folder.id.slice(7))">{{ c.rescan }}</button>
          <button v-if="folder.kind === 'ot3'" type="button" class="text-button" :disabled="submitting || scanning || ot3Loading" @click="scanOt3(folder.ip, folder.directory)">{{ c.rescan }}</button>
          <button type="button" class="remove-button" :disabled="submitting || scanning" :aria-label="c.removeFolder" @click="folders = folders.filter(f => f.id !== folder.id)"><X :size="15" /></button>
        </div>
      </section>
      <div class="upload-heading"><div><h2>{{ c.multiSn }}</h2><p>{{ c.uploadIntro }}</p><p>{{ settingsSaveFailed ? c.deviceSettingsSaveFailed : c.deviceSettingsSaved }}</p></div><div class="folder-actions"><button class="secondary-button" :disabled="submitting" @click="bulkOpen = !bulkOpen"><ListPlus :size="16" />{{ c.bulkSn }}</button><button class="secondary-button" :disabled="submitting" @click="addGroup()"><Plus :size="16" />{{ c.addDevice }}</button></div></div>
      <section v-if="bulkOpen" class="bulk-panel"><label>{{ c.bulkHint }}<textarea v-model="bulkText" rows="3" :disabled="submitting" placeholder="GRP123&#10;GRP456" /></label><div class="bulk-settings"><label>{{ c.commonProgress }}<el-select v-model="bulkProgress" :disabled="submitting"><el-option v-for="stage in progressOptions" :key="stage" :label="stage" :value="stage" /></el-select></label><label>{{ c.commonStart }}<input v-model="bulkStart" type="datetime-local" :disabled="submitting" /></label><button class="secondary-button" :disabled="submitting" @click="addBulkGroups">{{ c.addSnList }}</button></div></section>
      <div class="upload-layout">
        <div class="device-groups">
          <article v-for="(group, groupIndex) in groups" :key="group.id" class="device-group">
            <header class="group-header"><span class="device-symbol"><Cpu :size="21" /></span><div><span class="group-number">{{ c.device }} {{ String(groupIndex + 1).padStart(2, '0') }}</span><h3>{{ c.deviceTitle }}</h3></div><span class="file-count">{{ group.files.length }} {{ c.filesUnit }}</span><button v-if="groups.length > 1" type="button" class="remove-button" :disabled="submitting" :aria-label="c.removeDevice" @click="removeGroup(group)"><Trash2 :size="15" /></button></header>
            <div class="group-fields">
              <label class="sn-field">{{ c.sn }} <span aria-hidden="true">*</span><el-input v-model="group.serialNumber" :disabled="submitting" placeholder="GRPV1320241101001" :aria-label="`${c.sn} ${groupIndex + 1}`" @input="resetGroup(group)" /></label>
              <label>{{ c.stage }}<el-select v-model="group.progress" :disabled="submitting" :aria-label="`${c.stage} ${groupIndex + 1}`" @change="resetGroup(group)"><el-option v-for="stage in progressOptions" :key="stage" :label="stage" :value="stage" /></el-select></label>
              <label>{{ c.mode }}<el-select v-model="group.mode" :disabled="submitting" :aria-label="`${c.mode} ${groupIndex + 1}`" @change="resetFiles(group)"><el-option label="Fast" value="Fast" /><el-option label="Normal" value="Normal" /></el-select></label>
            </div>
            <div v-if="ot3BySn.has(group.serialNumber.trim())" class="group-ot3">
              <span>OT3 IP · {{ ot3BySn.get(group.serialNumber.trim()) }}</span>
              <button type="button" class="text-button" :disabled="submitting || scanning || ot3Loading" @click="openGroupOt3(group.serialNumber)">{{ c.browseLinkedOt3 }}</button>
            </div>
            <div class="upload-mode">
              <el-radio-group :model-value="group.uploadMode || 'life'" :disabled="submitting" @change="switchUploadMode(group, $event)">
                <el-radio-button label="life" value="life">{{ c.directLife }}</el-radio-button>
                <el-radio-button label="matched" value="matched">{{ c.matchedUpload }}</el-radio-button>
              </el-radio-group>
            </div>
            <div v-if="group.uploadMode !== 'matched'" class="direct-life-panel">
              <p>{{ c.directLifeHint }}</p>
              <label class="direct-type">{{ c.type }}
                <el-select :model-value="group.directType || 'life'" :disabled="submitting" @change="changeDirectType(group, $event)">
                  <el-option v-for="kind in ['life', 'cap', 'force']" :key="kind" :label="kind" :value="kind" />
                </el-select>
              </label>
              <div class="direct-life-inputs">
                <label class="secondary-button local-picker"><FileSpreadsheet :size="16" />{{ c.chooseLocalCsv }}
                  <input type="file" accept=".csv" :disabled="submitting" @change="chooseDirectLocal(group, $event)" />
                </label>
                <label>{{ c.chooseScannedCsv }}
                  <el-select v-model="group.directCandidateId" filterable clearable :disabled="submitting" :placeholder="c.chooseLifeFile" @change="selectDirectLife(group, $event)">
                    <el-option v-for="candidate in candidates" :key="candidate.id" :value="candidate.id" :label="candidate.path" />
                  </el-select>
                </label>
              </div>
              <p>{{ c.targets }} · <code>{{ targetSheet(group.serialNumber, group.progress, group.directType || 'life') }}</code></p>
            </div>
            <template v-else>
            <div class="batch-fields"><label>{{ c.batchPolicy }}<el-select v-model="group.batchPolicy" :disabled="submitting" @change="group.choices = {}"><el-option value="same" :label="c.sameBatch" /><el-option value="latestEach" :label="c.latestEach" /></el-select></label><label v-if="group.batchPolicy === 'same'">{{ c.batch }}<el-select v-model="group.batchRun" :disabled="submitting" @change="group.choices = {}"><el-option value="" :label="c.latestBatch" /><el-option v-for="run in matchFor(group).runs" :key="run" :value="run" :label="run.startsWith('batch:') ? run.slice(6) : formatRun(run)" /></el-select></label></div>
            <div class="files-heading"><span>{{ c.matchFiles }}</span><el-checkbox v-model="group.allowPartial" :disabled="submitting">{{ c.partial }}</el-checkbox></div>
            <p v-if="!matchFor(group).runs.length" class="match-notice">{{ c.noMatch }}</p>
            <p v-if="group.batchPolicy === 'latestEach' && new Set(group.files.map(f => f.batch ? `batch:${f.batch}` : f.run)).size > 1" class="match-notice">{{ c.mixedRuns }}</p>
            <div v-for="slot in matchFor(group).slots.filter(s => !s.selected || s.candidates.length > 1)" :key="slot.testType" class="match-slot"><strong>{{ slot.testType }}</strong><span>{{ !slot.candidates.length ? c.missingFile : slot.ambiguous && !slot.selected ? c.conflictFile : c.chooseCandidate }}</span><el-select v-if="slot.candidates.length > 1" :model-value="slot.selected?.id" @change="group.choices[slot.testType] = $event" :placeholder="c.chooseCandidate" :disabled="submitting"><el-option v-for="file in slot.candidates" :key="file.id" :value="file.id" :label="`${formatRun(file.identity!.run)} · ${file.identity!.batch ? file.identity!.batch + ' · ' : ''}${file.path}`" /></el-select></div>
            </template>
            <div v-if="group.files.length" class="file-list">
              <div v-for="item in group.files" :key="item.id" class="file-entry" :class="`is-${item.status}`">
                <div class="file-main"><FileSpreadsheet :size="19" /><div class="file-identity"><strong :title="item.file.name">{{ item.file.name }}</strong><small class="matched-path" :title="item.relativePath">{{ item.relativePath }}</small><span>{{ fileSize(item.file.size) }}<template v-if="item.run"> · {{ formatRun(item.run) }}<template v-if="item.batch"> · {{ item.batch }}</template></template><template v-if="item.result"> · {{ fmt(item.result.rows_written) }} {{ c.rows }}</template><template v-else-if="item.totalRows"> · {{ fmt(item.writtenRows || 0) }} / {{ fmt(item.totalRows) }} {{ c.rows }}</template></span></div><span class="matched-type">{{ item.testType }}</span><span class="file-status" :class="item.status" role="status"><LoaderCircle v-if="item.status === 'uploading' && item.serverStatus !== 'queued'" :size="13" class="spinning" /><Check v-if="item.status === 'success'" :size="13" />{{ item.status === 'uploading' && item.serverStatus === 'queued' ? c.queued : c[item.status] }}</span><button v-if="item.status === 'error'" type="button" class="text-button retry-button" :disabled="submitting || !!issue || !targetUrl" @click="submit([item.id])">{{ c.retry }}</button></div>
                <div v-if="item.error" role="alert" class="file-error"><CircleAlert :size="14" /><span>{{ item.error }}</span></div>
              </div>
            </div>
            <div v-if="hasLife(group)" class="current-run"><span>{{ c.currentPlan }}</span><strong>{{ fmt(planFor(group.progress).currentCycles) }} {{ c.nextPlan }} {{ fmt(planFor(group.progress).currentDays) }} {{ c.days }}</strong></div>
            <div v-if="hasLife(group)" class="next-run">
              <div class="next-plan"><span>{{ c.nextSchedule }}</span><strong>{{ planFor(group.progress).nextStage || c.lastStage }}</strong><small v-if="planFor(group.progress).nextStage">{{ fmt(planFor(group.progress).nextCycles) }} {{ c.nextPlan }} {{ fmt(planFor(group.progress).nextDays) }} {{ c.days }}</small></div>
              <div v-if="planFor(group.progress).nextStage" class="next-timing">
                <label>{{ c.nextStart }} <input v-model="group.nextStartAt" type="datetime-local" :disabled="submitting" :aria-label="`${c.nextStart} ${groupIndex + 1}`" @input="resetLife(group)" /></label>
                <div class="next-end"><span>{{ c.nextEnd }}</span><output>{{ estimateRunEnd(group.nextStartAt, planFor(group.progress).nextCycles) ?? '—' }}</output></div>
              </div>
            </div>
            <div v-else-if="group.files.length" class="measurement-hint"><Info :size="14" />{{ c.measurementsOnly }}</div>
          </article>
        </div>
        <aside class="upload-aside">
          <section class="upload-summary"><div class="summary-title"><ClipboardList :size="19" /><h3>{{ c.summary }}</h3></div><div class="summary-counts"><div><strong>{{ activeGroups.length }}</strong><span>{{ c.devicesUnit }}</span></div><div><strong>{{ allFiles.length }}</strong><span>{{ c.filesUnit }}</span></div></div><div class="target-heading">{{ c.targets }}</div><div class="target-list"><p v-if="!allFiles.length">{{ c.noTargets }}</p><div v-for="entry in targets" :key="entry.id" class="target-entry" :class="{ duplicate: duplicateTargets.has(entry.name) }"><Check v-if="entry.status === 'success'" :size="13" /><code>{{ entry.name }}</code></div></div><div class="upload-effect"><GitBranch :size="17" /><div v-if="includesLife"><strong>{{ c.afterLife }}</strong><p>{{ c.effect }}</p></div><p v-else>{{ c.measurementsOnly }}</p></div>
            <div v-if="allFiles.length" class="upload-completion" aria-live="polite"><span>{{ c.uploaded }} {{ successfulCount }} / {{ allFiles.length }} {{ c.totalFiles }}</span><el-progress :percentage="Math.round(successfulCount / allFiles.length * 100)" :show-text="false" :stroke-width="5" color="#177b68" /></div>
            <p class="plan-status" :class="{ invalid: issue || configError || errorMessage }" role="status">{{ errorMessage || (issue ? c[issue] : successfulCount === allFiles.length ? c.completed : c.ready) }}</p><el-button class="submit-button" type="primary" :loading="submitting" :disabled="!canSubmit" @click="submit()"><Upload :size="16" />{{ successfulCount ? c.uploadRemaining : c.uploadAll }}</el-button><p v-if="submitting" class="chunk-hint">{{ c.uploadingHint }}</p>
          </section>
          <details class="upload-rules"><summary>{{ c.uploadRules }}</summary><ul><li>{{ c.ruleTarget }}</li><li>{{ c.ruleFormula }}</li><li>{{ c.ruleMeasurement }}</li><li>{{ c.ruleRetry }}</li></ul></details>
        </aside>
      </div>
      <LifetimeUploadHistory />
    </div>
  </AgingWorkspaceShell>
</template>
<script setup lang="ts">
import { computed, h, onMounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { RouterLink } from 'vue-router'
import { ArrowUpRight, Check, ChevronRight, CircleAlert, ClipboardList, Cpu, FileSpreadsheet, FolderOpen, FolderPlus, GitBranch, Info, ListPlus, LoaderCircle, Monitor, Plus, Settings2, Table2, Trash2, Upload, X } from '@lucide/vue'
import { useAppLocale } from '@/i18n'
import { gripperPmiLifetimeApi, type LifetimeUploadReview } from '@/scripts/api'
import type { AgingOt3Device } from '@/scripts/api/agingLive'
import { ot3DeviceLabel } from '@/scripts/modules/aging-validation/liveModel'
import { linkedUploadSn, selectOt3UploadGroup } from '@/scripts/modules/aging-validation/uploadIdentity'
import { uploadWithProgress } from '@/scripts/modules/aging-validation/uploadClient'
import AgingWorkspaceShell from './AgingWorkspaceShell.vue'
import LifetimeUploadHistory from '@/components/LifetimeUploadHistory.vue'
import { agingWorkspaceZh, agingWorkspaceEn } from '@/i18n/locales/agingWorkspace'
import { estimateRunEnd, planFor, progressOptions, targetSheet, validatePlan } from '@/scripts/modules/aging-validation/uploadPlan'
import { matchDevice, parseFilename, parseSerialNumbers, type FolderSource, type FolderCandidate } from '@/scripts/modules/aging-validation/folderMatch'
import { makeGroup, queueId, reconcileMatches, saveUploadDevices, sendPendingFiles, uploadWorkspace, type DeviceUploadGroup, type QueueFile } from '@/scripts/modules/aging-validation/uploadQueue'
import { useAuthStore } from '@/scripts/stores/auth'

const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingWorkspaceZh : agingWorkspaceEn)
const account = useAuthStore().user?.id ?? ''
const { groups, folders, submitting, errorMessage } = uploadWorkspace(account)
const settingsSaveFailed = ref(false)
watch(() => groups.value.map(({ serialNumber, progress, mode }) => [serialNumber, progress, mode]), () => {
  settingsSaveFailed.value = !saveUploadDevices(account, groups.value)
})
const sourceOpen = ref(false), targetUrl = ref(''), configError = ref(false)
const serverOpen = ref(false), serverPath = ref(''), scanning = ref(false)
const serverFolders = ref<Array<{ name: string; path: string }>>([])
const ot3Open = ref(false), ot3Ip = ref(''), ot3Path = ref('.'), ot3Error = ref('')
const ot3Loading = ref(false), ot3DirectoryReady = ref(false)
const ot3Devices = ref<AgingOt3Device[]>([])
const selectedOt3Sn = computed(() => linkedUploadSn(ot3Devices.value.find(device => device.ip === ot3Ip.value)))
const ot3BySn = computed(() => {
  const links = new Map<string, string>()
  for (const device of ot3Devices.value) {
    if (device.linked_gripper_sn) links.set(device.linked_gripper_sn, device.ip)
  }
  return links
})
const ot3Folders = ref<Array<{ name: string; path: string }>>([])
const bulkOpen = ref(false), bulkText = ref(''), bulkProgress = ref('1/8 Lifetime'), bulkStart = ref('')
const candidates = computed(() => [...new Map(folders.value.flatMap(f => f.files).map(file => [file.id, file])).values()])
const resolutions = computed(() => new Map(groups.value.map(group => [group.id, matchDevice(candidates.value, group)])))
function matchFor(group: DeviceUploadGroup) { return resolutions.value.get(group.id)! }
function syncMatches() {
  if (submitting.value) return
  for (const group of groups.value) {
    if (group.uploadMode !== 'matched') continue
    reconcileMatches(group, matchFor(group).slots)
  }
}
watch([candidates, () => groups.value.map(g => ({ id: g.id, uploadMode: g.uploadMode, serialNumber: g.serialNumber, progress: g.progress, batchRun: g.batchRun, batchPolicy: g.batchPolicy, choices: { ...g.choices } }))], syncMatches, { deep: true, immediate: true })
const activeGroups = computed(() => groups.value.filter(g => g.files.length))
const allFiles = computed(() => activeGroups.value.flatMap(g => g.files))
const includesLife = computed(() => (activeGroups.value.length ? activeGroups.value : groups.value).some(hasLife))
const successfulCount = computed(() => allFiles.value.filter(f => f.status === 'success').length)
const issue = computed(() => {
  if (!allFiles.value.length) return 'chooseLifeFile' as const
  if (allFiles.value.some(file => file.status !== 'success' && file.file.size > 32 * 1024 * 1024)) return 'fileTooLarge' as const
  for (const group of activeGroups.value.filter(g => g.serialNumber.trim())) {
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(group.serialNumber.trim())) return 'invalidSn' as const
    if (group.uploadMode !== 'matched') {
      continue
    }
    const match = matchFor(group)
    if (match.slots.some(s => s.candidates.length && !s.selected)) return 'conflicts' as const
    if (!match.slots.some(s => s.selected)) return 'noMatch' as const
    if (!group.allowPartial && match.slots.some(s => !s.selected)) return 'missingFiles' as const
  }
  return validatePlan(groups.value)
})
const targets = computed(() => activeGroups.value.flatMap(g => g.files.map(f => ({ id: f.id, status: f.status, name: targetSheet(g.serialNumber, g.progress, f.testType) }))))
const duplicateTargets = computed(() => { const seen = new Set<string>(), duplicate = new Set<string>(); for (const entry of targets.value) { if (seen.has(entry.name)) duplicate.add(entry.name); seen.add(entry.name) } return duplicate })
const canSubmit = computed(() => !submitting.value && !scanning.value && !issue.value && !!targetUrl.value && allFiles.value.some(f => f.status !== 'success'))
function fmt(value: number | null) { return value == null ? '—' : value.toLocaleString(locale.value) }
function formatRun(run: string) {
  const [year, month, day, hour, minute, second] = run.split('-')
  const time = new Date(`20${year}-${month}-${day}T${hour}:${minute}:${second}Z`)
  return time.toLocaleString(locale.value, { timeZone: 'Asia/Shanghai', hour12: false })
}
function fileSize(size: number) { return size >= 1024 * 1024 ? `${(size / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(size / 1024))} KB` }
function hasLife(group: DeviceUploadGroup) { return (group.uploadMode !== 'matched' && (group.directType || 'life') === 'life') || group.files.some(f => f.testType === 'life') }
function changeDirectType(group: DeviceUploadGroup, value: unknown) {
  if (submitting.value) return
  group.directType = value === 'cap' || value === 'force' ? value : 'life'
  for (const item of group.files) { item.testType = group.directType; resetFile(item) }
}
function switchUploadMode(group: DeviceUploadGroup, value: unknown) {
  group.uploadMode = value === 'matched' ? 'matched' : 'life'
  group.files = []
  group.directCandidateId = undefined
  errorMessage.value = ''
  syncMatches()
}
function setDirectLife(group: DeviceUploadGroup, candidate?: FolderCandidate) {
  if (submitting.value) return
  if (candidate?.ot3File) {
    const sn = linkedUploadSn(ot3Devices.value.find(device => device.ip === candidate.ot3File!.ip))
    if (sn && group.serialNumber.trim() !== sn) {
      group.serialNumber = sn
      resetGroup(group)
    }
  }
  group.files = candidate ? [{
    id: queueId(), directLife: true, candidateId: candidate.id, testType: group.directType || 'life',
    file: candidate.file || {name: candidate.name, size: candidate.size, lastModified: candidate.lastModified},
    relativePath: candidate.path, serverFile: candidate.serverFile, ot3File: candidate.ot3File,
    status: 'queued', error: '', result: null,
  }] : []
  errorMessage.value = ''
}
function selectDirectLife(group: DeviceUploadGroup, id: unknown) {
  setDirectLife(group, candidates.value.find(candidate => candidate.id === id))
}
function chooseDirectLocal(group: DeviceUploadGroup, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  group.directCandidateId = undefined
  setDirectLife(group, {id: queueId(), file, name: file.name, path: file.name,
    size: file.size, lastModified: file.lastModified, identity: null})
}
function resetFile(item: QueueFile) { if (submitting.value) return; item.status = 'queued'; item.error = ''; item.result = null; item.serverStatus = undefined; item.jobId = undefined; item.requestKey = undefined; item.writtenRows = undefined; item.totalRows = undefined; errorMessage.value = '' }
function resetFiles(group: DeviceUploadGroup) { group.files.forEach(resetFile) }
function resetGroup(group: DeviceUploadGroup) { resetFiles(group); group.batchRun = ''; group.choices = {} }
function resetLife(group: DeviceUploadGroup) { group.files.filter(f => f.testType === 'life').forEach(resetFile) }
function removeGroup(group: DeviceUploadGroup) { if (!submitting.value) { groups.value = groups.value.filter(g => g.id !== group.id); errorMessage.value = '' } }
function addGroup() { const group = makeGroup(); group.progress = bulkProgress.value; group.nextStartAt = bulkStart.value; groups.value.push(group) }
function addBulkGroups() {
  if (submitting.value) return
  const sns = parseSerialNumbers(bulkText.value)
  if (!sns.length || sns.some(sn => !/^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(sn))) { errorMessage.value = c.value.bulkInvalid; return }
  const additions = sns.filter(sn => !groups.value.some(g => g.serialNumber.trim() === sn && g.progress === bulkProgress.value)).map(sn => ({ ...makeGroup(), serialNumber: sn, progress: bulkProgress.value, nextStartAt: bulkStart.value }))
  if (additions.length) groups.value = [...groups.value.filter(g => g.serialNumber.trim() || g.files.length), ...additions]
  bulkText.value = ''; errorMessage.value = ''
}
function putFolder(folder: FolderSource) { folders.value = [...folders.value.filter(f => f.id !== folder.id), folder]; errorMessage.value = '' }
function chooseFolder(event: Event) {
  if (submitting.value) return
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  const root = files[0]!.webkitRelativePath.split('/')[0] || c.value.localFolder
  const csv = files.filter(f => f.name.toLowerCase().endsWith('.csv') && !f.webkitRelativePath.split('/').some(p => p.startsWith('.')))
  if (csv.length > 10000) { errorMessage.value = c.value.folderLimit; return }
  const paths = new Set(csv.map(file => file.webkitRelativePath || file.name))
  const prior = folders.value.find(folder => folder.kind === 'local' && folder.label === root && (folder.files.some(file => paths.has(file.path)) || (!folder.files.length && !csv.length)))
  const folderId = prior?.id || `local:${queueId()}`
  putFolder({ id: folderId, label: root, kind: 'local', files: csv.map(file => ({ id: `${folderId}:${file.webkitRelativePath}:${file.size}:${file.lastModified}`, name: file.name, path: file.webkitRelativePath || file.name, size: file.size, lastModified: file.lastModified, file, identity: parseFilename(file.name) })) })
}
function requestError(error: any) { return typeof error?.response?.data?.detail === 'string' ? error.response.data.detail : error?.message || c.value.error }
function toggleServerBrowser() {
  serverOpen.value = !serverOpen.value
  if (serverOpen.value) {
    ot3Open.value = false
    void browseServer(serverPath.value)
  }
}
function toggleOt3Browser() {
  ot3Open.value = !ot3Open.value
  if (ot3Open.value) {
    serverOpen.value = false
    void loadOt3Devices()
  }
}
function openGroupOt3(serialNumber: string) {
  ot3Open.value = true
  serverOpen.value = false
  void loadOt3Devices(serialNumber.trim())
}
function ot3DisplayPath(path: string) { return path === '.' ? '/data/testing_data' : `/data/testing_data/${path}` }
function matchSelectedOt3Sn(ip: string) {
  const sn = linkedUploadSn(ot3Devices.value.find(device => device.ip === ip))
  if (sn) selectOt3UploadGroup(groups.value, sn)
}
function selectOt3Device() {
  if (submitting.value || scanning.value || ot3Loading.value) return
  matchSelectedOt3Sn(ot3Ip.value)
  void browseOt3('')
}
async function loadOt3Devices(serialNumber?: string) {
  if (submitting.value || scanning.value || ot3Loading.value) return
  const previousIp = ot3Ip.value
  ot3Loading.value = true
  ot3Error.value = ''
  try {
    ot3Devices.value = (await gripperPmiLifetimeApi.listOt3Devices()).data
    if (serialNumber || !ot3Devices.value.some(device => device.ip === ot3Ip.value)) {
      ot3Ip.value = serialNumber ? ot3BySn.value.get(serialNumber) ?? '' : ot3Devices.value[0]?.ip ?? ''
      ot3Path.value = '.'
      ot3Folders.value = []
      ot3DirectoryReady.value = false
      if (serialNumber && !ot3Ip.value) ot3Error.value = c.value.ot3LinkChanged
    }
    if (ot3Ip.value && (serialNumber || previousIp !== ot3Ip.value || groups.value.every(group => !group.serialNumber.trim() && !group.files.length))) matchSelectedOt3Sn(ot3Ip.value)
  } catch (error) {
    ot3Error.value = requestError(error)
    return
  } finally {
    ot3Loading.value = false
  }
  if (ot3Open.value && ot3Ip.value) await browseOt3(ot3Path.value)
}
async function browseOt3(path: string) {
  if (!ot3Ip.value || submitting.value || scanning.value || ot3Loading.value) return
  ot3Loading.value = true
  ot3Error.value = ''
  ot3DirectoryReady.value = false
  ot3Folders.value = []
  try {
    const { data } = await gripperPmiLifetimeApi.listOt3Folders(ot3Ip.value, path)
    ot3Path.value = data.path
    ot3Folders.value = data.folders
    ot3DirectoryReady.value = true
  } catch (error) {
    ot3Path.value = '.'
    ot3Error.value = requestError(error)
  } finally {
    ot3Loading.value = false
  }
}
async function scanOt3(ip: string, path: string) {
  if (!ip || submitting.value || scanning.value || ot3Loading.value) return
  scanning.value = true
  ot3Error.value = ''
  try {
    const { data } = await gripperPmiLifetimeApi.scanOt3Folder(ip, path)
    const device = ot3Devices.value.find(item => item.ip === ip)
    const files = data.files.map(file => ({
      id: `ot3:${ip}:${file.relative_path}:${file.size}:${file.modified_at}`,
      name: file.name, path: `${ip}:${ot3DisplayPath(file.relative_path)}`, size: file.size,
      lastModified: file.modified_at * 1000, identity: parseFilename(file.name),
      ot3File: { ip, relative_path: file.relative_path, size: file.size, modified_at: file.modified_at },
    }))
    putFolder({
      id: `ot3:${ip}:${data.path}`, label: `${device?.name || ip} · ${ot3DisplayPath(data.path)}`,
      kind: 'ot3', ip, directory: data.path, files,
    })
    matchSelectedOt3Sn(ip)
    ot3Open.value = false
  } catch (error) {
    if (ot3Open.value) ot3Error.value = requestError(error)
    else errorMessage.value = requestError(error)
  } finally {
    scanning.value = false
  }
}
async function browseServer(path: string) {
  if (submitting.value || scanning.value) return
  try { const response = await gripperPmiLifetimeApi.listFolders(path); serverPath.value = response.data.path; serverFolders.value = response.data.folders }
  catch (error) { errorMessage.value = requestError(error) }
}
async function scanServer(path: string) {
  if (submitting.value || scanning.value) return
  scanning.value = true
  try {
    const { data } = await gripperPmiLifetimeApi.scanFolder(path)
    putFolder({ id: `server:${data.path}`, label: `LifetimeTestData/${data.path === '.' ? '' : data.path}`, kind: 'server', files: data.files.map(file => ({ id: `server:${file.relative_path}:${file.size}:${file.modified_ns}`, name: file.name, path: `LifetimeTestData/${file.relative_path}`, size: file.size, lastModified: Number(file.modified_ns) / 1000000, serverFile: { relative_path: file.relative_path, size: file.size, modified_ns: file.modified_ns }, identity: parseFilename(file.name) })) })
    serverOpen.value = false
  } catch (error) { errorMessage.value = requestError(error) }
  finally { scanning.value = false }
}
async function loadConfig() {
  configError.value = false
  try { targetUrl.value = (await gripperPmiLifetimeApi.getConfig()).data.url }
  catch { configError.value = true; targetUrl.value = '' }
}
function reviewLabel(review: LifetimeUploadReview) {
  return c.value.completion[review.completion] + (review.cycles != null ? ` · ${fmt(review.cycles)} Cycles` : '')
}
async function submit(ids?: string[]) {
  syncMatches()
  if (!canSubmit.value) return
  submitting.value = true; errorMessage.value = ''
  try {
    const pending = activeGroups.value.flatMap(group => group.files
      .filter(file => file.testType !== 'life' && !file.directLife && file.status !== 'success' && !file.jobId && (!ids || ids.includes(file.id)))
      .map(file => ({ group, file })))
    const reviews = new Map<string, LifetimeUploadReview>()
    if (pending.length) {
      const response = await gripperPmiLifetimeApi.reviewUploads(pending.map(({ group, file }) => ({
        serial_number: group.serialNumber.trim(), progress: group.progress, test_type: file.testType, ot3_file: file.ot3File,
      })))
      const invalid = response.data.some(review => review.completion === 'invalid' || review.completion === 'running')
      await ElMessageBox.confirm(h('div', [
        ...pending.map(({ file }, index) => {
          const review = response.data[index]
          return h('section', { style: { margin: '10px 0', overflowWrap: 'anywhere' } }, [
            h('strong', review.source_sheet),
            h('div', `${c.value.newFile} · ${file.run ? formatRun(file.run) + ' · ' : ''}${file.relativePath || file.file.name}`),
            h('div', `${c.value.previousFile} · ${review.previous_run ? formatRun(review.previous_run) + ' · ' : ''}${review.occupied ? review.previous_file || c.value.unknownPrevious : c.value.emptyTarget}`),
            h('div', reviewLabel(review)),
          ])
        }),
        h('p', invalid ? c.value.reviewBlocked : c.value.reviewConsent),
      ]), c.value.reviewTitle, {
        confirmButtonText: invalid ? c.value.reviewBlockedAction : c.value.confirmUpload,
        cancelButtonText: c.value.reviewCancel, closeOnClickModal: false,
      })
      if (invalid) return
      pending.forEach(({ file }, index) => reviews.set(file.id, response.data[index]))
    }
    await sendPendingFiles(activeGroups.value, (payload, item) => {
      const review = reviews.get(item.id)
      return uploadWithProgress(gripperPmiLifetimeApi, {
        ...payload, reviewToken: review?.review_token, allowUnverified: review?.completion === 'unverified',
      }, item)
    }, c.value.error, ids, c.value.dependency)
    for (const file of allFiles.value) {
      if (file.status === 'error' && file.serverPhase === 'review_required') {
        file.jobId = undefined
        file.requestKey = undefined
      }
    }
    if (allFiles.value.some(file => file.status === 'error' || file.error)) errorMessage.value = c.value.finalFailure
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') errorMessage.value = requestError(error)
  } finally { submitting.value = false }
}
onMounted(() => { void loadConfig(); void loadOt3Devices() })
</script>
<style scoped>
.direct-type { display:grid; gap:8px; max-width:220px; margin:14px 0; }
.ot3-browser-header, .ot3-directory { display:flex; align-items:flex-end; justify-content:space-between; flex-wrap:wrap; gap:10px; }
.ot3-device { display:grid; gap:5px; width:min(100%,360px); color:#51665d; font-size:12px; }
.ot3-directory { align-items:center; margin-top:10px; }
.ot3-directory code { overflow-wrap:anywhere; color:#51665d; }
.ot3-directory .server-actions { margin:0; }
.ot3-error { color:#b4534e; font-size:12px; overflow-wrap:anywhere; }
.ot3-browser a { color:#177b68; }
.group-ot3 { display:flex; align-items:center; gap:10px; flex-wrap:wrap; color:#51665d; font-size:12px; }
.upload-mode { margin: 0 22px 16px; }
.direct-life-panel { margin: 0 22px 18px; padding: 16px; border: 1px solid #dce9e1; border-radius: 8px; background: #f5faf7; }
.direct-life-panel p { margin: 0 0 12px; color: #51665d; font-size: 12px; line-height: 1.6; }
.direct-life-panel p:last-child { margin: 12px 0 0; }
.direct-life-inputs { display: flex; align-items: end; gap: 12px; flex-wrap: wrap; }
.direct-life-inputs > label:not(.local-picker) { display: grid; gap: 6px; flex: 1; min-width: min(100%, 240px); font-size: 12px; color: #51665d; }
.next-timing { flex:0 1 240px; min-width:0; }
.next-end { display:grid; gap:4px; margin-top:9px; color:#486453; font-size:11px; }
.next-end output { font-size:13px; font-variant-numeric:tabular-nums; font-weight:600; }
@media(max-width:560px) { .next-timing { flex-basis:auto; } }
.folder-panel,.bulk-panel { background:#fff; border:1px solid #dfe7e3; border-radius:9px; margin-top:22px; padding:20px 22px; }
.folder-heading { display:flex; align-items:flex-start; justify-content:space-between; gap:18px; }.folder-heading h2 { font-size:17px; margin:0 0 8px; }.folder-heading p { color:#7c9089; font-size:12px; line-height:1.7; margin:0; }.folder-actions { display:flex; align-items:center; gap:9px; flex-wrap:wrap; }.local-picker { position:relative; }.local-picker input { position:absolute; width:1px; height:1px; padding:0; overflow:hidden; clip-path:inset(50%); }.local-picker:focus-within { outline:2px solid #177b68; outline-offset:3px; }.local-picker.disabled { opacity:.5; cursor:not-allowed; }.folder-empty { font-size:12px; color:#93a39b; margin:18px 0 0; }
.folder-entry { display:flex; align-items:center; gap:10px; border-top:1px solid #edf1ee; padding-top:14px; margin-top:14px; color:#527b68; }.folder-entry>div { flex:1; min-width:0; }.folder-entry strong { font-size:12px; display:block; overflow-wrap:anywhere; font-weight:500; }.folder-entry small { display:block; color:#8c9d94; font-size:11px; margin-top:6px; }.folder-entry>svg { flex-shrink:0; }
.server-browser { background:#f7faf8; border:1px solid #e2ebe5; border-radius:6px; padding:15px; margin-top:16px; }.server-browser>strong { font-size:12px; overflow-wrap:anywhere; font-weight:500; }.server-actions { display:flex; gap:18px; align-items:center; justify-content:flex-end; margin:10px 0; }.server-folders { display:flex; flex-wrap:wrap; gap:8px 20px; max-height:180px; overflow:auto; }.server-folders p { font-size:11px; color:#8c9d94; }.server-folders button { max-width:100%; overflow-wrap:anywhere; text-align:left; }
.bulk-panel { margin-top:0; margin-bottom:20px; }.bulk-panel label { display:block; color:#6c8378; font-size:12px; }.bulk-panel textarea,.bulk-panel input { display:block; width:100%; font:inherit; border:1px solid #dce5df; border-radius:5px; padding:9px 11px; margin-top:9px; background:white; color:#345647; }.bulk-panel textarea { resize:vertical; font-family:ui-monospace,SFMono-Regular,monospace; line-height:1.7; }.bulk-settings { display:grid; grid-template-columns:180px minmax(0,1fr) auto; gap:18px; align-items:end; margin-top:16px; }.bulk-settings :deep(.el-select) { margin-top:9px; width:100%; }
.batch-fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; padding:0 22px 20px; }.batch-fields label { color:#788b8d; font-size:11px; }.batch-fields :deep(.el-select) { display:block; width:100%; margin-top:8px; }.files-heading :deep(.el-checkbox__label) { font-size:11px; color:#6e8a79; }.matched-type { display:inline-flex; justify-content:center; min-width:45px; padding:5px 7px; font-size:11px; font-family:ui-monospace,monospace; background:#edf5f0; border:1px solid #e0ebe2; color:#547b62; border-radius:4px; }.matched-path { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:10px; color:#94a49a; margin-top:5px; }
.match-notice { font-size:11px; color:#9f8153; line-height:1.7; margin:0 22px 16px; }.match-slot { display:flex; align-items:center; gap:10px; margin:0 22px 12px; padding:10px 12px; border:1px dashed #e4d6b9; background:#fffdf7; border-radius:5px; flex-wrap:wrap; }.match-slot strong { font-size:11px; min-width:35px; color:#8e7b56; }.match-slot>span { font-size:11px; color:#a78a5b; }.match-slot :deep(.el-select) { width:100%; min-width:0; }.folder-actions .secondary-button { font-size:12px; }
@media(max-width:1000px) { .folder-heading { flex-direction:column; }.bulk-settings { grid-template-columns:1fr 1fr; }.bulk-settings>button { justify-self:start; } }
@media(max-width:560px) { .folder-panel,.bulk-panel { padding:17px 16px; }.batch-fields { padding:0 16px 18px; grid-template-columns:1fr; }.bulk-settings { grid-template-columns:1fr; }.match-slot,.match-notice { margin-left:16px; margin-right:16px; }.files-heading { flex-wrap:wrap; gap:7px; }.folder-entry { flex-wrap:wrap; }.folder-entry>div { flex-basis:calc(100% - 45px); } }
.upload-workspace { font-size:13px; color:#263d45; }
.source-row,.source-row>div { display:flex; align-items:center; gap:10px; }.source-row { justify-content:space-between; gap:16px; padding:19px 0; border-bottom:1px solid #e2e8e6; }.source-row>div { flex-wrap:wrap; }.source-row strong { font-size:13px; font-weight:600; }.source-row svg { color:#7c918f; }.source-row a { display:flex; align-items:center; gap:4px; color:#177b68; font-size:12px; margin-left:6px; text-decoration:none; }
button,input { font:inherit; }.text-button,.secondary-button,.remove-button { display:inline-flex; align-items:center; justify-content:center; gap:6px; cursor:pointer; }.text-button { color:#617d81; border:0; background:transparent; padding:4px 0; font-size:12px; }.text-button:hover { color:#177b68; }.secondary-button { border:1px solid #cbdad4; border-radius:6px; background:#fff; padding:10px 14px; color:#177b68; font-weight:600; white-space:nowrap; }.secondary-button:hover { background:#edf6f1; }button:disabled { opacity:.5; cursor:not-allowed; }button:focus-visible,a:focus-visible,.add-files:focus-within { outline:2px solid #177b68; outline-offset:3px; }
.source-config { padding:16px; background:#fff; border:1px solid #dfe8e3; border-radius:7px; margin-top:12px; }.source-config label { display:grid; gap:8px; }.source-config input { width:100%; padding:9px; border:1px solid #dce5e1; border-radius:4px; color:#557077; background:#f9fbfa; }.source-config p { color:#7d8d91; margin:10px 0 0; font-size:12px; }.configuration-error { display:flex; gap:12px; align-items:center; color:#b04c47; padding:15px 0; }
.upload-heading { display:flex; align-items:center; justify-content:space-between; gap:20px; margin:25px 0 20px; }.upload-heading h2 { font-size:19px; margin:0 0 7px; letter-spacing:-.4px; }.upload-heading p { margin:0; color:#809095; font-size:12px; line-height:1.6; }
.upload-layout { display:grid; grid-template-columns:minmax(0,1fr) 296px; gap:24px; align-items:start; }.device-groups { display:grid; gap:20px; min-width:0; }.device-group { border:1px solid #dfe7e3; border-radius:9px; background:white; overflow:hidden; box-shadow:0 2px 5px #1c3e2f03; }.group-header { display:flex; align-items:center; gap:12px; padding:19px 22px; border-bottom:1px solid #edf0ee; }.device-symbol { display:flex; align-items:center; justify-content:center; width:39px; height:39px; background:#eff6f2; color:#177b68; border:1px solid #e0ece5; border-radius:8px; }.group-number { font-size:10px; color:#8b9a9d; letter-spacing:.9px; }.group-header h3 { font-size:14px; font-weight:600; margin:4px 0 0; }.file-count { margin-left:auto; color:#84958f; font-size:11px; background:#f3f6f4; border-radius:4px; padding:4px 7px; }.remove-button { padding:6px; color:#93a09f; background:transparent; border:0; border-radius:4px; flex-shrink:0; }.remove-button:hover { color:#b95750; background:#fcf0ef; }
.group-fields { display:grid; grid-template-columns:minmax(0,1.7fr) minmax(0,1fr) minmax(0,.75fr); gap:14px; padding:22px; }.group-fields label,.next-run label { font-size:11px; color:#788b8d; display:block; }.group-fields label>span { color:#b45f53; }.group-fields :deep(.el-input),.group-fields :deep(.el-select) { display:block; margin-top:9px; width:100%; }.group-fields :deep(.el-input__wrapper),.group-fields :deep(.el-select__wrapper) { min-height:37px; box-shadow:0 0 0 1px #dce5df inset; border-radius:5px; }.group-fields :deep(.el-input__inner) { font-size:12px; }.group-fields .sn-field :deep(.el-input__inner) { font-family:ui-monospace,SFMono-Regular,Consolas,monospace; }
.files-heading { display:flex; align-items:center; justify-content:space-between; margin:0 22px 11px; color:#687e82; font-size:11px; }.add-files { position:relative; display:inline-flex; align-items:center; gap:4px; color:#177b68; cursor:pointer; font-size:12px; padding:3px; }.add-files input { position:absolute; width:1px; height:1px; padding:0; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }.add-files.disabled { opacity:.5; cursor:not-allowed; }.file-drop { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:11px; min-height:144px; margin:0 22px 22px; border:1px dashed #cadbd0; border-radius:6px; color:#63917d; background:#fafcfb; }.file-drop label { cursor:pointer; font-size:12px; }.file-drop small { font-size:10px; color:#9aabaa; }.file-list { margin:0 22px 22px; border:1px solid #e3e9e5; border-radius:6px; overflow:hidden; }.file-entry+.file-entry { border-top:1px solid #e9eeea; }.file-main { display:flex; align-items:center; gap:10px; padding:13px 10px; }.file-main>svg { flex-shrink:0; color:#819a8d; }.file-identity { min-width:0; flex:1; }.file-identity strong { display:block; white-space:nowrap; text-overflow:ellipsis; overflow:hidden; font-size:12px; font-weight:500; color:#405955; }.file-identity>span { display:block; margin-top:5px; font-size:10px; color:#93a19c; }.file-type { flex:0 0 83px; width:83px; }.file-type :deep(.el-select__wrapper) { min-height:29px; padding:3px 8px; background:#f9fbfa; font-size:11px; box-shadow:0 0 0 1px #e1e8e2 inset; }.file-status { display:inline-flex; align-items:center; justify-content:flex-end; gap:3px; min-width:48px; font-size:11px; color:#9aa8a2; }.file-status.success { color:#177b68; }.file-status.error { color:#b4534e; }.file-status.uploading { color:#177b68; }.retry-button { font-size:10px; }.file-error { display:flex; align-items:flex-start; gap:7px; color:#b4534e; font-size:11px; line-height:1.6; padding:0 12px 12px; overflow-wrap:anywhere; }.file-error svg { flex-shrink:0; margin-top:2px; }.is-error { background:#fffafa; }.is-success { background:#fcfefc; }
.current-run { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:0 22px 17px; color:#80958a; font-size:11px; }.current-run strong { font-size:12px; color:#557562; font-weight:500; }.next-run { display:flex; justify-content:space-between; align-items:center; gap:20px; padding:17px 22px; border-top:1px solid #e6eee8; background:#f7faf7; }.next-plan { display:grid; gap:6px; }.next-plan>span { color:#8a9b91; font-size:10px; }.next-plan strong { color:#385c49; font-size:12px; font-weight:600; }.next-plan small { color:#7e9388; font-size:11px; }.next-run label { flex:0 0 215px; color:#6c8675; }.next-run input { display:block; width:100%; margin-top:8px; background:white; color:#486453; border:1px solid #d7e3d8; border-radius:5px; padding:8px; font-size:12px; min-height:35px; }.next-run input:focus-visible { outline:2px solid #177b68; outline-offset:1px; }.measurement-hint { display:flex; align-items:center; gap:7px; color:#84948d; padding:14px 22px; background:#f9fbfa; border-top:1px solid #edf1ed; font-size:11px; line-height:1.6; }
.upload-aside { position:sticky; top:20px; min-width:0; }.upload-summary { padding:21px; border:1px solid #dfe7e3; border-radius:9px; background:#fff; }.summary-title { display:flex; gap:8px; align-items:center; color:#284e40; }.summary-title h3 { margin:0; font-size:14px; font-weight:600; }.summary-counts { display:grid; grid-template-columns:1fr 1fr; padding:22px 0; margin-bottom:19px; border-bottom:1px solid #eaf0ea; }.summary-counts>div { display:flex; align-items:baseline; gap:7px; }.summary-counts>div+div { padding-left:20px; border-left:1px solid #e5eae6; }.summary-counts strong { font-size:27px; font-weight:600; line-height:1; color:#24483a; font-variant-numeric:tabular-nums; }.summary-counts span { color:#9aa99f; font-size:11px; }.target-heading { color:#89998e; font-size:10px; margin-bottom:12px; }.target-list { max-height:230px; overflow:auto; }.target-list>p { margin:0; color:#9ba8a0; font-size:11px; }.target-entry { display:flex; align-items:center; gap:5px; color:#557761; padding:6px 0; }.target-entry code { font-family:ui-monospace,SFMono-Regular,Consolas,monospace; font-size:11px; overflow-wrap:anywhere; }.target-entry svg { flex-shrink:0; }.target-entry.duplicate { color:#b4534e; }.upload-effect { display:flex; align-items:flex-start; gap:8px; padding:15px 11px; border:1px solid #e4ece6; border-radius:5px; background:#f5f9f5; margin:19px 0; }.upload-effect>svg { flex-shrink:0; color:#718f79; }.upload-effect strong { font-size:11px; color:#58745e; font-weight:500; }.upload-effect p { color:#8b9b8b; font-size:10px; line-height:1.8; margin:7px 0 0; }.upload-completion { font-size:10px; color:#7a9384; }.upload-completion :deep(.el-progress) { margin-top:9px; }.plan-status { font-size:11px; line-height:1.7; color:#788d7e; margin:16px 0 12px; }.plan-status.invalid { color:#a9794d; }.submit-button { width:100%; height:40px; font-size:12px; border-radius:5px; }.submit-button :deep(span) { display:inline-flex; align-items:center; gap:8px; }.chunk-hint { font-size:10px; line-height:1.8; color:#85998a; margin:12px 0 0; }.upload-rules { padding:17px 5px; color:#8a9b90; font-size:11px; }.upload-rules summary { cursor:pointer; }.upload-rules ul { padding-left:18px; margin-bottom:0; line-height:1.9; }.upload-rules li+li { margin-top:5px; }
.spinning { animation:spin 1s linear infinite; }@keyframes spin { to { transform:rotate(360deg); } }
@media(max-width:1100px) { .upload-layout { grid-template-columns:minmax(0,1fr) 270px; gap:16px; }.group-fields { grid-template-columns:repeat(2,minmax(0,1fr)); }.sn-field { grid-column:1/-1; }.file-main { flex-wrap:wrap; }.file-identity { flex-basis:calc(100% - 40px); }.file-type { margin-left:29px; }.file-status { margin-left:auto; }.upload-summary { padding:17px; } }
@media(max-width:850px) { .upload-layout { grid-template-columns:minmax(0,1fr); }.upload-aside { position:static; }.upload-summary { display:block; }.group-fields { grid-template-columns:minmax(0,1.7fr) minmax(0,1fr) minmax(0,.75fr); }.sn-field { grid-column:auto; }.file-main { flex-wrap:nowrap; }.file-identity { flex-basis:auto; }.file-type,.file-status { margin-left:0; }.target-list { max-height:150px; }.summary-counts { max-width:300px; }.upload-heading { align-items:flex-start; }.source-row { flex-wrap:wrap; }.next-run label { flex-basis:215px; } }
@media(max-width:560px) { .group-fields { grid-template-columns:repeat(2,minmax(0,1fr)); padding:18px 16px; }.sn-field { grid-column:1/-1; }.group-header { padding:16px; }.files-heading { margin:0 16px 10px; }.file-list,.file-drop { margin:0 16px 18px; }.file-main { flex-wrap:wrap; }.file-identity { flex-basis:calc(100% - 40px); }.file-type { margin-left:29px; }.file-status { margin-left:auto; }.next-run { flex-direction:column; align-items:stretch; padding:17px 16px; gap:16px; }.next-run label { flex-basis:auto; }.upload-heading { flex-wrap:wrap; gap:13px; }.upload-heading h2 { font-size:18px; }.secondary-button { padding:9px 12px; }.source-row strong { font-size:12px; } }
@media(prefers-reduced-motion:reduce) { .spinning { animation:none; } }
</style>

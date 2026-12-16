<template>
  <AgingWorkspaceShell active="download">
  <div class="ot3-download-view">
    <div class="page-header">
      <div>
        <span class="page-title">{{ t('ot3Download.title') }}</span>
        <p class="page-description">{{ t('ot3Download.description') }}</p>
      </div>
      <el-button type="primary" :icon="Plus" :disabled="downloading" @click="addDevice">
        {{ t('ot3Download.addDevice') }}
      </el-button>
    </div>

    <el-card class="ot3-download-card" shadow="never">
      <template #header>
        <div class="card-header">
          <span>{{ t('ot3Download.configuration') }}</span>
          <el-tag v-if="selectedDevice" type="info">
            {{ ot3DeviceLabel(selectedDevice) }}
          </el-tag>
        </div>
      </template>

      <div class="download-form-row">
        <label class="form-field robot-field">
          <span>{{ t('ot3Download.robot') }}</span>
          <el-select
            v-model="selectedIp"
            :disabled="downloading"
            filterable
            :placeholder="t('ot3Download.robotPlaceholder')"
            @change="clearResults"
          >
            <el-option
              v-for="device in deviceOptions"
              :key="device.ip"
              :label="ot3DeviceLabel(device)"
              :value="device.ip"
            />
          </el-select>
        </label>
        <el-button :icon="Plus" :disabled="downloading" @click="addDevice">{{ t('ot3Download.addDevice') }}</el-button>
        <RouterLink :to="{ name: 'GripperMachineMonitor' }">{{ t('ot3Download.sharedDevices') }}</RouterLink>
        <div class="form-hint">{{ t('ot3Download.robotHint') }}</div>
      </div>

      <div class="device-config-list">
        <div v-for="device in devices" :key="device.id" class="device-config-row">
          <el-input v-model="device.name" :disabled="downloading" class="device-name-input" :placeholder="t('ot3Download.deviceNamePlaceholder')" @change="persistDevices" />
          <el-input v-model="device.ip" :disabled="downloading" class="device-ip-input" placeholder="192.168.6.66" @change="handleDeviceChange(device)" />
          <el-button type="primary" link :disabled="selectedIp === device.ip || downloading" @click="selectDevice(device)">{{ t('ot3Download.useDevice') }}</el-button>
          <el-button :icon="Delete" text type="danger" :disabled="devices.length <= 1 || downloading" @click="removeDevice(device.id)" />
        </div>
      </div>

      <div class="folder-heading">
        <div>
          <h3>{{ t('ot3Download.folders') }}</h3>
          <p>{{ t('ot3Download.folderHint') }}</p>
        </div>
        <el-button type="primary" plain :icon="Plus" :disabled="downloading" @click="addFolder">
          {{ t('ot3Download.addFolder') }}
        </el-button>
      </div>

      <div v-if="folders.length" class="folder-list">
        <div v-for="folder in folders" :key="folder.id" class="folder-row">
          <el-checkbox v-model="folder.enabled" :disabled="downloading" :aria-label="folder.path" @change="persistFolders" />
          <el-input
            v-model="folder.path" :disabled="downloading"
            class="folder-input"
            :placeholder="t('ot3Download.folderPlaceholder')"
            @change="handleFolderPathChange(folder)"
          />
          <label class="folder-local-field">
            <span>{{ t('ot3Download.localSubfolder') }}</span>
            <el-input
              v-model="folder.localSubfolder" :disabled="downloading"
              class="folder-local-input"
              :placeholder="t('ot3Download.localSubfolderPlaceholder')"
              @change="persistFolders"
            />
          </label>
          <el-button :icon="Search" :loading="folder.loading" :disabled="!selectedIp || !folder.path.trim() || downloading" @click="inspectFolder(folder)">
            {{ t('ot3Download.findData') }}
          </el-button>
          <el-button :icon="Download" type="primary" :loading="folder.downloading" :disabled="!folder.selectedPaths.length || folder.loading || downloading" @click="downloadFolder(folder)">
            {{ t('common.actions.download') }}
          </el-button>
          <el-button :icon="Delete" text type="danger" :disabled="downloading" @click="removeFolder(folder.id)" />
          <div v-if="folder.error" class="folder-error">{{ folder.error }}</div>
          <div v-if="folder.entries.length" class="history-selection">
            <label class="history-label">{{ t('ot3Download.selectData') }}</label>
            <el-select v-model="folder.selectedPaths" multiple filterable collapse-tags collapse-tags-tooltip :disabled="folder.loading || downloading" :placeholder="t('ot3Download.selectDataPlaceholder')" :aria-label="t('ot3Download.selectData')">
              <el-option v-for="entry in folder.entries" :key="entry.path" :value="entry.path" :label="entry.name + (entry.modified_at ? ' · ' + formatTime(entry.modified_at) : '')">
                <span :title="entry.path">{{ entry.name }}</span>
                <span class="entry-time">{{ formatTime(entry.modified_at) }}</span>
              </el-option>
            </el-select>
            <div class="selection-actions">
              <el-button link :disabled="folder.loading || downloading" @click="folder.selectedPaths = folder.entries.map(entry => entry.path)">{{ t('ot3Download.selectAll') }}</el-button>
              <el-button link :disabled="folder.loading || downloading" @click="folder.selectedPaths = folder.entries.slice(0, 1).map(entry => entry.path)">{{ t('ot3Download.latestOnly') }}</el-button>
              <span>{{ t('ot3Download.dataSummary', { selected: folder.selectedPaths.length, total: folder.entries.length }) }}</span>
            </div>
          </div>
        </div>
      </div>
      <el-empty v-else :description="t('ot3Download.noFolders')">
        <el-button type="primary" :disabled="downloading" @click="addFolder">{{ t('ot3Download.addFolder') }}</el-button>
      </el-empty>

      <div class="download-all-row">
        <span>{{ t('ot3Download.selectedSummary', { count: enabledFolders.length }) }}</span>
        <el-button type="primary" :icon="Download" :loading="downloadingAll" :disabled="!selectedIp || enabledFolders.length === 0 || downloading || folders.some(folder => folder.loading)" @click="downloadSelected">
          {{ t('ot3Download.downloadSelected') }}
        </el-button>
      </div>
    </el-card>
  </div>
  </AgingWorkspaceShell>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { pmiApi } from '@/scripts/api/ot3Pmi'
import { ElMessage } from 'element-plus'
import { Delete, Download, Plus, Search } from '@element-plus/icons-vue'
import { agingOt3Api, gripperPmiLifetimeApi, type RobotFileEntry } from '@/scripts/api'
import type { AgingOt3Device } from '@/scripts/api/agingLive'
import { ot3DeviceLabel } from '@/scripts/modules/aging-validation/liveModel'
import { useAppLocale } from '@/i18n'
import AgingWorkspaceShell from './AgingWorkspaceShell.vue'
import { sortDownloadEntries, reconcileDownloadSelection } from '@/scripts/modules/aging-validation/downloadSelection'

const route = useRoute()
const isPmi = route.query.test_type === 'ot3_pmi'
const { locale, t } = useAppLocale()
const STORAGE_KEY = `production-scripts:ot3-download-folders:${isPmi ? 'ot3_pmi' : 'gripper'}`
const DEVICES_STORAGE_KEY = `production-scripts:ot3-download-devices:${isPmi ? 'ot3_pmi' : 'gripper'}`
const defaultPath = isPmi ? '/data/testing_data/gantry-z-lifetime-test' : '/data/testing_data/gripper_lifetime_test'

interface FolderConfig {
  id: string
  path: string
  localSubfolder: string
  enabled: boolean
  loading: boolean
  downloading: boolean
  entries: RobotFileEntry[]
  selectedPaths: string[]
  requestId: number
  error: string
}

interface ManualDevice {
  id: string
  name: string
  ip: string
}

const devices = ref<ManualDevice[]>([])
const sharedDevices = ref<AgingOt3Device[]>([])
const selectedIp = ref('')
const downloadingAll = ref(false)
const folders = ref<FolderConfig[]>([])

const deviceOptions = computed(() => [...new Map(
  [...devices.value, ...sharedDevices.value].filter(device => device.ip).map(device => [device.ip, device]),
).values()])
const selectedDevice = computed(() => deviceOptions.value.find(device => device.ip === selectedIp.value))
const enabledFolders = computed(() => folders.value.filter(folder => folder.enabled))
const downloading = computed(() => downloadingAll.value || folders.value.some(folder => folder.downloading))

function createFolder(path = '', localSubfolder = ''): FolderConfig {
  return { id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, path, localSubfolder, enabled: true, loading: false, downloading: false, entries: [], selectedPaths: [], requestId: 0, error: '' }
}

function persistFolders() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(folders.value.map(folder => ({ path: folder.path, localSubfolder: folder.localSubfolder, enabled: folder.enabled }))))
  } catch { /* storage is optional */ }
}

function loadFolders() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved = raw ? JSON.parse(raw) : []
    if (Array.isArray(saved) && saved.length) {
      folders.value = saved.filter(item => typeof item?.path === 'string').map(item => ({ ...createFolder(item.path, String(item.localSubfolder || '')), enabled: item.enabled !== false }))
      return
    }
  } catch { /* use default */ }
  folders.value = [createFolder(defaultPath)]
}

function createDevice(name = '', ip = ''): ManualDevice {
  return { id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, name, ip }
}

function persistDevices() {
  try {
    localStorage.setItem(DEVICES_STORAGE_KEY, JSON.stringify(devices.value.map(({ name, ip }) => ({ name, ip }))))
  } catch { /* storage is optional */ }
}

function loadDevices() {
  try {
    const raw = localStorage.getItem(DEVICES_STORAGE_KEY)
    const saved = raw ? JSON.parse(raw) : []
    if (Array.isArray(saved)) {
      devices.value = saved.filter(item => typeof item?.ip === 'string').map(item => createDevice(String(item.name || ''), item.ip.trim()))
    }
  } catch { /* use an empty list */ }
  if (!devices.value.length) devices.value = [createDevice('', '')]
  selectedIp.value = devices.value.find(device => device.ip)?.ip || ''
}

function addDevice() {
  const device = createDevice('', '')
  devices.value.push(device)
  selectedIp.value = device.ip
  clearResults()
  persistDevices()
}

function selectDevice(device: ManualDevice) {
  selectedIp.value = device.ip
  clearResults()
}

function handleDeviceChange(device: ManualDevice) {
  if (selectedIp.value === device.ip || !selectedIp.value) selectedIp.value = device.ip
  clearResults()
  persistDevices()
}

function removeDevice(id: string) {
  const removed = devices.value.find(device => device.id === id)
  devices.value = devices.value.filter(device => device.id !== id)
  if (!devices.value.length) devices.value = [createDevice('', '')]
  if (removed?.ip === selectedIp.value && !selectedDevice.value) selectedIp.value = deviceOptions.value[0]?.ip || ''
  persistDevices()
  clearResults()
}

function validateDevice() {
  if (!selectedIp.value.trim()) {
    ElMessage.warning(t('ot3Download.enterDeviceIp'))
    return false
  }
  return true
}

function clearResults() {
  folders.value.forEach(folder => { folder.requestId++; folder.entries = []; folder.selectedPaths = []; folder.loading = false; folder.error = '' })
}

function handleFolderPathChange(folder: FolderConfig) {
  folder.requestId++
  folder.entries = []
  folder.selectedPaths = []
  folder.loading = false
  folder.error = ''
  persistFolders()
}

function addFolder() {
  folders.value.push(createFolder())
  persistFolders()
}

function removeFolder(id: string) {
  folders.value = folders.value.filter(folder => folder.id !== id)
  persistFolders()
}

async function inspectFolder(folder: FolderConfig) {
  if (!validateDevice() || !folder.path.trim()) return
  const ip = selectedIp.value, path = folder.path.trim(), requestId = ++folder.requestId
  const previous = [...folder.selectedPaths]
  folder.loading = true; folder.error = ''
  try {
    const response = await agingOt3Api.listFiles(ip, path)
    if (folder.requestId !== requestId || selectedIp.value !== ip || folder.path.trim() !== path) return
    folder.entries = sortDownloadEntries(response.data.entries)
    folder.selectedPaths = reconcileDownloadSelection(folder.entries, previous)
    if (!folder.entries.length) throw new Error(t('ot3Download.noData'))
    persistFolders()
  } catch (error: any) {
    if (folder.requestId !== requestId) return
    folder.entries = []; folder.selectedPaths = []
    folder.error = error?.response?.data?.detail?.message || error?.message || t('errors.unknown')
  } finally { if (folder.requestId === requestId) folder.loading = false }
}

function formatTime(timestamp: number | null) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString(locale.value) : ''
}

async function downloadFolder(folder: FolderConfig) {
  if (!validateDevice() || !folder.selectedPaths.length || folder.loading || folder.downloading) return
  const ip = selectedIp.value, paths = [...folder.selectedPaths]
  const localSubfolder = folder.localSubfolder.trim().replace(/\\/g, '/')
  folder.downloading = true; folder.error = ''
  const failures: string[] = []
  try {
    for (const path of paths) {
      try {
        const response = await agingOt3Api.downloadFileToServer(ip, path, localSubfolder)
        const savedPath = response.data.data?.local_path
        ElMessage.success(t('ot3Download.downloaded', { path: savedPath || 'LifetimeTestData' }))
      } catch (error: any) {
        failures.push(`${path}: ${error?.response?.data?.detail?.message || error?.message || t('errors.unknown')}`)
      }
    }
    folder.error = failures.join('\n')
  } finally { folder.downloading = false }
}

async function downloadSelected() {
  if (!validateDevice()) return
  downloadingAll.value = true
  try {
    for (const folder of enabledFolders.value) {
      if (!folder.entries.length) await inspectFolder(folder)
      if (folder.selectedPaths.length) await downloadFolder(folder)
    }
  } finally { downloadingAll.value = false }
}

onMounted(async () => {
  loadFolders()
  loadDevices()
  try {
    sharedDevices.value = isPmi ? (await pmiApi.snapshot()).data.devices : (await gripperPmiLifetimeApi.listOt3Devices()).data
    if (typeof route.query.ip === 'string' && deviceOptions.value.some(d => d.ip === route.query.ip)) selectedIp.value = route.query.ip
    if (!selectedIp.value && !downloading.value && devices.value.every(device => !device.ip)) {
      selectedIp.value = sharedDevices.value[0]?.ip ?? ''
    }
  } catch {
    ElMessage.error(t('ot3Download.sharedDevicesFailed'))
  }
})
</script>

<style scoped>
.ot3-download-view { padding:24px 0 0; margin:0; }
.page-header { display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:20px; }
.page-title { font-size:24px; font-weight:700; color:#1f2937; }
.page-description { margin:8px 0 0; color:#6b7280; }
.ot3-download-card { border-radius:12px; }
.card-header, .folder-heading, .download-all-row { display:flex; justify-content:space-between; align-items:center; gap:16px; }
.download-alert { margin-bottom:18px; }
.download-form-row { display:flex; align-items:flex-end; gap:18px; margin-bottom:26px; }
.form-field { display:flex; flex-direction:column; gap:7px; color:#374151; font-size:13px; font-weight:600; }
.robot-field { width:420px; }
.form-hint, .folder-heading p { color:#6b7280; font-size:13px; margin:0 0 2px; }
.device-config-list { display:flex; flex-direction:column; gap:8px; margin:-10px 0 24px; }
.device-config-row { display:flex; align-items:center; gap:8px; }
.device-name-input { width:220px; }
.device-ip-input { width:220px; }
.folder-heading { border-top:1px solid #ebeef5; padding-top:20px; }
.folder-heading h3 { margin:0 0 6px; font-size:16px; }
.folder-list { display:flex; flex-direction:column; gap:12px; margin:16px 0 22px; }
.folder-row { position:relative; display:flex; align-items:center; gap:8px; flex-wrap:wrap; padding:12px; border:1px solid #ebeef5; border-radius:8px; }
.folder-input { flex:1 1 360px; min-width:260px; }
.folder-local-field { display:flex; flex-direction:column; gap:4px; color:#6b7280; font-size:11px; }
.folder-local-input { flex:0 1 260px; min-width:220px; }
.folder-error { white-space:pre-wrap; overflow-wrap:anywhere; flex-basis:100%; color:#f56c6c; font-size:12px; padding-left:26px; }
.history-selection { flex-basis:100%; padding-left:26px; display:grid; gap:8px; min-width:0; }.history-selection .el-select { width:100%; }.history-label { color:#374151; font-size:12px; }.selection-actions { display:flex; align-items:center; gap:12px; flex-wrap:wrap; color:#6b7280; font-size:12px; }.entry-time { margin-left:16px; color:#909399; font-size:12px; }
.download-all-row { border-top:1px solid #ebeef5; padding-top:18px; color:#6b7280; font-size:13px; }
@media (max-width: 760px) { .download-form-row { display:block; } .robot-field { width:100%; } .form-hint { margin-top:8px; } .page-header { gap:12px; flex-wrap:wrap; } .device-config-row { flex-wrap:wrap; } .device-name-input,.device-ip-input { width:100%; } .folder-input,.folder-local-input { min-width:0; width:100%; }.folder-local-field { flex-basis:100%; }.download-all-row { flex-wrap:wrap; } }
</style>

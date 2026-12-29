<template>
  <div class="software-view">
    <div class="page-header">
      <div>
        <div class="page-title">{{ t('devices.software.title') }}</div>
        <p class="page-desc">{{ t('devices.software.description') }}</p>
      </div>
      <el-button :icon="Refresh" :loading="refreshing" @click="refreshAll">{{ t('devices.software.refresh') }}</el-button>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="t('devices.software.tabs.upgrade')" name="upgrade">
        <section class="panel">
          <div class="section-title">{{ t('devices.software.imageTitle') }}</div>
          <div class="image-toolbar">
            <el-select v-model="selectedImage" filterable class="image-select" :placeholder="t('devices.software.selectImage')" :loading="catalogLoading">
              <el-option v-for="image in images" :key="image.name" :label="image.label || image.name" :value="image.name" />
            </el-select>
            <el-select v-model="source" class="source-select" @change="loadCatalog">
              <el-option :label="t('devices.software.source.local')" value="local" />
              <el-option :label="t('devices.software.source.github')" value="github" />
            </el-select>
            <el-select v-if="source === 'github'" v-model="channel" class="channel-select" @change="loadCatalog">
              <el-option :label="t('devices.software.channel.release')" value="release" />
              <el-option :label="t('devices.software.channel.beta')" value="beta" />
            </el-select>
          </div>
          <p v-if="catalogHint" class="hint">{{ catalogHint }}</p>
        </section>

        <section class="panel">
          <div class="section-heading">
            <div class="section-title">{{ t('devices.software.robotsTitle') }}</div>
            <div class="section-actions">
              <el-button size="small" @click="toggleSelectAll">{{ allSelected ? t('devices.software.clearSelection') : t('devices.software.selectAll') }}</el-button>
              <span class="hint">{{ t('devices.software.selectedCount', { count: selectedIps.length }) }}</span>
            </div>
          </div>
          <div v-if="robotsLoading" class="empty-state">{{ t('devices.software.loadingRobots') }}</div>
          <el-empty v-else-if="!robots.length" :description="t('devices.software.noRobots')" />
          <div v-else class="robot-grid">
            <button
              v-for="robot in robots"
              :key="robot.ip"
              type="button"
              class="robot-card"
              :class="{ selected: selectedIps.includes(robot.ip) }"
              @click="toggleRobot(robot.ip)"
            >
              <img :src="flexLogo" alt="Flex" class="robot-logo" />
              <div class="robot-meta">
                <strong>{{ robotDisplayName(robot) }}</strong>
                <span>{{ robot.api_version || t('devices.software.unknownVersion') }}</span>
                <small>{{ robot.ip }}</small>
              </div>
            </button>
          </div>
        </section>

        <div class="upgrade-actions">
          <el-button type="primary" :disabled="!canUpgrade" :loading="upgrading" @click="confirmUpgrade">
            {{ t('devices.software.upgrade') }}
          </el-button>
          <span class="hint">{{ t('devices.software.upgradeHint') }}</span>
        </div>
      </el-tab-pane>

      <el-tab-pane :label="t('devices.software.tabs.schedule')" name="schedule">
        <section class="panel">
          <div class="section-title">{{ t('devices.software.scheduleHint') }}</div>
          <div class="robot-grid compact">
            <button
              v-for="robot in robots"
              :key="`schedule-${robot.ip}`"
              type="button"
              class="robot-card"
              :class="{ selected: scheduleIps.includes(robot.ip) }"
              @click="toggleScheduleRobot(robot.ip)"
            >
              <img :src="flexLogo" alt="Flex" class="robot-logo" />
              <div class="robot-meta">
                <strong>{{ robotDisplayName(robot) }}</strong>
                <span>{{ robot.api_version || t('devices.software.unknownVersion') }}</span>
              </div>
            </button>
          </div>
          <div class="upgrade-actions">
            <el-button type="primary" :disabled="!scheduleIps.length" @click="scheduleDialogVisible = true">
              {{ t('devices.software.createSchedule') }}
            </el-button>
            <span class="hint">{{ t('devices.software.selectedCount', { count: scheduleIps.length }) }}</span>
          </div>
        </section>

        <section class="panel">
          <div class="section-title">{{ t('devices.software.scheduleList') }}</div>
          <el-table :data="schedules" stripe :empty-text="t('devices.software.noSchedules')">
            <el-table-column :label="t('devices.software.channelLabel')" width="120">
              <template #default="{ row }">{{ t(`devices.software.channel.${row.channel}`) }}</template>
            </el-table-column>
            <el-table-column :label="t('devices.software.intervalLabel')" width="120">
              <template #default="{ row }">{{ t(`devices.software.interval.${row.interval}`) }}</template>
            </el-table-column>
            <el-table-column :label="t('devices.software.targets')" min-width="220">
              <template #default="{ row }">{{ scheduleTargets(row) }}</template>
            </el-table-column>
            <el-table-column :label="t('devices.software.lastVersion')" width="140">
              <template #default="{ row }">{{ row.last_version || '—' }}</template>
            </el-table-column>
            <el-table-column :label="t('devices.software.enabled')" width="100">
              <template #default="{ row }">
                <el-switch :model-value="row.enabled" @change="(value: boolean) => toggleSchedule(row.id, value)" />
              </template>
            </el-table-column>
            <el-table-column width="100">
              <template #default="{ row }">
                <el-button type="danger" link @click="removeSchedule(row.id)">{{ t('common.actions.delete') }}</el-button>
              </template>
            </el-table-column>
          </el-table>
        </section>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="scheduleDialogVisible" :title="t('devices.software.createSchedule')" width="min(480px, 94vw)">
      <el-form label-position="top">
        <el-form-item :label="t('devices.software.channelLabel')">
          <el-select v-model="scheduleChannel" style="width: 100%">
            <el-option :label="t('devices.software.channel.release')" value="release" />
            <el-option :label="t('devices.software.channel.beta')" value="beta" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('devices.software.intervalLabel')">
          <el-select v-model="scheduleInterval" style="width: 100%">
            <el-option :label="t('devices.software.interval.daily')" value="daily" />
            <el-option :label="t('devices.software.interval.weekly')" value="weekly" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="scheduleDialogVisible = false">{{ t('common.actions.cancel') }}</el-button>
        <el-button type="primary" :loading="savingSchedule" @click="createSchedule">{{ t('common.actions.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="progressVisible" :title="t('devices.software.progressTitle')" width="min(860px, 96vw)" :close-on-click-modal="false">
      <p class="hint">{{ activeJob?.message || t('devices.software.progressHint') }}</p>
      <el-table :data="activeJob?.robots || []" stripe>
        <el-table-column :label="t('devices.software.robot')" min-width="180">
          <template #default="{ row }">
            <div class="progress-robot">
              <img :src="flexLogo" alt="Flex" class="robot-logo small" />
              <div>
                <strong>{{ robotDisplayName(row) }}</strong>
                <div class="hint">{{ row.ip }} · {{ row.api_version || t('devices.software.unknownVersion') }}</div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('devices.software.status')" width="110">
          <template #default="{ row }">{{ t(`devices.software.states.${row.status}`) }}</template>
        </el-table-column>
        <el-table-column :label="t('devices.software.progress')" min-width="220">
          <template #default="{ row }">
            <el-progress :percentage="row.progress || 0" :status="row.status === 'failed' ? 'exception' : row.status === 'success' ? 'success' : undefined" />
            <div class="hint">{{ row.message }}</div>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Refresh } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import flexLogo from '@/assets/FLEX-MDypp_Sf.png'
import { useAppLocale } from '@/i18n'
import { useRobotScanStore } from '@/scripts/stores/robotScan'
import {
  softwareManagementApi,
  type SoftwareImage,
  type SoftwareRobot,
  type SoftwareSchedule,
  type SoftwareUpgradeJob,
} from '@/scripts/api/softwareManagement'

const { t } = useAppLocale()
const robotScanStore = useRobotScanStore()
const activeTab = ref('upgrade')
const source = ref<'local' | 'github'>('local')
const channel = ref<'release' | 'beta'>('release')
const images = ref<SoftwareImage[]>([])
const selectedImage = ref('')
const catalogLoading = ref(false)
const catalogHint = ref('')
const robots = ref<SoftwareRobot[]>([])
const robotsLoading = ref(false)
const selectedIps = ref<string[]>([])
const scheduleIps = ref<string[]>([])
const schedules = ref<SoftwareSchedule[]>([])
const refreshing = ref(false)
const upgrading = ref(false)
const progressVisible = ref(false)
const activeJob = ref<SoftwareUpgradeJob | null>(null)
const scheduleDialogVisible = ref(false)
const scheduleChannel = ref<'release' | 'beta'>('release')
const scheduleInterval = ref<'daily' | 'weekly'>('daily')
const savingSchedule = ref(false)
let pollTimer: number | null = null
let catalogRequestId = 0

const selectedImageMeta = computed(() => images.value.find(image => image.name === selectedImage.value) || null)
const canUpgrade = computed(() => Boolean(selectedImage.value && selectedIps.value.length))
const allSelected = computed(() => robots.value.length > 0 && selectedIps.value.length === robots.value.length)

function robotDisplayName(robot: SoftwareRobot): string {
  const live = robots.value.find(item => item.ip === robot.ip)
  const candidates = [live?.name, robot.name]
  return candidates.find(name => Boolean(name && name !== robot.ip)) || robot.name || robot.ip || ''
}

function scheduleTargets(row: SoftwareSchedule): string {
  return (row.robots || []).map(robot => robotDisplayName(robot)).join(', ')
}

function errorMessage(error: any): string {
  return error?.response?.data?.detail?.message || error?.response?.data?.detail || error?.message || t('errors.unknown')
}

async function loadCatalog() {
  const requestId = ++catalogRequestId
  const requestedSource = source.value
  const requestedChannel = channel.value
  catalogLoading.value = true
  catalogHint.value = ''
  try {
    const response = await softwareManagementApi.catalog(requestedSource, requestedChannel)
    if (requestId !== catalogRequestId) return
    images.value = response.data.images || []
    if (!images.value.some(image => image.name === selectedImage.value)) {
      selectedImage.value = images.value[0]?.name || ''
    }
    if (requestedSource === 'local' && response.data.directory) {
      catalogHint.value = t('devices.software.localDirectory', { path: response.data.directory })
    }
    if (response.data.github_error) catalogHint.value = t('devices.software.githubFallback', { error: response.data.github_error })
    if (!images.value.length) catalogHint.value = t('devices.software.noImages')
  } catch (error) {
    if (requestId !== catalogRequestId) return
    images.value = []
    catalogHint.value = errorMessage(error)
  } finally {
    if (requestId === catalogRequestId) catalogLoading.value = false
  }
}

async function loadRobots() {
  robotsLoading.value = true
  try {
    try {
      await robotScanStore.refreshScan({ silent: true })
    } catch {
      // Keep using the last scan cache if a live scan cannot start.
    }
    const response = await softwareManagementApi.robots()
    robots.value = response.data.robots || []
    selectedIps.value = selectedIps.value.filter(ip => robots.value.some(robot => robot.ip === ip))
    scheduleIps.value = scheduleIps.value.filter(ip => robots.value.some(robot => robot.ip === ip))
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    robotsLoading.value = false
  }
}

async function loadSchedules() {
  try {
    const response = await softwareManagementApi.schedules()
    schedules.value = response.data.schedules || []
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function refreshAll() {
  refreshing.value = true
  try {
    await Promise.all([loadCatalog(), loadRobots(), loadSchedules()])
  } finally {
    refreshing.value = false
  }
}

function toggleRobot(ip: string) {
  selectedIps.value = selectedIps.value.includes(ip)
    ? selectedIps.value.filter(item => item !== ip)
    : [...selectedIps.value, ip]
}

function toggleScheduleRobot(ip: string) {
  scheduleIps.value = scheduleIps.value.includes(ip)
    ? scheduleIps.value.filter(item => item !== ip)
    : [...scheduleIps.value, ip]
}

function toggleSelectAll() {
  selectedIps.value = allSelected.value ? [] : robots.value.map(robot => robot.ip)
}

async function confirmUpgrade() {
  if (!canUpgrade.value || !selectedImageMeta.value) return
  try {
    await ElMessageBox.confirm(
      t('devices.software.confirmUpgrade', {
        version: selectedImageMeta.value.version,
        count: selectedIps.value.length,
      }),
      t('devices.software.upgrade'),
      { type: 'warning', confirmButtonText: t('devices.software.upgrade'), cancelButtonText: t('common.actions.cancel') },
    )
  } catch {
    return
  }
  upgrading.value = true
  try {
    const response = await softwareManagementApi.upgrade({
      ips: selectedIps.value,
      source: source.value,
      channel: channel.value,
      image: selectedImageMeta.value.name,
      version: selectedImageMeta.value.version,
    })
    activeJob.value = response.data
    progressVisible.value = true
    startPolling(response.data.id)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    upgrading.value = false
  }
}

function startPolling(jobId: string) {
  stopPolling()
  pollTimer = window.setInterval(async () => {
    try {
      const response = await softwareManagementApi.job(jobId)
      activeJob.value = response.data
      if (!['queued', 'running'].includes(response.data.status)) {
        stopPolling()
        await loadRobots()
      }
    } catch (error) {
      stopPolling()
      ElMessage.error(errorMessage(error))
    }
  }, 2000)
}

function stopPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

async function createSchedule() {
  savingSchedule.value = true
  try {
    await softwareManagementApi.createSchedule({
      ips: scheduleIps.value,
      channel: scheduleChannel.value,
      interval: scheduleInterval.value,
      robots: robots.value
        .filter(robot => scheduleIps.value.includes(robot.ip))
        .map(robot => ({
          ip: robot.ip,
          name: robotDisplayName(robot),
          api_version: robot.api_version,
        })),
    })
    scheduleDialogVisible.value = false
    ElMessage.success(t('devices.software.scheduleCreated'))
    await loadSchedules()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    savingSchedule.value = false
  }
}

async function toggleSchedule(id: string, enabled: boolean) {
  try {
    await softwareManagementApi.setScheduleEnabled(id, enabled)
    await loadSchedules()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function removeSchedule(id: string) {
  try {
    await ElMessageBox.confirm(t('devices.software.deleteSchedule'), t('common.actions.delete'), {
      type: 'warning',
      confirmButtonText: t('common.actions.delete'),
      cancelButtonText: t('common.actions.cancel'),
    })
    await softwareManagementApi.deleteSchedule(id)
    await loadSchedules()
  } catch (error: any) {
    if (error !== 'cancel') ElMessage.error(errorMessage(error))
  }
}

onMounted(() => {
  void refreshAll()
})

onUnmounted(() => {
  stopPolling()
})
</script>

<style scoped>
.software-view {
  --console-text: #1f2a37;
  --console-muted: #6b7280;
  --console-border: #e6ebf2;
  height: 100%;
  padding: 16px 20px 24px;
  background: #fff;
  color: var(--console-text);
  overflow: auto;
}
.page-header, .section-heading, .upgrade-actions, .image-toolbar, .progress-robot {
  display: flex;
  align-items: center;
  gap: 12px;
}
.page-header, .section-heading { justify-content: space-between; }
.page-title { font-size: 16px; font-weight: 650; }
.page-desc, .hint { color: var(--console-muted); font-size: 13px; margin: 6px 0 0; }
.panel {
  border: 1px solid var(--console-border);
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 16px;
  background: #fff;
}
.section-title { font-weight: 650; margin-bottom: 12px; }
.image-select { min-width: 320px; flex: 1; }
.source-select, .channel-select { width: 140px; }
.robot-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 10px;
}
.robot-card {
  display: flex;
  align-items: center;
  gap: 10px;
  border: 1px solid var(--console-border);
  background: #f8fafc;
  border-radius: 10px;
  padding: 10px;
  text-align: left;
  cursor: pointer;
}
.robot-card.selected { border-color: #2563eb; background: #eff6ff; }
.robot-logo { width: 36px; height: 36px; object-fit: contain; }
.robot-logo.small { width: 28px; height: 28px; }
.robot-meta { display: flex; flex-direction: column; min-width: 0; }
.robot-meta span, .robot-meta small { color: var(--console-muted); font-size: 12px; }
.empty-state { color: var(--console-muted); padding: 16px 0; }
</style>

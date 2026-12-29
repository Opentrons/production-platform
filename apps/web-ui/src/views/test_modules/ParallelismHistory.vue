<template>
  <el-drawer v-model="open" :title="tr('history')" size="min(960px, 100%)" append-to-body>
    <div class="toolbar">
      <el-button v-if="selected" :icon="ArrowLeft" @click="show('')">{{ tr('back') }}</el-button>
      <el-radio-group v-else v-model="filter" @change="changePage(1)">
        <el-radio-button value="all">{{ tr('allRuns') }}</el-radio-button>
        <el-radio-button value="running">{{ tr('activeRuns') }}</el-radio-button>
      </el-radio-group>
      <el-button class="right" :icon="Refresh" :loading="loading" @click="load()">{{ tr('reload') }}</el-button>
    </div>
    <el-alert v-if="error" type="error" :title="error" show-icon @close="error = ''" />
    <template v-if="!selected">
      <el-table :data="items" row-key="id" :empty-text="tr('noRuns')" highlight-current-row
        class="runs" @row-click="(row: HistoryItem) => show(row.id)">
        <el-table-column :label="tr('started')" min-width="160">
          <template #default="{ row }">{{ time(row.started_at) }}</template>
        </el-table-column>
        <el-table-column :label="tr('sn')" min-width="180">
          <template #default="{ row }">
            <strong>{{ row.robot_sn }}</strong>
            <div class="muted">{{ row.alias || row.ip }} · {{ tr(row.simulated ? 'sim' : 'live') }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="tr('test')" min-width="135">
          <template #default="{ row }">{{ profile(row.test) }}</template>
        </el-table-column>
        <el-table-column prop="operator_name" :label="tr('operator')" min-width="100" />
        <el-table-column :label="tr('verdict')" min-width="115">
          <template #default="{ row }">
            <el-tag :type="tone(row)">{{ verdict(row) }}</el-tag>
            <div v-if="row.active" class="muted">{{ row.measured }} / {{ row.total_points }}</div>
          </template>
        </el-table-column>
        <el-table-column width="104" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="show(row.id)">{{ tr('details') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination v-if="total > 20" :current-page="page" :total="total" :page-size="20"
        layout="prev, pager, next" @current-change="changePage" />
    </template>
    <template v-else-if="detail">
      <div class="heading">
        <strong>{{ detail.robot_sn }} · {{ profile(detail.test) }}</strong>
        <el-tag :type="tone(detail)">{{ verdict(detail) }}</el-tag>
        <el-tag :type="detail.simulated ? 'warning' : 'info'">{{ tr(detail.simulated ? 'sim' : 'live') }}</el-tag>
      </div>
      <el-descriptions border :column="2" size="small">
        <el-descriptions-item :label="tr('controller')">{{ [detail.alias, detail.ip].filter(Boolean).join(' · ') }}</el-descriptions-item>
        <el-descriptions-item :label="tr('operator')">{{ detail.operator_name }}</el-descriptions-item>
        <el-descriptions-item :label="tr('robot')">{{ detail.robot_ip }}</el-descriptions-item>
        <el-descriptions-item :label="tr('points')">{{ detail.measured }} / {{ detail.total_points }}</el-descriptions-item>
        <el-descriptions-item :label="tr('started')">{{ time(detail.started_at) }}</el-descriptions-item>
        <el-descriptions-item :label="tr('finished')">{{ time(detail.finished_at) }}</el-descriptions-item>
      </el-descriptions>
      <el-alert v-if="detail.error" type="error" :title="detail.error" :closable="false" />
      <section class="reports">
        <div class="heading">
          <strong>{{ tr('summary') }} · {{ detail.completed_sections.length }}/4</strong>
          <el-tag v-for="(name, key) in profiles" :key="key" :type="detail.completed_sections.includes(key) ? 'success' : 'info'">
            {{ name }}
          </el-tag>
        </div>
        <div class="toolbar">
          <el-button :icon="Download" :disabled="!detail.has_original" @click="download(true)">{{ tr('original') }}</el-button>
          <el-button :icon="Download" :disabled="!detail.has_summary" @click="download(false)">{{ tr('combined') }}</el-button>
          <el-link v-if="detail.drive_url" type="primary" :href="detail.drive_url" target="_blank" rel="noopener noreferrer">
            {{ tr('openDrive') }}
          </el-link>
          <el-button v-else type="primary" :icon="Upload" :loading="uploading"
            :disabled="!detail.upload_ready || !!error" @click="upload">{{ tr('upload') }}</el-button>
        </div>
        <div v-if="!detail.upload_ready" class="muted">{{ tr('incomplete') }}</div>
      </section>
      <strong>{{ tr('measurement') }}</strong>
      <el-table :data="detail.result?.measurements ?? []" size="small" :empty-text="tr('empty')">
        <el-table-column :label="tr('position')" min-width="120">
          <template #default="{ row }">{{ row.mount }} · {{ row.point }} · {{ row.direction }}</template>
        </el-table-column>
        <el-table-column :label="tr('values')" min-width="170">
          <template #default="{ row }">{{ row.adjusted_values?.join(' / ') }}</template>
        </el-table-column>
        <el-table-column prop="difference" :label="tr('diff')" min-width="100" />
        <el-table-column prop="tolerance" :label="tr('limit')" min-width="100" />
        <el-table-column prop="attempts" :label="tr('attempts')" width="90" />
        <el-table-column :label="tr('verdict')" width="80">
          <template #default="{ row }"><b :class="{ fail: !row.pass }">{{ row.pass ? 'PASS' : 'FAIL' }}</b></template>
        </el-table-column>
      </el-table>
      <pre v-if="detail.result?.logs?.length">{{ detail.result.logs.join('\n') }}</pre>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { ArrowLeft, Download, Refresh, Upload } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { isAxiosError } from 'axios'
import { useAppLocale } from '@/i18n'
import { parallelism, profiles, type HistoryItem, type HistoryDetail, type Profile } from '@/scripts/modules/test_modules/parallelism'

const open = defineModel<boolean>({ required: true })
const { t } = useAppLocale()
const tr = (key: string, params: Record<string, string> = {}) => t('parallelism.' + key, params)
const items = ref<HistoryItem[]>([])
const detail = ref<HistoryDetail>()
const selected = ref('')
const filter = ref('all')
const loading = ref(false)
const uploading = ref(false)
const page = ref(1)
const total = ref(0)
const error = ref('')
const time = (value?: string) => value ? new Date(value).toLocaleString() : '—'
const profile = (key: Profile) => profiles[key]
const verdict = (item: HistoryItem) => {
  if (item.status !== 'cancelled' && typeof item.passed === 'boolean') return item.passed ? 'PASS' : 'FAIL'
  return tr(item.status)
}
const tone = (item: HistoryItem) => item.active ? 'primary' : item.status === 'cancelled' ? 'info'
  : item.passed ? 'success' : 'danger'
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined

function stop() {
  generation++
  clearTimeout(timer)
}

async function load(silent = false) {
  stop()
  const token = generation
  loading.value = !silent
  try {
    if (selected.value) {
      const next = await parallelism.detail(selected.value)
      if (generation === token) detail.value = next
    } else {
      const result = await parallelism.history(page.value, filter.value === 'running')
      if (generation !== token) return
      items.value = result.items
      total.value = result.total
      if (!items.value.length && page.value > 1) return changePage(1)
    }
    if (generation === token) error.value = ''
  } catch (reason) {
    if (generation !== token) return
    if (isAxiosError(reason) && reason.response?.status === 404) {
      detail.value = undefined
      error.value = tr('replaced')
      return
    }
    error.value = tr('loadError')
  } finally {
    if (generation === token) {
      loading.value = false
      if (open.value && (!selected.value || detail.value)) timer = setTimeout(() => load(true), 4000)
    }
  }
}

function show(id: string) {
  selected.value = id
  detail.value = undefined
  error.value = ''
  void load()
}

function changePage(next: number) {
  page.value = next
  void load()
}

async function download(original: boolean) {
  try {
    await parallelism.download(selected.value, original)
  } catch {
    ElMessage.error(tr('loadError'))
  }
}

async function upload() {
  const item = detail.value
  if (!item?.upload_ready || uploading.value) return
  uploading.value = true
  try {
    await ElMessageBox.confirm(tr('uploadConfirm', { sn: item.robot_sn, mode: tr(item.simulated ? 'sim' : 'live') }), tr('upload'))
    if (!open.value || selected.value !== item.id) return
    await parallelism.upload(item.id)
  } catch (reason) {
    if (reason !== 'cancel' && reason !== 'close') {
      ElMessage.error(isAxiosError(reason) && reason.response?.status === 409 ? tr('incomplete') : tr('uploadError'))
    }
  } finally {
    uploading.value = false
    if (open.value) void load(true)
  }
}

watch(open, visible => {
  if (!visible) return stop()
  page.value = 1
  show('')
})
onUnmounted(stop)
</script>

<style scoped>
.toolbar, .heading { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
.toolbar .el-button { margin: 0; }
.toolbar .right { margin-left: auto; }
.heading { font-size: 16px; }
.runs :deep(.el-table__row) { cursor: pointer; }
.muted { color: #61758b; font-size: 12px; }
.el-pagination { margin-top: 16px; justify-content: flex-end; }
.reports { padding: 16px; border-radius: 8px; background: #f2f6fa; margin: 18px 0; }
.reports .toolbar:last-child { margin-bottom: 0; }
.fail { color: #b42318; }
pre { padding: 14px; background: #142235; color: #dce7ee; white-space: pre-wrap; overflow-wrap: anywhere; border-radius: 6px; }
</style>

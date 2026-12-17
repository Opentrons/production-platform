<template>
  <section class="history-panel">
    <header><h2>{{ c.uploadHistory }}</h2><el-button :loading="loading" @click="refresh">{{ c.refreshHistory }}</el-button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!jobs.length && !loading">{{ c.noHistory }}</p>
    <el-table v-if="jobs.length" :data="jobs" row-key="id">
      <el-table-column :label="c.sn" prop="serial_number" min-width="155" />
      <el-table-column :label="c.stage" prop="progress" min-width="125" />
      <el-table-column :label="c.files" min-width="235">
        <template #default="{ row }"><strong>{{ row.filename }}</strong><small v-if="row.source_ip">{{ row.source_ip }}</small></template>
      </el-table-column>
      <el-table-column :label="c.result" min-width="200">
        <template #default="{ row }">
          <el-tag :type="row.status === 'success' ? 'success' : row.status === 'error' ? 'danger' : 'info'">{{ status(row) }}</el-tag>
          <small v-if="row.total_rows">{{ row.rows_written }} / {{ row.total_rows }} {{ c.rows }}</small>
          <small v-if="row.error" class="failure">{{ row.error }}</small>
        </template>
      </el-table-column>
      <el-table-column :label="c.updatedTime" min-width="145">
        <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
      </el-table-column>
      <el-table-column width="90">
        <template #default="{ row }">
          <el-button v-if="row.status === 'error' && row.phase !== 'review_required'" type="primary" link :loading="retrying === row.id" :disabled="!!retrying" @click="retry(row.id)">{{ c.retry }}</el-button>
        </template>
      </el-table-column>
    </el-table>
  </section>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useAppLocale } from '@/i18n'
import { agingWorkspaceEn, agingWorkspaceZh } from '@/i18n/locales/agingWorkspace'
import { gripperPmiLifetimeApi, type LifetimeUploadHistory } from '@/scripts/api'

const { locale } = useAppLocale()
const c = computed(() => locale.value === 'zh-CN' ? agingWorkspaceZh : agingWorkspaceEn)
const jobs = ref<LifetimeUploadHistory[]>([])
const loading = ref(false), retrying = ref(''), error = ref('')
let timer: ReturnType<typeof setInterval>
let disposed = false
const formatTime = (value: number) => new Intl.DateTimeFormat(locale.value, {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Shanghai',
}).format(value * 1000)

function status(job: LifetimeUploadHistory) {
  if (job.status === 'uploading') {
    if (job.phase === 'reading_ot3') return c.value.readingOt3
    if (job.phase === 'validating') return c.value.validatingData
    if (job.phase === 'writing') return c.value.writingSheet
  }
  return c.value[job.status]
}
async function refresh() {
  if (loading.value || document.hidden) return
  loading.value = true
  try {
    const { data } = await gripperPmiLifetimeApi.listUploads()
    if (!disposed) jobs.value = data
  } catch {
    if (!disposed) error.value = c.value.historyReadFailed
  } finally { loading.value = false }
}
async function retry(id: string) {
  retrying.value = id
  error.value = ''
  try {
    await gripperPmiLifetimeApi.retryUpload(id)
    await refresh()
  } catch (exception: any) {
    error.value = typeof exception?.response?.data?.detail === 'string' ? exception.response.data.detail : c.value.historyReadFailed
  } finally { retrying.value = '' }
}
onMounted(() => {
  void refresh()
  timer = setInterval(() => { void refresh() }, 5000)
})
onUnmounted(() => { disposed = true; clearInterval(timer) })
</script>
<style scoped>
.history-panel { min-width:0; margin-top:20px; padding:18px; border:1px solid #dfe7e3; border-radius:9px; background:#fff; }
.history-panel header { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; margin-bottom:10px; }
.history-panel h2 { margin:0; font-size:16px; color:#315d44; }
.history-panel small { display:block; margin-top:3px; overflow-wrap:anywhere; }
.failure { color:#b4534e; }
</style>

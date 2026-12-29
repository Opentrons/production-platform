<template>
  <el-drawer :model-value="true" :title="t('testManagement.history')" size="min(760px, 100vw)" @closed="emit('close')">
    <div class="history-toolbar">
      <el-input v-model="search" clearable :placeholder="t('testManagement.historySearch')" @keyup.enter="refresh()" @clear="refresh()" />
      <el-select v-model="statusFilter" clearable :placeholder="t('testManagement.historyStatus')" @change="refresh()">
        <el-option :label="t('testManagement.historyAll')" value="" />
        <el-option v-for="status in statuses" :key="status" :label="t('testManagement.runStatus.' + status)" :value="status" />
      </el-select>
      <el-select v-model="modeFilter" clearable :placeholder="t('testManagement.historyMode')" @change="refresh()">
        <el-option :label="t('testManagement.historyAll')" value="" />
        <el-option label="Xterm" value="xterm" />
        <el-option :label="t('testManagement.canvas')" value="canvas" />
      </el-select>
      <el-button :loading="loading" @click="refresh()">{{ t('testManagement.refresh') }}</el-button>
    </div>
    <el-alert v-if="failed" :title="t('testManagement.messages.syncFailed')" type="error" :closable="false" />
    <div ref="list" v-loading="loading" class="history-list">
      <el-empty v-if="!loading && !runs.length" :description="t('testManagement.noRuns')" />
      <article v-for="run in runs" :key="run.id" class="history-item">
        <div class="history-item-main">
          <strong class="history-title">{{ historyTitle(run) }}</strong>
          <div class="history-meta">
            <span>{{ run.device_ip || '—' }}</span>
            <span>{{ formatDate(run.created_at) }}</span>
            <span>{{ run.mode === 'xterm' ? 'Xterm' : t('testManagement.canvas') }}</span>
          </div>
        </div>
        <div class="history-item-side">
          <el-tag size="small" :type="statusType(run)">{{ t('testManagement.runStatus.' + run.status) }}</el-tag>
          <el-dropdown trigger="click" @command="handleAction($event, run.id)">
            <el-button class="history-more" text aria-label="More actions"><el-icon><MoreFilled /></el-icon></el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="open" :disabled="busy">{{ t(active(run) ? 'testManagement.resume' : 'testManagement.viewOutput') }}</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </article>
    </div>
    <template v-if="page > 1 || hasNext" #footer>
      <el-button :disabled="page === 1 || loading" @click="refresh(page - 1)">{{ t('testManagement.previousPage') }}</el-button>
      <span class="page">{{ page }}</span>
      <el-button :disabled="!hasNext || loading" @click="refresh(page + 1)">{{ t('testManagement.nextPage') }}</el-button>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { MoreFilled } from '@element-plus/icons-vue'
import { testCaseService, type ExecutionSummary, type TestExecutionStatus } from '@/scripts/modules/test_modules/testCaseService'

const props = defineProps<{ busy: boolean }>()
const emit = defineEmits<{ open: [id: string]; close: [] }>()
const { t, locale } = useI18n()
const runs = ref<ExecutionSummary[]>([])
const list = ref<HTMLElement>()
const page = ref(1)
const pageSize = 50
const hasNext = ref(false)
const loading = ref(true)
const failed = ref(false)
const search = ref('')
const statusFilter = ref<TestExecutionStatus | ''>('')
const modeFilter = ref<ExecutionSummary['mode'] | ''>('')
const statuses: TestExecutionStatus[] = ['running', 'waiting_input', 'passed', 'failed', 'error', 'timeout', 'stopped']
let timer: number | undefined
let disposed = false

function active(run: ExecutionSummary) { return run.status === 'running' || run.status === 'waiting_input' }
function statusType(run: ExecutionSummary) {
  if (active(run)) return 'primary'
  if (run.status === 'passed') return 'success'
  if (run.status === 'stopped') return 'info'
  return 'danger'
}
function historyTitle(run: ExecutionSummary) { return [run.product_name, run.test_type, run.case_name].filter(Boolean).join(' > ') }
function formatDate(value: string) { return new Date(value).toLocaleString(locale.value) }
function handleAction(command: string, id: string) { if (command === 'open' && !props.busy) emit('open', id) }

async function refresh(target = page.value) {
  window.clearTimeout(timer)
  loading.value = true
  try {
    const { data } = await testCaseService.listExecutions((target - 1) * pageSize, pageSize + 1, {
      search: search.value.trim() || undefined,
      status: statusFilter.value || undefined,
      mode: modeFilter.value || undefined
    })
    runs.value = data.slice(0, pageSize)
    hasNext.value = data.length > pageSize
    if (page.value !== target) {
      page.value = target
      await nextTick()
      list.value?.scrollIntoView({ block: 'start' })
    }
    failed.value = false
  } catch { failed.value = true } finally {
    loading.value = false
    if (!disposed && page.value === 1) timer = window.setTimeout(refresh, 4000)
  }
}
onMounted(() => refresh())
onBeforeUnmount(() => { disposed = true; window.clearTimeout(timer) })
</script>

<style scoped>
.history-toolbar { display: grid; grid-template-columns: minmax(180px, 1fr) 150px 130px auto; gap: 8px; margin-bottom: 12px; }
.history-list { min-height: 0; }
.history-item { display: flex; align-items: center; justify-content: space-between; gap: 14px; min-height: 58px; padding: 9px 0; border-bottom: 1px solid #e0e7ef; color: #29394d; }
.history-item-main { min-width: 0; }
.history-title { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.history-meta { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 4px; color: #687b8d; font-size: 11px; }
.history-item-side { display: flex; align-items: center; gap: 4px; flex: 0 0 auto; }
.history-more { width: 28px; height: 32px; padding: 0; color: #66788a; }
.page { margin: 0 12px; font-size: 14px; }
@media (max-width: 640px) { .history-toolbar { grid-template-columns: 1fr 1fr; } .history-toolbar :deep(.el-input), .history-toolbar :deep(.el-button) { grid-column: span 2; } }
</style>

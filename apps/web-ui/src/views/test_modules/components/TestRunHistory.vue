<template>
  <el-drawer :model-value="true" :title="t('testManagement.history')" size="min(760px, 100vw)" @closed="emit('close')">
    <div class="history-toolbar">
      <el-select v-model="productFilter" clearable :placeholder="t('testManagement.historyFilters.product')" @change="changeProduct">
        <el-option :label="t('testManagement.historyFilters.product')" value="" />
        <el-option v-for="product in products" :key="product" :label="product" :value="product" />
      </el-select>
      <el-select v-model="typeFilter" clearable :placeholder="t('testManagement.historyFilters.type')" @change="refresh(1)">
        <el-option :label="t('testManagement.historyFilters.type')" value="" />
        <el-option v-for="type in testTypes" :key="type" :label="type" :value="type" />
      </el-select>
      <el-select v-model="statusFilter" clearable :placeholder="t('testManagement.historyFilters.status')" @change="refresh(1)">
        <el-option :label="t('testManagement.historyFilters.status')" value="" />
        <el-option v-for="status in statuses" :key="status" :label="t('testManagement.runStatus.' + status)" :value="status" />
      </el-select>
      <el-select v-model="modeFilter" clearable :placeholder="t('testManagement.historyFilters.mode')" @change="refresh(1)">
        <el-option :label="t('testManagement.historyFilters.mode')" value="" />
        <el-option label="Xterm" value="xterm" />
        <el-option :label="t('testManagement.canvas')" value="canvas" />
      </el-select>
      <el-button :loading="loading" @click="refresh(page, true)">{{ t('testManagement.refresh') }}</el-button>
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
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { MoreFilled } from '@element-plus/icons-vue'
import { testCaseService, type ExecutionSummary, type HistoryCategory, type TestExecutionStatus } from '@/scripts/modules/test_modules/testCaseService'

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
const categories = ref<HistoryCategory[]>([])
const productFilter = ref('')
const typeFilter = ref('')
const products = computed(() => [...new Set(categories.value.map(item => item.product_name).filter(Boolean))])
const testTypes = computed(() => {
  const matches = categories.value.filter(item => !productFilter.value || item.product_name === productFilter.value)
  return [...new Set(matches.map(item => item.test_type).filter(Boolean))].sort()
})
const statusFilter = ref<TestExecutionStatus | ''>('')
const modeFilter = ref<ExecutionSummary['mode'] | ''>('')
const statuses: TestExecutionStatus[] = ['running', 'waiting_input', 'passed', 'failed', 'error', 'timeout', 'stopped']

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

function changeProduct() {
  if (!testTypes.value.includes(typeFilter.value)) typeFilter.value = ''
  void refresh(1)
}

let requestId = 0
async function refresh(target: number, reloadOptions = false) {
  const current = ++requestId
  loading.value = true
  try {
    const [{ data }, options] = await Promise.all([
      testCaseService.listExecutions((target - 1) * pageSize, pageSize + 1, {
        product_name: productFilter.value || undefined,
        test_type: typeFilter.value || undefined,
        status: statusFilter.value || undefined,
        mode: modeFilter.value || undefined
      }),
      reloadOptions ? testCaseService.getHistoryFilters() : undefined
    ])
    if (current !== requestId) return
    if (options) categories.value = options.data
    runs.value = data.slice(0, pageSize)
    hasNext.value = data.length > pageSize
    failed.value = false
    if (page.value !== target) {
      page.value = target
      await nextTick()
      list.value?.scrollIntoView({ block: 'start' })
    }
  } catch {
    if (current === requestId) failed.value = true
  } finally {
    if (current === requestId) loading.value = false
  }
}
onMounted(() => refresh(1, true))
</script>

<style scoped>
.history-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 132px 120px auto;
  gap: 8px;
  margin-bottom: 12px;
}
.history-list { min-height: 0; }
.history-item { display: flex; align-items: center; justify-content: space-between; gap: 14px; min-height: 58px; padding: 9px 0; border-bottom: 1px solid #e0e7ef; color: #29394d; }
.history-item-main { min-width: 0; }
.history-title { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.history-meta { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 4px; color: #687b8d; font-size: 11px; }
.history-item-side { display: flex; align-items: center; gap: 4px; flex: 0 0 auto; }
.history-more { width: 28px; height: 32px; padding: 0; color: #66788a; }
.page { margin: 0 12px; font-size: 14px; }
@media (max-width: 680px) {
  .history-toolbar { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .history-toolbar > .el-button { grid-column: 1 / -1; }
}
</style>

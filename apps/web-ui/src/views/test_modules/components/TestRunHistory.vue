<template>
  <el-drawer :model-value="true" :title="t('testManagement.history')" size="min(560px, 100vw)" @closed="emit('close')">
    <el-alert v-if="failed" :title="t('testManagement.messages.syncFailed')" type="error" :closable="false" />
    <div ref="list" v-loading="loading">
      <el-empty v-if="!loading && !runs.length" :description="t('testManagement.noRuns')" />
      <article v-for="run in runs" :key="run.id">
        <header>
          <strong>{{ run.case_name }}</strong>
          <el-tag :type="active(run) ? 'primary' : run.status === 'passed' ? 'success' : run.status === 'stopped' ? 'info' : 'danger'">
            {{ t('testManagement.runStatus.' + run.status) }}
          </el-tag>
        </header>
        <p>{{ run.mode === 'xterm' ? 'Xterm' : t('testManagement.canvas') }} · {{ run.device_ip }} · {{ new Date(run.created_at).toLocaleString(locale) }}</p>
        <code>{{ run.command }}</code>
        <footer>
          <span>{{ run.current_node_name ? t('testManagement.currentNode') + ': ' + run.current_node_name : '' }}</span>
          <el-button :type="active(run) ? 'primary' : 'default'" size="small" :disabled="busy" @click="emit('open', run.id)">
            {{ t(active(run) ? 'testManagement.resume' : 'testManagement.viewOutput') }}
          </el-button>
        </footer>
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
import { testCaseService, type ExecutionSummary } from '@/scripts/modules/test_modules/testCaseService'

defineProps<{ busy: boolean }>()
const emit = defineEmits<{ open: [id: string]; close: [] }>()
const { t, locale } = useI18n()
const runs = ref<ExecutionSummary[]>([])
const list = ref<HTMLElement>()
const page = ref(1)
const pageSize = 50
const hasNext = ref(false)
const loading = ref(true)
const failed = ref(false)
let timer: number | undefined
let disposed = false

function active(run: ExecutionSummary) {
  return run.status === 'running' || run.status === 'waiting_input'
}

async function refresh(target = page.value) {
  window.clearTimeout(timer)
  if (target !== page.value) loading.value = true
  try {
    const { data } = await testCaseService.listExecutions((target - 1) * pageSize, pageSize + 1)
    runs.value = data.slice(0, pageSize)
    hasNext.value = data.length > pageSize
    if (page.value !== target) {
      page.value = target
      await nextTick()
      list.value?.scrollIntoView({ block: 'start' })
    }
    failed.value = false
  } catch {
    failed.value = true
  } finally {
    loading.value = false
    if (!disposed && page.value === 1) timer = window.setTimeout(refresh, 4000)
  }
}

onMounted(() => refresh())
onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(timer)
})
</script>

<style scoped>
.page {
  margin: 0 12px;
  font-size: 14px;
}
article {
  padding: 16px 0;
  border-bottom: 1px solid #e0e7ef;
  color: #29394d;
  overflow-wrap: anywhere;
}
article:first-child { padding-top: 0; }
header, footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
p, footer {
  font-size: 13px;
  color: #586d80;
}
code {
  display: block;
  padding: 8px 10px;
  margin-bottom: 12px;
  border-radius: 4px;
  background: #f1f5f9;
}
</style>

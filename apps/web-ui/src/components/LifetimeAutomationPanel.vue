<template>
  <section class="automation-panel" v-if="tasks.length"><h3>{{ c.title }}</h3><article v-for="task in tasks" :key="task.id"><div><strong>{{ task.config.name }} · {{ task.config.sn }}</strong><span>{{ task.config.phase }} · {{ stateName(task.state) }}</span></div><p v-if="task.current_cycle">{{ task.current_cycle.toLocaleString() }} / {{ task.target_cycles?.toLocaleString() }} · {{ ((Number(task.current_cycle) / (task.target_cycles || 1))*100).toFixed(2) }}%</p><p v-if="task.written != null">{{ c.rows }} {{ task.written }} / {{ task.total }}</p><p v-if="task.local_path">{{ task.local_path }}</p>
  <div v-if="task.state === 'success' && planFor(task.config.phase).nextStage" class="task-schedule">
    <span v-if="task.next_schedule">{{ c.scheduled }} · {{ task.next_schedule.next_start_at }} → {{ task.next_schedule.next_end_at }}</span>
    <el-button type="primary" link @click="openSchedule(task)">{{ task.next_schedule ? c.editSchedule : c.scheduleNext }}</el-button>
  </div><p class="failure" v-if="task.error">{{ taskError(task.error) }}</p><el-button v-if="task.state === 'paused'" @click="retry(task.id)">{{ c.retry }}</el-button><el-button v-if="task.state === 'paused'" @click="end(task.id)">{{ c.end }}</el-button></article><p v-if="error" class="failure">{{ error }}</p></section>
  <el-dialog v-model="scheduleOpen" :title="c.scheduleNext" width="min(510px, 94vw)" :close-on-click-modal="false">
    <template v-if="scheduleTask && schedulePlan">
      <p>{{ scheduleTask.config.sn }} · {{ scheduleTask.config.phase }} → {{ schedulePlan.nextStage }}</p>
      <p>{{ schedulePlan.nextCycles?.toLocaleString(locale) }} Cycles · {{ schedulePlan.nextDays }} {{ c.days }}</p>
      <label class="schedule-input">{{ c.startTime }}<input v-model="scheduleStart" type="datetime-local" :disabled="scheduleSaving" /></label>
      <p>{{ c.endTime }} · {{ scheduleEnd || '—' }}</p>
      <p v-if="scheduleError" role="alert" class="failure">{{ scheduleError }}</p>
    </template>
    <template #footer>
      <el-button :disabled="scheduleSaving" @click="scheduleOpen = false">{{ c.scheduleCancel }}</el-button>
      <el-button type="primary" :disabled="!scheduleEnd || scheduleSaving" :loading="scheduleSaving" @click="saveSchedule">{{ c.saveSchedule }}</el-button>
    </template>
  </el-dialog>
</template>
<script setup lang="ts">
import { computed,onMounted,onUnmounted,ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { createApiClient } from '@/scripts/api/http'
import { useAppLocale } from '@/i18n'
import { estimateRunEnd, planFor } from '@/scripts/modules/aging-validation/uploadPlan'
import { automationZh,automationEn } from '@/i18n/locales/automation'
const api=createApiClient(15000), {locale}=useAppLocale()
const c=computed(()=>locale.value==='zh-CN'?automationZh:automationEn)
interface AutomationTask {
  id: string; state: string; config: { name: string; sn: string; phase: string }
  current_cycle?: number; target_cycles?: number; written?: number; total?: number; local_path?: string; error?: string
  next_schedule?: { next_start_at: string; next_end_at: string }
}
const tasks=ref<AutomationTask[]>([]),error=ref('')
const scheduleOpen = ref(false), scheduleSaving = ref(false), scheduleError = ref('')
const scheduleTask = ref<AutomationTask | null>(null), scheduleStart = ref('')
const schedulePlan = computed(() => scheduleTask.value ? planFor(scheduleTask.value.config.phase) : null)
const scheduleEnd = computed(() => estimateRunEnd(scheduleStart.value, schedulePlan.value?.nextCycles ?? null))

function openSchedule(task: AutomationTask) {
  scheduleTask.value = task
  scheduleStart.value = task.next_schedule?.next_start_at.replace(' ', 'T') ?? ''
  scheduleError.value = ''
  scheduleOpen.value = true
}
async function saveSchedule() {
  if (!scheduleTask.value || !scheduleEnd.value || scheduleSaving.value) return
  scheduleSaving.value = true
  scheduleError.value = ''
  try {
    await api.post(`/production/aging-validation/ot3/automation/${scheduleTask.value.id}/schedule-next`, { next_start_at: scheduleStart.value })
    scheduleOpen.value = false
    await refresh()
  } catch (exception: any) {
    scheduleError.value = typeof exception?.response?.data?.detail === 'string' ? exception.response.data.detail : c.value.error
  } finally { scheduleSaving.value = false }
}
let timer:ReturnType<typeof setInterval>|undefined,disposed=false,busy=false
function taskError(value:string){return c.value.errors[value as keyof typeof automationZh.errors] || value}
function stateName(state:string){return c.value.states[state as keyof typeof automationZh.states]||state}
async function refresh(){if(busy||document.hidden)return;busy=true;try{const r=await api.get('/production/aging-validation/ot3/automation');if(!disposed){tasks.value=r.data;error.value=''}}catch{error.value=c.value.error}finally{busy=false}}
async function end(id:string){try{await ElMessageBox.confirm(c.value.endHint,c.value.end);await api.post(`/production/aging-validation/ot3/automation/${id}/end`);await refresh()}catch{}}
async function retry(id:string){try{await api.post(`/production/aging-validation/ot3/automation/${id}/retry`);await refresh()}catch{error.value=c.value.error}}
onMounted(()=>{void refresh();timer=setInterval(refresh,30000);window.addEventListener('aging-automation-created',refresh)})
onUnmounted(()=>{disposed=true;if(timer)clearInterval(timer);window.removeEventListener('aging-automation-created',refresh)})
</script>
<style scoped>
.task-schedule { align-items:center; margin-top:7px; }
.schedule-input { display:grid; gap:5px; margin-top:10px; }
.schedule-input input { max-width:235px; padding:7px; border:1px solid #cfe2d6; border-radius:5px; font:inherit; }
.failure { color:#b66b52; }

.automation-panel{border:1px solid #cfe2d6;background:white;padding:22px;border-radius:10px;margin:20px 0}.automation-panel h3{font-size:16px;color:#315d44}.automation-panel article{padding:15px;border:1px solid #e1ebe4;margin:12px 0;border-radius:7px}.automation-panel article div{display:flex;flex-wrap:wrap;gap:15px;justify-content:space-between;color:#456e53;font-size:13px}.automation-panel p{font-size:12px;color:#7b9080;overflow-wrap:anywhere}.automation-panel .failure{color:#b66b52}
</style>

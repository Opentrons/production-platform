<template>
  <el-dialog
    :model-value="true"
    width="min(1280px, 94vw)"
    top="6vh"
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    append-to-body
    @opened="connect"
    @close="disconnect"
    @closed="emit('close')"
  >
    <template #header>
      <div class="terminal-heading">
        <el-icon><Monitor /></el-icon>
        <strong>{{ robot.name || 'Robot' }} · {{ robot.ip }}</strong>
        <el-tag size="small" :type="ready ? 'success' : ended ? 'danger' : 'info'">{{ status }}</el-tag>
        <el-button v-if="ended" :icon="Refresh" size="small" @click="connect">
          {{ t('devices.terminal.reconnect') }}
        </el-button>
      </div>
    </template>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <div class="terminal-workspace">
      <TestRunTerminal
        :key="generation"
        ref="terminal"
        device-terminal
        :run="run"
        :device-ip="robot.ip"
        command="SSH"
        :reconnecting="reconnecting"
      />
      <aside>
        <header>
          <strong>{{ t('devices.terminal.shortcuts') }}</strong>
          <el-button :icon="Plus" size="small" :disabled="!!commandError || loading" @click="editor?.create()">
            {{ t('devices.workbench.command.addCommand') }}
          </el-button>
        </header>
        <small>{{ t('devices.terminal.shared') }}</small>
        <el-alert v-if="commandError" type="warning" :closable="false">
          {{ commandError }}
          <el-button link @click="loadCommands">{{ t('common.actions.retry') }}</el-button>
        </el-alert>
        <div class="shortcut-list" v-loading="loading">
          <el-empty v-if="!commands.length && !loading && !commandError" :image-size="48" :description="t('devices.terminal.empty')" />
          <div v-for="item in commands" :key="item.id" class="shortcut">
            <button
              type="button"
              class="shortcut-send"
              :class="{ risk: isRisk(item) }"
              :disabled="!ready"
              :title="t('devices.terminal.send') + ': ' + item.command"
              @click="sendShortcut(item)"
            >
              <el-icon><VideoPlay /></el-icon>
              <span>{{ item.name }}</span>
            </button>
            <el-button :icon="Edit" text circle size="small" :aria-label="t('common.actions.edit')" @click="editor?.edit(item)" />
            <el-button :icon="Delete" text circle size="small" :aria-label="t('common.actions.delete')" @click="editor?.remove(item)" />
            <code :title="item.command">{{ item.command }}</code>
          </div>
        </div>
      </aside>
    </div>
    <SshCommandEditor ref="editor" @saved="loadCommands" @deleted="loadCommands" />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessageBox } from 'element-plus'
import { Delete, Edit, Monitor, Plus, Refresh, VideoPlay } from '@element-plus/icons-vue'
import { robotApi, type RobotInfo, type RobotSshCommand } from '@/scripts/api'
import { testCaseService, type TestExecutionRun } from '@/scripts/modules/test_modules/testCaseService'
import TestRunTerminal from '@/views/test_modules/components/TestRunTerminal.vue'
import SshCommandEditor from './SshCommandEditor.vue'

const props = defineProps<{ robot: RobotInfo; scanPort: number }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useI18n()
const terminal = ref<InstanceType<typeof TestRunTerminal>>()
const editor = ref<InstanceType<typeof SshCommandEditor>>()
const run = shallowRef<TestExecutionRun | null>(null)
const generation = ref(0)
const error = ref('')
const reconnecting = ref(false)
const ready = computed(() => !!run.value?.terminal_ready && !reconnecting.value && !error.value)
const ended = computed(() => !!error.value || (!!run.value && run.value.status !== 'running'))
const status = computed(() => {
  if (ended.value) return t('devices.terminal.disconnected')
  if (reconnecting.value) return t('testManagement.reconnecting')
  return t(ready.value ? 'devices.terminal.connected' : 'testManagement.connecting')
})
let timer: number | undefined
let closed = false

function errorText(reason: any) {
  const detail = reason?.response?.data?.detail
  return (typeof detail === 'string' ? detail : detail?.message) || reason?.message || t('devices.terminal.failed')
}

async function connect() {
  if (closed) return
  const attempt = ++generation.value
  run.value = null
  error.value = ''
  reconnecting.value = false
  await nextTick()
  if (closed || !terminal.value) return
  try {
    const { data } = await testCaseService.openDeviceTerminal(props.robot.ip, {
      scan_port: props.scanPort,
      ...terminal.value.size()
    })
    if (closed || generation.value !== attempt) {
      void testCaseService.stopExecution(data.id).catch(() => {})
      return
    }
    run.value = data
    if (data.status === 'running') void poll(attempt)
  } catch (reason) {
    error.value = errorText(reason)
  }
}

async function poll(attempt: number) {
  const previous = run.value
  if (!previous || closed || generation.value !== attempt) return
  try {
    const { data } = await testCaseService.getExecutionRun(previous.id, previous.event_offset + previous.events.length)
    if (closed || generation.value !== attempt) return
    run.value = data
    reconnecting.value = false
    if (data.status !== 'running') return
  } catch (reason: any) {
    if (closed || generation.value !== attempt) return
    if ([401, 403, 404].includes(reason?.response?.status)) {
      error.value = errorText(reason)
      return
    }
    reconnecting.value = true
  }
  timer = window.setTimeout(() => poll(attempt), reconnecting.value ? 1500 : 30)
}

function disconnect() {
  if (closed) return
  closed = true
  window.clearTimeout(timer)
  if (run.value?.status === 'running') void testCaseService.stopExecution(run.value.id).catch(() => {})
}

const commands = ref<RobotSshCommand[]>([])
const riskCommands = ref(new Set<string>())
const commandError = ref('')
const loading = ref(false)

async function loadCommands() {
  loading.value = true
  try {
    const { data } = await robotApi.getSshCommands()
    commands.value = data.custom_commands
    riskCommands.value = new Set([...data.builtin_commands, ...data.custom_commands]
      .filter(item => item.tag === 'risk').map(item => item.command.trim()))
    commandError.value = data.database_available ? '' : t('devices.workbench.command.mongoFailed')
  } catch (reason) {
    commandError.value = errorText(reason)
  } finally {
    loading.value = false
  }
}

function isRisk(item: RobotSshCommand) {
  return riskCommands.value.has(item.command.trim()) || /[\r\n]/.test(item.command)
}

async function sendShortcut(item: RobotSshCommand) {
  const sessionId = run.value?.id
  if (!sessionId || !ready.value) return
  if (isRisk(item)) {
    try {
      await ElMessageBox.confirm(
        t('devices.workbench.command.riskWarning') + '\n' + props.robot.ip + '\n' + item.command,
        t('devices.workbench.command.riskTitle'),
        { type: 'warning', confirmButtonText: t('devices.workbench.command.confirmExecute'), closeOnClickModal: false }
      )
    } catch {
      return
    }
  }
  if (!closed && ready.value && sessionId === run.value?.id) terminal.value?.sendCommand(item.command)
}

onMounted(loadCommands)
onBeforeUnmount(disconnect)
</script>

<style scoped>
.terminal-heading, header {
  display: flex;
  align-items: center;
  gap: 10px;
}
.terminal-heading {
  flex-wrap: wrap;
  padding-right: 28px;
}
.terminal-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 275px;
  height: 73vh;
  gap: 16px;
}
aside {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  padding: 10px 0;
}
header {
  justify-content: space-between;
}
small, code {
  color: #64748b;
  font-size: 12px;
}
.shortcut-list {
  overflow: auto;
  flex: 1;
}
.shortcut {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 4px;
  padding: 10px 0;
  border-bottom: 1px solid #e4e9ef;
}
.shortcut .el-button {
  margin: 0;
}
.shortcut-send {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px;
  border: 0;
  background: #e7f5f1;
  color: #146d5e;
  font: inherit;
  font-size: 13px;
  border-radius: 5px;
  cursor: pointer;
}
.shortcut-send.risk {
  background: #fff1db;
  color: #985c0d;
}
.shortcut-send:hover:not(:disabled) { filter: brightness(0.95); }
.shortcut-send:disabled { cursor: not-allowed; opacity: 0.55; }
.shortcut-send span, code {
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
}
code { grid-column: 1 / -1; }
@media (max-width: 880px) {
  .terminal-workspace {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) 190px;
    gap: 4px;
  }
}
</style>

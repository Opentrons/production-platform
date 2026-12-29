<template>
  <section class="run-terminal">
    <header v-if="!deviceTerminal">
      <span>Robot · {{ run?.device_ip || deviceIp || '—' }}</span>
      <code :title="run?.command || command">{{ run?.command || command }}</code>
      <strong v-if="reconnecting">{{ t('testManagement.reconnecting') }}</strong>
      <strong v-else-if="run" :class="run.status">{{ status }}</strong>
    </header>
    <div ref="host" class="screen" :class="{ standalone: deviceTerminal }"></div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { testCaseService, type TestExecutionRun } from '@/scripts/modules/test_modules/testCaseService'

const props = defineProps<{
  run: TestExecutionRun | null
  deviceIp: string | null
  command: string
  reconnecting: boolean
  deviceTerminal?: boolean
}>()
const { t } = useI18n()
const host = ref<HTMLDivElement>()
const terminal = new Terminal({
  disableStdin: true,
  cursorBlink: true,
  fontSize: 14,
  fontFamily: 'Menlo, Consolas, monospace',
  scrollback: 20000,
  theme: { background: '#111b29', foreground: '#e1ebf5', cursor: '#58e0c3' }
})
const fit = new FitAddon()
const observer = new ResizeObserver(() => fit.fit())
const status = computed(() => props.run?.status === 'running' && !props.run.terminal_ready
  ? t('testManagement.connecting')
  : t('testManagement.runStatus.' + props.run?.status))
let cursor = 0
let disposed = false
let sending = false
let pending = ''
let writable = false

function size() {
  return { cols: Math.min(500, terminal.cols), rows: Math.min(250, terminal.rows) }
}

function sendCommand(command: string) {
  if (!writable) return
  terminal.focus()
  void send(command.replace(/\r\n?|\n/g, '\r') + '\r')
}

defineExpose({ size, sendCommand })

function resize() {
  if (!props.run || !writable) return
  void testCaseService.terminalIO(props.run.id, size()).catch(() => {
    if (!disposed && writable) ElMessage.warning(t('testManagement.messages.syncFailed'))
  })
}

async function send(data: string) {
  if (!writable || !props.run) return
  pending += data
  if (sending) return
  sending = true
  try {
    while (pending && writable && !disposed) {
      let length = Math.min(8192, pending.length)
      if (/[\uD800-\uDBFF]/.test(pending[length - 1])) length--
      if (!length) break
      const chunk = pending.slice(0, length)
      pending = pending.slice(length)
      await testCaseService.terminalIO(props.run.id, { data: chunk })
    }
  } catch {
    pending = ''
    if (!disposed) ElMessage.error(t('testManagement.messages.inputFailed'))
  } finally {
    sending = false
  }
}

function render() {
  const run = props.run
  if (!run) return
  if (cursor < run.event_offset) terminal.writeln('[' + t('testManagement.truncated') + ']')
  const events = run.events.slice(Math.max(0, cursor - run.event_offset))
  for (const event of events) {
    if (event.type === 'ssh_output' && event.message) terminal.write(event.message)
    if (['completed', 'failed', 'stopped', 'timeout', 'error'].includes(event.type)) {
      terminal.writeln('\r\n[' + (event.message || status.value) + ']')
    }
  }
  cursor = run.event_offset + run.events.length
  const enable = run.terminal_ready && !props.reconnecting
  if (enable !== writable) {
    writable = enable
    terminal.options.disableStdin = !enable
    if (enable) {
      resize()
      terminal.focus()
    } else {
      pending = ''
    }
  }
}

onMounted(() => {
  terminal.loadAddon(fit)
  terminal.open(host.value!)
  fit.fit()
  observer.observe(host.value!)
  terminal.onResize(resize)
  terminal.onData(send)
  if (!props.run && !props.deviceTerminal) terminal.writeln(t('testManagement.terminalIdle'))
  render()
})

watch(() => [props.run, props.reconnecting], render)
onBeforeUnmount(() => {
  disposed = true
  observer.disconnect()
  terminal.dispose()
})
</script>

<style scoped>
.run-terminal {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  background: #111b29;
  border-radius: 8px;
  overflow: hidden;
}
header {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 10px 14px;
  color: #bdcfdf;
  background: #1b2b40;
  font-size: 12px;
  white-space: nowrap;
}
code {
  flex: 1;
  text-overflow: ellipsis;
  overflow: hidden;
}
.running, .passed { color: #72e2bf; }
.error, .timeout, .failed { color: #ffa39b; }
.screen {
  min-height: 0;
  margin: 12px;
}
.standalone {
  grid-row: 1 / -1;
}
</style>
